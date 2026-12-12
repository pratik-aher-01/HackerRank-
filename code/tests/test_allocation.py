"""Test allocation independently of any scored answers or worked-plan selection."""
import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from allocation import allocate
from allocation.engine import _flexible
from evaluation.allocation import benchmark_allocations, verify_plan
from evaluation.reference import load_references
from retrieval import Archive, build_evidence_bundle


def alter(plan, amounts):
    """Change amounts while conserving the original budget to isolate other failures."""
    budget = sum(plan.amounts.values()) + plan.unallocated
    changed = tuple(replace(d, amount=Decimal(amounts.get(d.candidate.key, 0)))
                    for d in plan.decisions)
    return replace(plan, decisions=changed, unallocated=budget - sum(d.amount for d in changed))


class AllocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Archive() as archive:
            cls.b = {i: build_evidence_bundle(archive, i) for i in (*archive.samples, *archive.scored)}
            cls.samples = load_references(archive.root, {i: cls.b[i] for i in archive.samples})

    def test_worked_allocations_and_full_run(self):
        report = benchmark_allocations(self.b, self.samples)
        self.assertEqual(report["scored"], 500)
        self.assertEqual(sum(report["coverage"].values()), 500)
        self.assertEqual(Decimal(report["total_budget"]),
                         Decimal(report["total_funded"]) + Decimal(report["total_unallocated"]))
        self.assertFalse(report["sample_violations"])
        self.assertFalse(report["scored_violations"])
        self.assertFalse(report["mismatches"])
        self.assertEqual(report["matches"]["placement_sets"], 37)
        self.assertEqual(report["matches"]["matching_amounts"], 59)
        self.assertEqual(report["matches"]["unallocated"], 37)

    def test_scope_and_individual_caps(self):
        b = self.b["case_16"]
        p = allocate(b)
        self.assertEqual(p.amounts["scope_93", "ad_69"], 30)
        self.assertEqual(p.amounts["scope_93", "ad_70"], 45)
        self.assertEqual(p.unallocated, 36)
        bad = alter(p, {**p.amounts, ("scope_93", "ad_70"): 46})
        self.assertIn("scope cap", verify_plan(b, bad))
        bad = alter(p, {**p.amounts, ("scope_93", "ad_69"): 31, ("scope_93", "ad_70"): 44})
        self.assertIn("individual ceiling", verify_plan(b, bad))
        self.assertIn("budget conservation", verify_plan(b, replace(p, unallocated=Decimal(37))))

    def test_shared_cap_and_nontransferable_capacity(self):
        b = self.b["case_82"]
        p = allocate(b)
        self.assertEqual(sum(p.amounts.values()), 110)
        self.assertIn("shared", p.explanation)
        bad = alter(p, {("scope_1381", "ad_135"): 72, ("scope_1382", "ad_136"): 39})
        self.assertIn("shared ad cap", verify_plan(b, bad))
        b = self.b["case_62"]
        p = allocate(b)
        self.assertNotIn(("scope_674", "ad_135"), p.amounts)
        self.assertEqual(p.amounts["scope_675", "ad_136"], 62)
        b = self.b["case_01"]
        limited = replace(b, client=replace(b.client, limits=tuple(
            replace(lim, remaining_capacity=2) for lim in b.client.limits)))
        p = allocate(limited)
        key = ("scope_110", "ad_12")
        self.assertEqual(p.amounts[key], 18)
        self.assertIn("fulfillment capacity", verify_plan(limited, alter(p, {key: "18.01"})))

    def test_crossing_cap_counterexample(self):
        # A and B compete for one scope. A and C share a cross-market cap.
        # Spending the dollar on A yields 10, spending on B and C yields 18.
        b = self.b["case_01"]
        base = allocate(b).decisions[0].candidate
        b = replace(b, request=replace(b.request, budget_usd=Decimal(2)))
        rows = [replace(base, key=key, ceiling=Decimal(1), merit=Fraction(value),
                        shared_cap=Decimal(1), shared_ads=("A", "C"), blockers=())
                for key, value in [(("X", "A"), 10), (("X", "B"), 9), (("Y", "C"), 9)]]
        funded, method = _flexible(b, rows, {"X": Decimal(1), "Y": Decimal(1)})
        self.assertEqual(method, "crossing caps enumeration")
        self.assertEqual(funded, {("X", "B"): 1, ("Y", "C"): 1})

    def test_threshold_and_pending(self):
        b = self.b["case_43"]
        stricter = replace(b, request=replace(b.request, question=b.request.question.replace(
            "at least 9", "at least 21")))
        p = allocate(stricter)
        self.assertFalse(p.amounts)
        self.assertIn("insufficient evidence", verify_plan(stricter, alter(p, {("scope_333", "ad_41"): 1})))
        self.assertFalse(allocate(self.b["case_13"]).amounts)
        self.assertEqual(allocate(self.b["case_34"]).unallocated, 0)
        b = self.b["case_01"]
        p = allocate(b)
        self.assertIn("secondary limit", verify_plan(b, alter(p, {("scope_110", "ad_13"): 1})))
        self.assertIn("unsettled secondary", verify_plan(b, alter(p, {("scope_29", "ad_12"): 1})))
        b = self.b["case_164"]
        self.assertIn("ineligible scope or ad", verify_plan(
            b, alter(allocate(b), {("scope_401", "ad_01"): 1})))

    def test_uncapped_extrapolation_and_signed_forecast_are_distinct(self):
        p = allocate(self.b["case_70"])
        funded = next(x for x in p.decisions if x.amount)
        self.assertTrue(funded.extrapolation)
        self.assertGreater(funded.amount, funded.candidate.evidence[0].primary.inputs["spend_usd"])
        self.assertFalse(any(x.extrapolation for x in allocate(self.b["case_293"]).decisions))

    def test_signed_revision_and_uncertainty_change_funding(self):
        self.assertEqual(set(allocate(self.b["case_164"]).amounts), {("scope_400", "ad_01")})
        self.assertEqual(set(allocate(self.b["case_323"]).amounts), {("scope_490", "ad_05")})
        for case, ad in (("case_642", "ad_191"), ("case_643", "ad_107")):
            p = allocate(self.b[case])
            self.assertEqual([k[1] for k in p.amounts], [ad])

    def test_additional_audit_cannot_be_ignored(self):
        b = self.b["case_382"]
        p = allocate(b)
        self.assertTrue(p.amounts)
        audit_failed = replace(b, client=replace(b.client, secondary=tuple(
            replace(x, numerator=1) if x.metric == "live_mode_misrouting_rate" else x
            for x in b.client.secondary)))
        self.assertFalse(allocate(audit_failed).amounts)
        self.assertIn("separate routing requirement", verify_plan(audit_failed, p))

    def test_exclusive_blocks_and_losses(self):
        b = self.b["case_54"]
        p = allocate(b)
        self.assertGreater(Fraction(7, 71), Fraction(11, 150))
        self.assertEqual(p.amounts, {("scope_336", "ad_41"): 150})
        self.assertEqual(p.unallocated, 10)
        self.assertIn("indivisible quote", verify_plan(b, alter(p, {("scope_336", "ad_41"): 149})))
        self.assertIn("mutually exclusive alternatives", verify_plan(
            b, alter(p, {("scope_336", "ad_41"): 1, ("scope_336", "ad_42"): 71})))
        b = self.b["case_470"]
        p = allocate(b)
        self.assertEqual(p.unallocated, b.request.budget_usd)
        self.assertTrue(all(x.candidate.merit < 0 for x in p.decisions if x.candidate.merit))
        self.assertEqual(next(iter(allocate(self.b["case_59"]).amounts))[1], "ad_101")

    def test_package_enumeration_and_overlapping_rights(self):
        b = self.b["case_293"]
        p = allocate(b)
        self.assertEqual(len(p.alternatives), 7)
        self.assertEqual(sorted(p.amounts.values()), [60, 60])
        best = next(x for x in p.alternatives if x.options == p.selected)
        self.assertEqual((best.outcomes, best.adverse, best.reviewed), (20, 4, 40))
        self.assertFalse(best.reasons)
        self.assertIn("overlapping, partial or omitted booking lines",
                      verify_plan(b, replace(p, selected=p.selected + ("bundle",))))
        b = self.b["case_442"]
        p = allocate(b)
        self.assertEqual(p.selected, ("bundle",))
        self.assertEqual(sorted(p.amounts.values()), [42, 58])
        self.assertEqual(p.unallocated, 20)
        standalones = p.options[:2]
        bad = alter(p, {o.lines[0].key: o.lines[0].amount for o in standalones})
        self.assertIn("market secondary limit", verify_plan(
            b, replace(bad, selected=tuple(o.name for o in standalones))))
        # The same problem with a different market ceiling must change the answer.
        relaxed = replace(b, request=replace(b.request, question=b.request.question.replace("12%", "15%")))
        self.assertEqual(allocate(relaxed).unallocated, 0)
        malformed = replace(b, request=replace(b.request, question=b.request.question.replace(
            "bundle projects", "bundle omits")))
        self.assertTrue(allocate(malformed).review)
        self.assertFalse(allocate(malformed).amounts)

    def test_deduplicated_arm_and_creative_holds(self):
        p = allocate(self.b["case_107"])
        winner = next(d for d in p.decisions if d.amount)
        self.assertEqual(len(winner.candidate.evidence), 2)
        self.assertEqual(winner.candidate.secondary_pct, Fraction(8000, 936))
        self.assertEqual([k[1] for k in allocate(self.b["case_161"]).amounts], ["ad_92"])
        for case in ("case_219", "case_596"):
            self.assertTrue(allocate(self.b[case]).review)
        b = self.b["case_638"]
        p = allocate(b)
        self.assertFalse(p.amounts)
        self.assertTrue(p.review)
        self.assertIn("unresolved approval", verify_plan(b, alter(p, {p.decisions[0].candidate.key: 10})))
