"""Offline tests. Every transport is simulated or has a zero budget."""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from creative_review import estimate
from evaluation.event_search import event_score
from retrieval import Archive, build_evidence_bundle
from vision.inspection import Session, samples
from vision.planning import plan, topics_for
from vision.providers import Failure, Provider
from vision.review import assess, investigate


def reply(*values, provider="gemini"):
    return envelope([{"index": i, "title": text} for i, text in enumerate(values)], provider)


def envelope(rows, provider="gemini"):
    text = json.dumps({"frames": rows})
    if provider == "gemini":
        obj = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}],
               "usageMetadata": {"totalTokenCount": 17}}
    else:
        obj = {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
    return 200, json.dumps(obj).encode()


class InspectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = cls.enterClassContext(Archive())
        cls.root = cls.archive.root
        cls.plans = {n: plan(cls.root, build_evidence_bundle(cls.archive, f"case_{n}"))
                     for n in (216, 456, 241, 188, 638, 639, 455, 249, 171)}
        cls.opening, cls.demo = [replace(x, topics=("title",)) for x in cls.plans[216].tasks]
        cls.cover = replace(cls.plans[241].tasks[0], topics=("title",))

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def session(self, send, limit=2, name="gemini", job="test", retries=0):
        return Session(self.db, job, Provider(name, limit, retries=retries, transport=send))

    def test_signed_handoff_replaces_preview(self):
        self.assertEqual(self.opening.expected_title, "samsung presents")
        self.assertIn("ad-limit_783", self.opening.evidence)
        self.assertNotIn("ad-limit_779", self.opening.evidence)
        self.assertEqual(self.plans[456].tasks[0].expected_title, "quick share")
        self.assertEqual(self.opening.interval, (0, 5200))
        self.assertEqual(self.demo.interval, (7800, 12000))
        self.assertEqual(self.opening.source.sha256, self.demo.source.sha256)

    def test_question_routing_ignores_unrelated_prose(self):
        fields = topics_for("A workflow check addresses the question about the product.")
        self.assertIn("screen", fields)
        self.assertNotIn("address", fields)
        self.assertIn("address", topics_for("Check the address visible in the asset."))

    def test_catalog_and_missing_coverage(self):
        for n in (188, 455, 249):
            self.assertTrue(any(c.state == "contradicted" for c in self.plans[n].catalog), n)
        self.assertFalse(self.plans[171].tasks)
        self.assertTrue(self.plans[171].unresolved)
        self.assertFalse(any(t.region for t in self.plans[639].tasks))
        self.assertTrue(any(t.region == (0, 0, 480, 456) for t in self.plans[638].tasks))

    def test_blind_search_and_cross_window_isolation(self):
        send = Mock(side_effect=[reply("Samsung presents", "", ""), reply("", "Quick Share", "")])
        session = self.session(send)
        a = session.read(self.root, self.opening)
        b = session.read(self.root, self.demo)
        self.assertNotEqual(a.facts[0].key, b.facts[0].key)
        self.assertEqual(send.call_count, 2)
        wire = json.loads(send.call_args_list[0].args[1])
        prompt = wire["contents"][0]["parts"][0]["text"].lower()
        self.assertNotIn("samsung", prompt)
        self.assertNotIn("ad-limit", prompt)
        self.assertNotIn("875876", prompt)
        self.assertEqual([x["located"] for x in event_score(a.facts + b.facts)], [True, True])
        self.assertFalse(event_score([replace(a.facts[0], timestamp_us=9800000)])[0]["located"])
        self.assertEqual(assess(self.demo, [b]).state, "insufficient")
        with self.assertRaises(ValueError):
            assess(self.demo, [a])

    def test_never_bridge_gap_or_use_out_of_range_sample(self):
        with self.assertRaises(ValueError):
            samples(self.root, replace(self.opening, interval=(100, 5400)))
        with self.assertRaises(ValueError):
            samples(self.root, replace(self.demo, interval=None))
        shots = samples(self.root, replace(self.opening, interval=(0, 1000)))
        self.assertTrue(all(0 <= s.timestamp_us < 1000000 for s in shots))

    def test_cache_rebinds_sources_without_reusing_interpretation(self):
        send = Mock(return_value=reply("Samsung presents", "", ""))
        session = self.session(send)
        a = session.read(self.root, self.opening)
        other = replace(self.plans[456].tasks[0], topics=("title",))
        b = session.read(self.root, other)
        self.assertFalse(a.cached)
        self.assertTrue(b.cached)
        self.assertNotEqual(a.task.evidence, b.task.evidence)
        self.assertEqual(assess(self.opening, (a,)).state, "observed")
        self.assertEqual(assess(other, (b,)).state, "insufficient")
        send.assert_called_once()

    def test_sensitive_variants_are_never_sent_together(self):
        full, crop = self.plans[638].tasks[:2]
        send = Mock(side_effect=[envelope([dict(index=0, address="postal", language="English")]),
                                 envelope([dict(index=0, address="", language="English")])])
        session = self.session(send)
        original = session.read(self.root, full)
        proposed = session.read(self.root, crop)
        self.assertNotEqual(original.facts[0].key, proposed.facts[0].key)
        self.assertEqual(assess(crop, (proposed,)).state, "insufficient")
        for call in send.call_args_list:
            self.assertEqual(len(json.loads(call.args[1])["contents"][0]["parts"]), 2)
        with self.assertRaises(ValueError):
            assess(crop, (replace(original, task=crop),))
        for shot in samples(self.root, crop, refine=True):
            self.assertLessEqual(shot.region[3], 456)

    def test_unsupported_or_reordered_claims_are_never_cached(self):
        for row in (dict(index=1, title="x"), dict(index=0, title="x", authorized=True)):
            send = Mock(return_value=envelope([row]))
            with self.assertRaises(Failure):
                self.session(send).read(self.root, self.cover)
        self.assertEqual(self.db.execute("SELECT count(*) FROM observations").fetchone()[0], 0)

    def test_conflicting_providers_require_review(self):
        a = self.session(Mock(return_value=reply("one"))).read(self.root, self.cover)
        b = self.session(Mock(return_value=reply("two", provider="nvidia")), name="nvidia").read(
            self.root, self.cover)
        self.assertNotEqual(a.facts[0].key, b.facts[0].key)
        self.assertEqual(assess(self.cover, (a, b)).state, "uncertain")
        same = replace(b, facts=(replace(b.facts[0], value="one"),))
        result = assess(self.cover, (a, same))
        self.assertEqual(result.state, "observed")
        self.assertFalse(hasattr(result, "approved"))

    def test_refine_only_after_unresolved(self):
        send = Mock(side_effect=[reply("?"), reply("Title")])
        result = investigate(self.root, self.cover, self.session(send))
        self.assertEqual(len(result.readings), 2)
        self.assertEqual(result.state, "observed")
        self.assertLess(result.readings[1].facts[0].region[3], result.readings[0].facts[0].region[3])
        enough = Mock(return_value=reply("Samsung presents", "", ""))
        result = investigate(self.root, self.opening, self.session(enough, job="next"))
        self.assertEqual(result.state, "observed")
        enough.assert_called_once()

    def test_missing_in_sparse_samples_is_not_absence(self):
        send = Mock(side_effect=[reply("", "", ""), reply("", "", "", "")])
        result = investigate(self.root, self.opening, self.session(send))
        self.assertEqual(result.state, "insufficient")
        self.assertEqual(len(result.readings), 2)

    def test_resume_after_interruption_keeps_budget(self):
        send = Mock(side_effect=[reply("first"), KeyboardInterrupt()])
        session = self.session(send)
        session.read(self.root, self.cover)
        second = replace(self.cover, region=(0, 0, 200, 200))
        with self.assertRaises(KeyboardInterrupt):
            session.read(self.root, second)
        resumed = self.session(send)
        self.assertTrue(resumed.read(self.root, self.cover).cached)
        with self.assertRaisesRegex(Failure, "budget"):
            resumed.read(self.root, second)
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.db.execute("SELECT status FROM attempts ORDER BY rowid").fetchall(),
                         [("validated",), ("in_flight",)])

    @patch("vision.providers.time.sleep")
    def test_bounded_retry_and_throttle(self, sleep):
        send = Mock(side_effect=[(503, b""), reply("test")])
        session = self.session(send, retries=1)
        reading = session.read(self.root, self.cover)
        self.assertEqual(2, reading.usage.attempts)
        sleep.assert_called_once_with(10)
        self.assertEqual(self.session(send).provider.remaining, 0)
        stop = Mock(return_value=(429, b""))
        result = investigate(self.root, self.demo, self.session(stop, job="independent", retries=1))
        self.assertEqual(result.state, "insufficient")
        stop.assert_called_once()

    def test_question_isolation_and_dry_run(self):
        send = Mock(side_effect=[reply("label"), envelope([dict(index=0, offer="text")])])
        session = self.session(send)
        session.read(self.root, self.cover)
        self.assertFalse(session.read(self.root, replace(self.cover, topics=("offer",))).cached)
        result = estimate([self.plans[638], self.plans[639]])
        self.assertGreater(result["reusable_tasks"], 0)
        self.assertEqual(result["first_pass_calls"], 2)
