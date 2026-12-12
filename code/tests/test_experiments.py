"""Offline regression tests on filtered records and counterfactual changes."""
import sys
import unittest
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from allocation import allocate
from evaluation.allocation import verify_plan
from experiments.semantics import interpret
from experiments.trials import Quote, assess
from retrieval import Archive, build_evidence_bundle


def edit(b, **fields):
    return replace(b, client=replace(b.client, **fields))


def descriptions(b, text):
    return edit(b, comparisons=tuple(replace(x, assignment_method=text) for x in b.client.comparisons))


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = cls.enterClassContext(Archive())

    def case(self, number):
        return build_evidence_bundle(self.archive, f"case_{number:02d}")

    def plan(self, b):
        p = allocate(b)
        self.assertEqual(verify_plan(b, p), [])
        return p

    def test_pooled_counts_and_spend(self):
        f, = self.plan(self.case(107)).comparisons
        a, t = f.arms
        self.assertEqual(f.support, "observational")
        self.assertEqual((t.pooling, t.outcomes, t.spend), ("pooled", 168, Decimal("582.48")))
        self.assertEqual(t.primary, Fraction(58248, 16800))
        self.assertEqual(t.secondary_pct, Fraction(8000, 936))
        self.assertNotEqual(t.secondary_pct, (8 + Fraction(3200, 336)) / 2)
        self.assertEqual(f.primary_delta, t.primary - a.primary)
        self.assertEqual(f.secondary_delta_pp, t.secondary_pct - a.secondary_pct)

    def test_correction_flips_the_feasible_leader(self):
        original = self.plan(self.case(449)).comparisons[0]
        corrected = self.plan(self.case(161)).comparisons[0]
        self.assertEqual(original.arms[1].secondary_pct, Fraction(5000, 545))
        self.assertEqual(corrected.arms[1].secondary_pct, Fraction(5700, 545))
        self.assertEqual(original.leading_arm, original.arms[1].arm_id)
        self.assertEqual(corrected.leading_arm, corrected.arms[0].arm_id)
        self.assertEqual(corrected.arms[1].outcomes, 113)
        self.assertLess(corrected.primary_delta, 0)

    def test_assignment_paraphrase_and_unknown(self):
        b = self.case(107)
        paraphrase = descriptions(b, "Assigned by lottery. Each participant appeared once in non-overlapping batches.")
        f, = self.plan(paraphrase).comparisons
        self.assertEqual(f.support, "element")
        self.assertEqual(f.arms[1].pooling, "pooled")
        opaque = descriptions(b, "Traffic was divided between variants.")
        self.assertEqual(self.plan(opaque).comparisons[0].arms[1].pooling, "blocked")
        local = descriptions(b, "One assignment per user within each batch only.")
        self.assertEqual(self.plan(local).comparisons[0].arms[1].pooling, "blocked")

    def test_synthetic_minimum_limit(self):
        b = self.case(1)
        r = replace(b.request, secondary_operator=">=", secondary_limit_pct=Decimal(12))
        f, = self.plan(replace(b, request=r)).comparisons
        self.assertEqual([x.meets_limit for x in f.arms], [True, False])
        self.assertEqual(f.leading_arm, f.arms[0].arm_id)

    def test_contradictions_override_good_roster(self):
        b = self.case(107)
        rows = b.client.comparisons
        for extra in ("The roster failed its final audit.", "Some households were counted twice.",
                      "Replacements joined the second batch.", "The groups overlap."):
            with self.subTest(extra):
                changed = replace(rows[-1], assignment_method=rows[-1].assignment_method + " " + extra)
                p = self.plan(edit(b, comparisons=(*rows[:-1], changed)))
                f, = p.comparisons
                self.assertEqual(f.arms[1].pooling, "blocked")
                self.assertIsNone(f.arms[1].outcomes)
                self.assertIsNone(f.leading_arm)
                self.assertNotEqual(p.amounts, allocate(b).amounts)

    def test_inconsistent_assignment_and_observation(self):
        b = self.case(41)
        a, t = b.client.comparisons
        mixed = edit(b, comparisons=(a, replace(t, assignment_method="Observational cohort.")))
        f, = self.plan(mixed).comparisons
        self.assertEqual((f.design.assignment, f.support), ("conflicting", "inconclusive"))
        both = descriptions(b, "Observational cohort. No randomization.")
        self.assertEqual(self.plan(both).comparisons[0].support, "observational")
        conflict = descriptions(b, "Randomized assignment. Participants self-selected.")
        self.assertEqual(self.plan(conflict).comparisons[0].design.assignment, "conflicting")

    def test_audience_label_is_not_a_roster_replacement(self):
        self.assertEqual(self.plan(self.case(632)).comparisons[0].support, "element")
        self.assertEqual(self.plan(self.case(184)).comparisons[0].support, "whole_ad")

    def test_seven_split_holds(self):
        for n in (52, 58, 219, 541, 596, 638, 639):
            with self.subTest(n):
                p = self.plan(self.case(n))
                f, = p.comparisons
                self.assertEqual(f.arms[1].pooling, "blocked")
                self.assertIsNone(f.primary_delta)
                for d in p.decisions:
                    if any(m.delivery_id in f.arms[1].deliveries for m in d.candidate.evidence):
                        self.assertFalse(d.amount)
                        self.assertIsNone(d.candidate.merit)

    def test_semantic_override_cannot_fix_structural_contamination(self):
        def optimistic(rows):
            return replace(interpret(rows), assignment="randomized", concerns=(), unique_units=True)

        b = self.case(219)
        p = allocate(b, optimistic)
        self.assertEqual(p.comparisons[0].arms[1].pooling, "blocked")
        self.assertFalse(verify_plan(b, p, optimistic))

    def test_duplicate_delivery_even_across_arms(self):
        b = self.case(41)
        a, t = b.client.comparisons
        p = self.plan(edit(b, comparisons=(a, replace(t, delivery_id=a.delivery_id))))
        self.assertTrue(all(x.pooling == "blocked" for x in p.comparisons[0].arms))

    def test_report_and_flight_windows(self):
        for n in (41, 107):
            b = self.case(n)
            last = b.client.comparisons[-1].delivery_id
            shifted = edit(b, secondary=tuple(replace(x, window_days=x.window_days + 2)
                           if x.delivery_id == last else x for x in b.client.secondary))
            f, = self.plan(shifted).comparisons
            self.assertIsNone(f.secondary_delta_pp)
            self.assertIsNone(f.leading_arm)
            earlier = edit(b, deliveries=tuple(replace(d, delivery_date=d.delivery_date - timedelta(days=1))
                           if d.delivery_id == last else d for d in b.client.deliveries))
            self.assertEqual(self.plan(earlier).comparisons[0].support, "inconclusive")

    def test_definition_conflict(self):
        b = self.case(107)
        reports = tuple(replace(x, measurement_definition="per " + x.delivery_id)
                        if x.event == b.request.success_event else x for x in b.client.outcomes)
        f, = self.plan(edit(b, outcomes=reports)).comparisons
        self.assertIsNone(f.primary_delta)
        self.assertEqual(f.arms[1].pooling, "blocked")

    def test_catalog_confounders_and_served_windows(self):
        for n, support in ((41, "element"), (134, "whole_ad"), (640, "element"), (641, "whole_ad")):
            self.assertEqual(self.plan(self.case(n)).comparisons[0].support, support)
        f, = self.plan(self.case(32)).comparisons
        self.assertEqual(set(f.varied), {"composition", "flavor"})
        self.assertEqual(f.support, "whole_ad")
        f, = self.plan(self.case(394)).comparisons
        self.assertTrue(f.playback_ms)
        self.assertIn("playback window", f.varied)
        self.assertEqual(f.support, "inconclusive")
        self.assertIn("destination", self.plan(self.case(241)).comparisons[0].varied)

    def test_incomplete_evidence_preserves_pending(self):
        f, = self.plan(self.case(642)).comparisons
        self.assertEqual(f.support, "pending")
        self.assertIsNone(f.arms[1].meets_limit)
        self.assertIsNone(f.leading_arm)

    def test_trial_anchor_and_condition(self):
        p = self.plan(self.case(1))
        self.assertIn("Seattle", p.proposal.arms[0])
        self.assertEqual(p.comparisons[0].primary_delta, 3)
        self.assertEqual(p.comparisons[0].secondary_delta_pp, -8)
        self.assertEqual(p.comparisons[0].leading_arm, p.comparisons[0].arms[1].arm_id)
        self.assertIn("ad_46", self.plan(self.case(55)).proposal.arms[0])
        self.assertIsNone(self.plan(self.case(260)).proposal)

    def test_quoted_test_does_not_reserve_rollout_budget(self):
        for n, balance in ((636, 60), (637, 30)):
            p = self.plan(self.case(n))
            trial, = p.proposal.slots
            self.assertEqual(trial.cost, 50)
            self.assertEqual(trial.balance_after_estimate, balance - 50)
            self.assertEqual(p.unallocated, balance)
            self.assertEqual(trial.fits_budget, balance >= 50)
        slot, = self.plan(self.case(50)).proposal.slots
        self.assertEqual(slot.cost, 50)
        self.assertEqual(slot.quote.setup, 6)
        self.assertEqual(slot.result_date, slot.quote.deadline)
        self.assertFalse(self.plan(self.case(88)).proposal.slots[0].fits_budget)

    def test_timing_capacity_and_ceiling(self):
        a = self.plan(self.case(138)).proposal.slots[0]
        t = self.plan(self.case(426)).proposal.slots[0]
        self.assertTrue(a.fits_deadline)
        self.assertFalse(t.fits_deadline)
        self.assertEqual(self.plan(self.case(433)).proposal.preferred_slot, "Accelerated")
        self.assertIsNone(self.plan(self.case(459)).proposal.preferred_slot)
        q = Quote("note", "late", Decimal(10), Decimal(5), minimum_per_arm=13,
                  available_per_arm=13, daily_per_arm=12, reporting_days=2,
                  start=date(2026, 1, 1), deadline=date(2026, 1, 4))
        self.assertEqual(assess(q, 25, 25).result_date, date(2026, 1, 5))
        self.assertFalse(assess(q, 25, 24).fits_budget)
        self.assertTrue(assess(replace(q, daily_per_arm=None), 25, 25).blockers)

    def test_verifier_detects_tampering(self):
        b = self.case(107)
        p = self.plan(b)
        f, = p.comparisons
        a, t = f.arms
        for bad in (replace(t, spend=0), replace(t, outcomes=1), replace(t, sources=()),
                    replace(t, secondary_pct=0), replace(t, deliveries=t.deliveries[:1])):
            self.assertTrue(verify_plan(b, replace(p, comparisons=(replace(f, arms=(a, bad)),))))
        self.assertTrue(verify_plan(b, replace(p, comparisons=(replace(f, support="element"),))))
        self.assertTrue(verify_plan(b, replace(p, comparisons=(replace(f, leading_arm=a.arm_id),))))
        self.assertTrue(verify_plan(b, replace(p, comparisons=())))
        b = self.case(433)
        p = self.plan(b)
        s, t = p.proposal.slots
        for bad in (replace(s, cost=0), replace(s, result_date=s.quote.start)):
            self.assertTrue(verify_plan(b, replace(p, proposal=replace(p.proposal, slots=(bad, t)))))

    def test_uncapped_exposure(self):
        excess = Decimal(0)
        for n in (70, 74, 348, 422, 634):
            d, = [x for x in self.plan(self.case(n)).decisions if x.scale_check]
            check = d.scale_check
            self.assertGreater(check.confirmed_outcomes, check.minimum)
            self.assertEqual(check.observed_spend + check.additional_exposure, d.amount)
            self.assertLess(check.break_even_yield_ratio, 1)
            excess += check.additional_exposure
        self.assertEqual(excess, Decimal("239.49"))
