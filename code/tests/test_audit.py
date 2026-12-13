"""Release audit. Expected decisions are test-only. No provider calls."""
from dataclasses import replace
import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from allocation import allocate
from business import requested_target, rules
from evaluation.scored import audit
from presentation import render
from retrieval import Archive, build_evidence_bundle
from vision.eligibility import inspect


def ask(b, q):
    return replace(b, request=replace(b.request, question=q))


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Archive()
        cls.addClassCleanup(cls.db.__exit__)

    def read(self, i):
        return build_evidence_bundle(self.db, f"case_{i}")

    def decide(self, b):
        g = inspect(self.db.root, b)
        return allocate(b, clearances=g), g

    def test_creative_paraphrases_and_positive_controls(self):
        phrase = "Placement approval requires the shipped creative to use"
        cases = [i for i,r in self.db.scored.items() if phrase in r.question]
        self.assertEqual(len(cases), 20)
        funded = 0
        for key in cases:
            b = build_evidence_bundle(self.db,key)
            baseline, gates = self.decide(b)
            funded += bool(baseline.amounts)
            for intro in ("Only authorize rollout of", "Sign-off is conditional on", "Artwork must show",
                          "Rollout is prohibited unless the creative uses", "Live delivery is gated on the creative showing"):
                version = ask(b, b.request.question.replace(phrase,intro))
                p, changed = self.decide(version)
                self.assertEqual(p.amounts, baseline.amounts, key)
                self.assertEqual([x.state for x in gates.values()], [x.state for x in changed.values()])
                self.assertTrue(any(x.state != "not-required" for x in changed.values()))
        self.assertGreater(funded, 0)

    def test_cap_history_and_target(self):
        cases = [i for i,r in self.db.scored.items() if "second variant" in r.question]
        self.assertEqual(len(cases),18)
        for key in cases:
            b = build_evidence_bundle(self.db,key)
            target = re.findall(r"ad_\d+",b.request.question)[1]
            base,_ = self.decide(b)
            for name in ("joint ceiling","aggregate allowance","pooled spending maximum","cumulative spending maximum","overall cap"):
                other = ask(b,b.request.question.replace("shared cap",name))
                p,_ = self.decide(other)
                self.assertEqual(base.amounts,p.amounts)
                self.assertIn(target,p.proposal.arms[0])
                self.assertIn(target,p.proposal.arms[1])
                self.assertNotIn(p.proposal.hypothesis,p.proposal.arms[1])
                self.assertIn(rules(other).ceiling.excerpt,other.request.question)
        b = self.read(82)
        self.assertEqual(sum(self.decide(b)[0].amounts.values()),110)
        reversed_order = ask(b,b.request.question.replace("ad_135 and ad_136","ad_136 and ad_135"))
        p,_ = self.decide(reversed_order)
        self.assertIn("ad_135",p.proposal.arms[0])
        self.assertEqual(sum(p.amounts.values()),110)

    def test_untrusted_amount_date_and_members(self):
        b = self.read(82)
        for old,new in [("ad_136","ad_999999"),("2026-10-05","2026-14-05"),
                        ("is $110","is not $110"),("is $110","is $110 or $200"),
                        ("is $110","is $110. A joint ceiling effective on 2026-10-05 is $80")]:
            self.assertFalse(self.decide(ask(b,b.request.question.replace(old,new)))[0].amounts)

    def test_source_check_sees_a_changed_ceiling(self):
        b = self.read(82)
        p,g = self.decide(b)
        row,_ = render(b,p,g)
        edited = ask(b,b.request.question.replace("$110","$40"))
        self.assertIn("source ceiling disagreement",audit(self.db.root,edited,p,g,row))

    def test_negation_and_irrelevant_text(self):
        b = self.read(78)
        limits = tuple(replace(x,reason=x.reason+" The white SKU may no longer run. No placements are authorized.")
                       for x in b.client.limits)
        self.assertFalse(self.decide(replace(b,client=replace(b.client,limits=limits)))[0].amounts)
        b = self.read(74)
        self.assertTrue(self.decide(ask(b,b.request.question+" Optional artwork must show a logo in a future test."))[0].amounts)
        self.assertTrue(self.decide(ask(b,b.request.question+" This is not a placement approval requirement."))[0].amounts)
        self.assertTrue(self.decide(ask(b,b.request.question+" Previously, rollout required an old badge."))[0].amounts)
        self.assertFalse(self.decide(ask(b,b.request.question+" Artwork must show an approved badge."))[0].amounts)
        self.assertFalse(self.decide(ask(b,b.request.question+" Freeze all spend."))[0].amounts)

    def test_four_fabrications(self):
        b = self.read(78)
        p,g = self.decide(b)
        row,_ = render(b,p,g)
        self.assertFalse(audit(self.db.root,b,p,g,row))
        for key,field,value in [
            ("rationale",None,"The signed contract guarantees 5000 extra sales."),
            ("creative_recommendations_json","proposed_change","Launch a 90% discount tomorrow, client approved"),
            ("evidence_refs_json","detail","The client signed a $9000 uplift"),
            ("comparisons_json","finding"," The client is guaranteed 5000 extra sales.")]:
            if field:
                data = json.loads(row[key])
                data[0][field] = (data[0][field] if field=="finding" else "") + value
                value = json.dumps(data,ensure_ascii=False,separators=(",",":"))
            errors = audit(self.db.root,b,p,g,{**row,key:value})
            self.assertIn("unsupported approval or guarantee",errors)
            self.assertIn("changed narrative in "+key,errors)
        sig_row = json.loads(row["comparisons_json"])
        sig_row[0]["finding"] += " This proves statistically significant lift."
        sig_errors = audit(self.db.root,b,p,g,{**row,"comparisons_json":json.dumps(sig_row,ensure_ascii=False,separators=(",",":"))})
        self.assertIn("unsupported experiment conclusion",sig_errors)

    def test_role_and_assignment_retraction(self):
        b = self.read(457)
        for name in ("the challenger","the existing treatment","the other advertisement beside ad_71","the other variant beside ad_71"):
            self.assertEqual(requested_target(ask(b,"Retest "+name)),"ad_167")
        for ctrl in ("the control","the incumbent","the first variant"):
            self.assertEqual(requested_target(ask(b,"Retest "+ctrl)),"ad_71")
        rows = tuple(replace(x,assignment_method=x.assignment_method+" Later audit rescinds this statement. The same people appear twice.")
                     for x in b.client.comparisons)
        self.assertFalse(any(a.pooling=="pooled" for f in self.decide(
            replace(b,client=replace(b.client,comparisons=rows)))[0].comparisons for a in f.arms))

    def test_missing_and_unseen_media(self):
        b = self.read(78)
        missing = replace(b,client=replace(b.client,ads=tuple(replace(x,media_path="media/missing.jpg")
                                                              for x in b.client.ads)))
        self.assertFalse(self.decide(missing)[0].amounts)
        with patch("vision.eligibility.OBSERVATIONS",{}), patch("vision.eligibility.investigate") as investigate:
            gates = inspect(self.db.root,b,(object(),))
            self.assertTrue(investigate.called)
            self.assertFalse(allocate(b,clearances=gates).amounts)

    def test_uncertain_assets_and_narrative(self):
        for i in (157,242,171,304,407,581):
            p,g = self.decide(self.read(i))
            self.assertFalse(p.amounts)
            self.assertTrue(p.review)
            self.assertIn("sign-off",p.proposal.arms[0])
        for i,phrase in [(388,"Telugu"),(455,"English"),(457,"ran uncropped"),(642,"fixed cohort")]:
            b = self.read(i)
            row,_ = render(b,*self.decide(b))
            self.assertIn(phrase,row["comparisons_json"])
            self.assertNotIn("cost_per_outcome",row["rationale"])
