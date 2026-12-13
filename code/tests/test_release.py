"""Integration and counterfactual checks using the public source records."""
import json
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from allocation import allocate
from evaluation.allocation import verify_plan
from reason import validate
from retrieval import Archive, build_evidence_bundle
from solution import CampaignAgent
from vision.eligibility import inspect


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive()
        cls.addClassCleanup(cls.archive.__exit__)
        cls.agent = CampaignAgent(cls.archive)

    def read(self, key):
        return build_evidence_bundle(self.archive, key)

    def test_signed_window_reversal_and_cut(self):
        first, second = [self.read(k) for k in ("case_216", "case_456")]
        def funded(b):
            gates = inspect(self.archive.root, b)
            p = allocate(b, clearances=gates)
            self.assertFalse(verify_plan(b, p, clearances=gates))
            return {ad for _, ad in p.amounts}
        self.assertTrue(funded(first))
        self.assertTrue(funded(second))
        self.assertFalse(funded(first) & funded(second))
        self.assertFalse(funded(replace(first, client=replace(first.client, segments=()))))

    def test_wrong_crop(self):
        b = self.read("case_638")
        changed = replace(b, request=replace(b.request, question=b.request.question.replace("76%", "95%")))
        self.assertTrue(allocate(b, clearances=inspect(self.archive.root, b)).amounts)
        self.assertFalse(allocate(changed, clearances=inspect(self.archive.root, changed)).amounts)

    def test_changed_order_and_caption(self):
        for case in ("case_303", "case_570"):
            b = self.read(case)
            self.assertTrue(allocate(b, clearances=inspect(self.archive.root, b)).amounts)
            ads = tuple(replace(x, ad_copy="", media_path="\n".join(reversed(x.media_paths)))
                        for x in b.client.ads)
            changed = replace(b, client=replace(b.client, ads=ads))
            self.assertFalse(allocate(changed, clearances=inspect(self.archive.root, changed)).amounts)

    def test_finance_can_veto_artwork(self):
        b = self.read("case_513")
        g = inspect(self.archive.root, b)
        self.assertIn("approved", {x.state for x in g.values()})
        self.assertFalse(allocate(b, clearances=g).amounts)

    def test_named_extract_preserves_peer_separation(self):
        row = self.agent.answer("case_190")
        refs = {x["source_id"] for x in json.loads(row["evidence_refs_json"])}
        self.assertIn("ad_105", refs)
        self.assertNotIn("delivery_741", refs)
        self.assertIn("delivery_2071", refs)

    def test_models_cannot_supply_amounts_or_forged_sources(self):
        row = dict(ref="0", label="overlap", action="audit_keys")
        for data in ([], [row, row], [dict(row, ref="unknown")], [dict(row, amount=1)],
                     [dict(row, label="approved")]):
            with self.assertRaises(ValueError):
                validate(dict(rows=data), {"0": "text"}, ["overlap"])
        self.assertIn("text", validate(dict(rows=[row]), {"0": "text"}, ["overlap"]))
