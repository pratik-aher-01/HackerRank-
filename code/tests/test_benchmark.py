"""Exercise the sample contract without writing to the repository or the dataset."""
import csv
import io
import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.reference import HEADER, load_references, read_plans, validate_row
from retrieval import Archive, build_evidence_bundle
from retrieval.archive import DATASET, read_requests


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Archive() as archive:
            cls.samples = {i: build_evidence_bundle(archive, i) for i in archive.samples}
        with (DATASET / "sample_output.csv").open(encoding="utf-8-sig", newline="") as f:
            cls.rows = list(csv.DictReader(f))

    def test_worked_examples(self):
        plans = load_references(DATASET, self.samples)
        self.assertEqual(plans.keys(), self.samples.keys())
        self.assertEqual(len(plans), 37)
        self.assertEqual(sum(len(x.allocations) for x in plans.values()), 59)
        self.assertEqual(sum(len(x.references) for x in plans.values()), 752)
        self.assertEqual(sum(not x.allocations for x in plans.values()), 2)
        self.assertEqual(sum(len(x.metrics) for x in plans.values()), 270)

    def test_request_and_plan_coverage_failures(self):
        for header, rows in ((HEADER[:-1], []), (HEADER, self.rows[:-1]),
                             (HEADER, self.rows + self.rows[:1]),
                             (HEADER, [dict(self.rows[0], case_id="missing")])):
            content = io.StringIO()
            writer = csv.DictWriter(content, header)
            writer.writeheader()
            writer.writerows(rows)
            content.seek(0)
            with patch.object(Path, "open", return_value=content), self.assertRaises(ValueError):
                read_plans(Path("invalid.csv"), self.samples)
        with (DATASET / "marketing_requests.csv").open(encoding="utf-8-sig") as f:
            header = f.readline()
            line = f.readline()
        for raw in ("bad_header\n", header + line + line):
            with patch.object(Path, "open", return_value=io.StringIO(raw)), self.assertRaises(ValueError):
                read_requests(Path("invalid.csv"))

    def test_malformed_arrays_and_budget(self):
        row = self.rows[0]
        b = self.samples[row["case_id"]]
        for name in HEADER:
            if name.endswith("_json"):
                for bad in ("{}", "[1]", "[null]", "[NaN]", "["):
                    with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                        validate_row({**row, name: bad}, b)
        for balance in ("-1", "NaN", "15.01"):
            with self.assertRaises(ValueError):
                validate_row(dict(row, unallocated_budget_usd=balance), b)
        items = json.loads(row["allocations_json"])
        for amount in (True, 0, -1, 56):
            invalid = [dict(items[0], allocation_usd=amount), *items[1:]]
            altered = dict(row, allocations_json=json.dumps(invalid),
                           unallocated_budget_usd=str(70 - amount))
            with self.assertRaises(ValueError):
                validate_row(altered, b)
        with self.assertRaisesRegex(ValueError, "Duplicate allocation"):
            validate_row(dict(row, allocations_json=json.dumps(items + items)), b)

    def test_rejects_cross_case_or_unpublished_citations(self):
        row = self.rows[0]
        b = self.samples[row["case_id"]]
        duplicate = json.loads(row["evidence_refs_json"])[0]
        with self.assertRaisesRegex(ValueError, "Duplicate source reference"):
            validate_row(dict(row, evidence_refs_json=json.dumps([duplicate, duplicate])), b)
        for source in ("nonexistent", self.rows[1]["case_id"], "outcome-report_1882"):
            refs = [{"source_id": source, "detail": "deliberately wrong"}]
            with self.assertRaisesRegex(ValueError, "citation"):
                validate_row(dict(row, evidence_refs_json=json.dumps(refs)), b)
        with Archive() as archive:
            for sample in self.rows:
                b = self.samples[sample["case_id"]]
                hidden = [r for d in b.client.deliveries
                          for r in archive.get_secondary_reports(d.delivery_id)
                          if r.reported_on > b.request.as_of]
                if hidden:
                    ref = [{"source_id": hidden[0].report_id, "detail": "future"}]
                    with self.assertRaisesRegex(ValueError, "citation"):
                        validate_row(dict(sample, evidence_refs_json=json.dumps(ref)), b)
                    break
            else:
                self.fail("No future sample report exercised")

    def test_rejects_ineligible_placement(self):
        for row in self.rows:
            b = self.samples[row["case_id"]]
            bad = {s.scope_id for s in b.client.scopes if s.eligible is False}
            d = next((d for d in b.client.deliveries if d.scope_id in bad), None)
            if d:
                item = {"scope": {"scope_id": d.scope_id}, "ad_variant_id": d.ad_id, "allocation_usd": 1}
                with self.assertRaisesRegex(ValueError, "Ineligible"):
                    validate_row(dict(row, allocations_json=json.dumps([item])), b)
                return
        self.fail("No ineligible delivery exercised")

    def test_comparison_ignores_prose_and_order(self):
        row = self.rows[0]
        b = self.samples[row["case_id"]]
        original = validate_row(row, b)
        changed = dict(row, rationale="An alternative explanation.")
        for name in ("allocations_json", "decision_metrics_json", "evidence_refs_json"):
            changed[name] = json.dumps(json.loads(row[name])[::-1])
        other = validate_row(changed, b)
        self.assertEqual(original.decision_facts(), other.decision_facts())
        self.assertEqual(original.amounts(), other.amounts())
        self.assertTrue(all(isinstance(x, Decimal) or x is None for x in other.amounts().values()))
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["primary"]["value"] += 1
        changed["decision_metrics_json"] = json.dumps(metrics)
        self.assertNotEqual(original.amounts(), validate_row(changed, b).amounts())

    def test_reference_files_not_read_by_retrieval(self):
        original = Path.open

        def guarded(path, *args, **kwargs):
            if path.name in {"sample_output.csv", "output.csv", "output_json.md"}:
                self.fail(f"Reference dependency: {path.name}")
            return original(path, *args, **kwargs)

        with patch.object(Path, "open", guarded), Archive() as archive:
            for i in (next(iter(archive.scored)), next(iter(archive.samples))):
                self.assertEqual(build_evidence_bundle(archive, i).request.case_id, i)
