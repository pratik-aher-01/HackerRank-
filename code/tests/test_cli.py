"""Tests for the interactive and command-line marketing intelligence CLI."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cli


class CLITests(unittest.TestCase):
    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_help_and_status_and_campaigns_and_search(self):
        code, out, _ = self._run(["status", "--no-color"])
        self.assertEqual(code, 0)
        self.assertIn("500 scored, 37 sample, 30 campaigns", out)
        self.assertIn("Offline Reproducible", out)
        self.assertNotIn("AIza", out)

        code, out, _ = self._run(["campaigns", "--no-color"])
        self.assertEqual(code, 0)
        self.assertIn("campaign_01", out)
        self.assertIn("campaign_30", out)

        code, out, _ = self._run(["search", "CHAGEE", "--no-color"])
        self.assertEqual(code, 0)
        self.assertIn("case_513", out)

    def test_representative_cases_and_json_export(self):
        # case_216: Samsung video playback and creative authorization
        code, out, _ = self._run(["analyze", "case_216", "--no-color", "--trace"])
        self.assertEqual(code, 0)
        self.assertIn("case_216", out)
        self.assertIn("0.875876s", out)
        self.assertIn("Retrieval Trace:", out)

        # case_82: Cursor shared budget ($110) and second-variant targeting (ad_136)
        with tempfile.TemporaryDirectory() as tmp:
            export_path = Path(tmp) / "case_82.json"
            code, out, _ = self._run(["analyze", "case_82", "--json", "--export", str(export_path)])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(sum(x["allocation_usd"] for x in data["allocations_json"]), 110)
            self.assertIn("ad_136", data["comparisons_json"][0]["arms"][0])
            self.assertTrue(export_path.exists())
            exported = json.loads(export_path.read_text(encoding="utf-8"))
            self.assertEqual(exported["case_id"], "case_82")

        # case_513: CHAGEE financial veto despite approved artwork
        code, out, _ = self._run(["analyze", "case_513", "--json"])
        self.assertEqual(code, 0)
        d513 = json.loads(out)
        self.assertEqual(d513["allocations_json"], [])
        self.assertEqual(d513["unallocated_budget_usd"], "135")

        # case_54: Exclusive booking optimization
        code, out, _ = self._run(["analyze", "case_54", "--json"])
        self.assertEqual(code, 0)
        d54 = json.loads(out)
        self.assertEqual(sum(x["allocation_usd"] for x in d54["allocations_json"]), 150)

        # case_164 vs case_323: Temporal evidence differences
        _, out164, _ = self._run(["analyze", "case_164", "--json"])
        _, out323, _ = self._run(["analyze", "case_323", "--json"])
        self.assertNotEqual(json.loads(out164)["allocations_json"], json.loads(out323)["allocations_json"])

    def test_error_handling_and_ctrl_c(self):
        code, _, err = self._run(["analyze", "case_nonexistent"])
        self.assertEqual(code, 2)
        self.assertIn("Unknown case ID", err)

        code, _, err = self._run(["status", "--dataset", "nonexistent_dataset_dir"])
        self.assertEqual(code, 1)
        self.assertIn("Dataset directory missing", err)

        with patch("builtins.input", side_effect=KeyboardInterrupt):
            code, _, err = self._run(["--no-color"])
            self.assertEqual(code, 130)
            self.assertIn("Interrupted", err)

    def test_interactive_menu_and_custom_question_isolation(self):
        # Option 6 (status), then 3 (custom question on case_82), then b (back), then 0 (exit)
        inputs = iter([
            "6",
            "3",
            "case_82",
            "Evaluate ad_135 and ad_136 with a $110 shared cap effective 2026-10-05.",
            "110",
            "2026-10-06",
            "cost_per_outcome",
            "b",
            "0",
        ])
        with patch("builtins.input", side_effect=lambda *a: next(inputs)):
            code, out, _ = self._run(["--no-color"])
            self.assertEqual(code, 0)
            self.assertIn("SYSTEM CONFIGURATION & CAPABILITIES", out)
            self.assertIn("MARKETING INTELLIGENCE REPORT", out)


if __name__ == "__main__":
    unittest.main()

