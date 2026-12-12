"""No provider access or real credentials in tests."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vision import config
from vision.providers import Failure, MODELS, Provider


class ProviderConfigTests(unittest.TestCase):
    def setUp(self):
        self.code = Path(self.enterContext(TemporaryDirectory())) / "code"
        self.code.mkdir()
        self.enterContext(patch.object(config, "CODE", self.code))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.connection = self.enterContext(patch("vision.providers.http.client.HTTPSConnection"))
        self.reply = self.connection.return_value.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = b"{}"

    def test_file_precedence_and_no_environment_mutation(self):
        (self.code.parent / ".env").write_text("VISION_REQUEST_LIMIT=2\nGEMINI_API_KEY=root\n")
        (self.code / ".env").write_text(
            "\ufeffexport GEMINI_API_KEY='local=value' # example\nVISION_FREE_PROVIDER=gemini\n",
            encoding="utf8")
        self.assertEqual(config.credential("gemini"), "local=value")
        self.assertNotIn("GEMINI_API_KEY", os.environ)
        self.assertEqual(config.request_limit(), 2)
        os.environ["GEMINI_API_KEY"] = "process"
        os.environ["VISION_REQUEST_LIMIT"] = "0"
        self.assertEqual(config.request_limit(), 0)
        self.assertEqual(config.credential("gemini"), "process")
        os.environ["GEMINI_API_KEY"] = ""
        with self.assertRaises(config.ConfigurationError):
            config.credential("gemini")

    def test_invalid_file_never_echoes_value(self):
        os.environ["VISION_FREE_PROVIDER"] = "gemini"
        for bad in ("'private", "private data", "private\u200b", "private\nGEMINI_API_KEY=other"):
            (self.code / ".env").write_text("GEMINI_API_KEY=" + bad, encoding="utf8")
            with self.assertRaises(config.ConfigurationError) as caught:
                config.credential("gemini")
            self.assertNotIn("private", str(caught.exception))
        os.environ["VISION_REQUEST_LIMIT"] = "private"
        with self.assertRaises(config.ConfigurationError) as caught:
            config.request_limit()
        self.assertNotIn("private", str(caught.exception))

    def test_preflight_does_not_count_as_inference(self):
        for selected in ("", "nvidia", "gemini"):
            os.environ["VISION_FREE_PROVIDER"] = selected
            provider = Provider("gemini", 1)
            with self.assertRaises(Failure) as caught:
                provider.ask("", "", {}, [])
            self.assertEqual(caught.exception.category, "configuration")
            self.assertIsNone(caught.exception.usage)
            self.assertEqual(provider.remaining, 1)
        self.connection.assert_not_called()

    def test_fixed_headers_and_no_key_in_body_or_url(self):
        for provider in ("gemini", "nvidia"):
            os.environ.update({"VISION_FREE_PROVIDER": provider, config.KEYS[provider]: "fixture-only"})
            self.reply.status = 401
            with self.assertRaises(Failure) as caught:
                Provider(provider, 1).ask("test", "example", {}, [("image/png", b"test")])
            self.assertEqual(caught.exception.category, "authentication")
            args, kwargs = self.connection.return_value.request.call_args
            self.assertNotIn("fixture-only", args[1])
            self.assertNotIn(b"fixture-only", kwargs["body"])
            if provider == "gemini":
                self.assertEqual(kwargs["headers"]["x-goog-api-key"], "fixture-only")
                self.assertIn(MODELS[provider], args[1])
            else:
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture-only")
                self.assertEqual(json.loads(kwargs["body"])["model"], MODELS[provider])

    def test_response_safety_errors_are_distinct_and_redacted(self):
        os.environ.update(VISION_FREE_PROVIDER="gemini", GEMINI_API_KEY="private")
        for payload in (b"private", b"x" * 256001):
            self.reply.read.return_value = payload
            with self.assertRaises(Failure) as caught:
                Provider("gemini", 1).ask("", "", {}, [])
            self.assertEqual(caught.exception.category, "response_safety")
            self.assertNotIn("private", str(caught.exception))
            self.assertEqual(caught.exception.usage.attempts, 1)

    def test_http_error_classification(self):
        for code, category in [(400, "request"), (401, "authentication"), (403, "authentication"),
                               (404, "model"), (429, "quota"), (503, "transport"),
                               (200, "response_validation")]:
            send = Mock(return_value=(code, b"private response"))
            with self.assertRaises(Failure) as caught:
                Provider("gemini", 1, transport=send).ask("", "", {}, [])
            self.assertEqual(caught.exception.category, category)
            self.assertNotIn("private", str(caught.exception))

    def test_server_and_transport_errors_never_surface_text(self):
        send = Mock(return_value=(400, b'{"reason":"API_KEY_INVALID","message":"private"}'))
        with self.assertRaises(Failure) as caught:
            Provider("gemini", 1, transport=send).ask("", "", {}, [])
        self.assertEqual(caught.exception.category, "authentication")
        self.assertNotIn("private", str(caught.exception))
        send.side_effect = Failure("private")
        with self.assertRaises(Failure) as caught:
            Provider("gemini", 1, transport=send).ask("", "", {}, [])
        self.assertNotIn("private", str(caught.exception))
