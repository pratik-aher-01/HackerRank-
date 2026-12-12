"""Measurement regression cases, independent identities and worked-example coverage."""
import sys
import unittest
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.metrics import compare_samples, signature
from evaluation.pairs import request_pairs
from evaluation.reference import load_references
from evaluation.verify import verify
from measurement import measure
from measurement.terms import interpret
from retrieval import Archive, build_evidence_bundle


def change(bundle, **fields):
    return replace(bundle, client=replace(bundle.client, **fields))


class MeasurementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Archive() as archive:
            cls.bundles = {i: build_evidence_bundle(archive, i)
                           for i in (*archive.scored, *archive.samples)}
            cls.rows = {i: measure(b) for i, b in cls.bundles.items()}
            cls.plans = load_references(archive.root, {i: cls.bundles[i] for i in archive.samples})
            cls.pairs = request_pairs(archive.root / "marketing_requests.csv")

    def test_all_client_deliveries_and_verifier(self):
        self.assertEqual(sum(map(len, self.rows.values())), 2110)
        for i, b in self.bundles.items():
            self.assertEqual([d.delivery_id for d in b.client.deliveries],
                             [m.delivery_id for m in self.rows[i]])
            for m in self.rows[i]:
                self.assertEqual(verify(b, m), [], (i, m.delivery_id))
                self.assertTrue(m.primary.explanation and m.secondary.explanation)
                for field in (m.primary, m.secondary):
                    self.assertTrue(set(field.rejected) <= b.source_ids())

    def test_worked_measurements(self):
        result = compare_samples(self.rows, self.plans)
        self.assertEqual((result["covered"], result["expected"]), (270, 270))
        for name, counts in result["checks"].items():
            if name != "primary_citation":
                self.assertEqual(counts["matched"], counts["total"], name)
        self.assertEqual(result["checks"]["secondary_null"]["matched"], 64)
        self.assertEqual(result["checks"]["secondary_numeric"]["matched"], 206)
        # The worked plan lists the delivery and omits its qualifying report.
        self.assertEqual(result["mismatches"], [
            ("case_01", ("scope_29", "ad_12"), "primary_citation", ["outcome-report_08"])])
        self.assertIn("delivery_04", self.plans["case_01"].decision_facts()["sources"])
        report = next(o for o in self.bundles["case_01"].client.outcomes
                      if o.report_id == "outcome-report_08")
        self.assertEqual((report.delivery_id, report.count), ("delivery_04", 9))

    def test_signed_replacement_reverses_relative_cost(self):
        first = self.rows["case_164"]
        revised = self.rows["case_323"]
        self.assertEqual(first[0].primary.value, Fraction(11183, 2300))
        self.assertEqual(revised[0].primary.value, Fraction(11183, 1300))
        self.assertLess(first[0].primary.value, first[1].primary.value)
        self.assertGreater(revised[0].primary.value, revised[1].primary.value)
        self.assertIn("outcome-report_2200", revised[0].primary.sources)
        self.assertIn("outcome-report_5211", revised[0].primary.rejected)
        self.assertIn("outcome-report_2197", revised[0].primary.rejected)
        b = self.bundles["case_323"]
        self.assertEqual(measure(change(b, outcomes=b.client.outcomes[::-1])), revised)

    def test_conflicts_and_provisional_reports(self):
        b = self.bundles["case_01"]
        o = next(x for x in b.client.outcomes if x.report_id == "outcome-report_02")
        extra = replace(o, count=9999, report_id="other", reported_on=b.request.as_of,
                        measurement_definition="Provisional count of submissions")
        result = measure(change(b, outcomes=b.client.outcomes + (extra,)))[0]
        self.assertEqual(result.primary.value, 6)
        self.assertIn("other", result.primary.rejected)
        extra = replace(extra, measurement_definition="Rolling count, different population")
        result = measure(change(b, outcomes=b.client.outcomes + (extra,)))[0]
        self.assertTrue(result.unresolved)
        self.assertIsNone(result.primary.value)
        self.assertIn("other", result.primary.rejected)
        extra = replace(extra, event="installs")
        result = measure(change(b, outcomes=b.client.outcomes + (extra,)))[0]
        self.assertEqual(result.primary.value, 6)

    def test_zero_pending_and_absent(self):
        zero = self.rows["case_55"][0].primary
        pending = self.rows["case_260"][0].primary
        self.assertEqual((zero.status, zero.inputs["qualifying_outcomes"]), ("unavailable", 0))
        self.assertEqual(zero.inputs["count_status"], "confirmed")
        self.assertEqual((pending.status, pending.inputs["qualifying_outcomes"]), ("pending", None))
        self.assertIsNone(zero.value)
        self.assertIsNone(pending.value)
        b = self.bundles["case_55"]
        missing = measure(change(b, outcomes=(), secondary=()))[0]
        self.assertEqual(missing.primary.inputs["count_status"], "missing")
        self.assertEqual(missing.secondary.inputs["observation_status"], "missing")
        volume = measure(replace(b, request=replace(b.request, objective="max_confirmed_outcomes")))[0]
        self.assertEqual((volume.primary.value, volume.primary.status), (0, "confirmed"))

    def test_undefined_partial_and_boundary_rates(self):
        b = self.bundles["case_01"]
        review = b.client.secondary[0]
        def result(**kwargs):
            return measure(change(b, secondary=(replace(review, **kwargs),)))[0].secondary
        zero = result(numerator=0, denominator=0)
        self.assertEqual((zero.status, zero.value, zero.meets_limit), ("unavailable", None, None))
        self.assertEqual(result(numerator=0).value, 0)
        for partial in (result(window_days=3), result(reported_on=b.client.deliveries[0].delivery_date)):
            self.assertEqual(partial.status, "partial_window")
            self.assertIsNone(partial.meets_limit)
        self.assertTrue(result(numerator=1, denominator=10).meets_limit)
        self.assertFalse(result(numerator=10001, denominator=100000).meets_limit)
        self.assertFalse(self.rows["case_11"][0].secondary.meets_limit)
        self.assertTrue(self.rows["case_11"][1].secondary.meets_limit)

    def test_latest_matching_audit_can_be_pending(self):
        m = self.rows["case_189"][1]
        self.assertEqual(m.secondary.status, "pending")
        self.assertIsNone(m.secondary.meets_limit)
        self.assertEqual(len(m.secondary.rejected), 2)
        self.assertEqual(self.rows["case_161"][2].primary.inputs["qualifying_outcomes"], 83)
        self.assertEqual(self.rows["case_161"][2].secondary.value, Fraction(2700, 215))

    def test_bounded_audit_is_not_a_settled_point_estimate(self):
        for case, upper, passes in (("case_642", 2, True), ("case_643", 3, False)):
            metric = self.rows[case][1].secondary
            self.assertEqual(metric.inputs["worst_pct"], upper)
            self.assertIs(metric.inputs["worst_passes"], passes)
            self.assertIsNone(metric.value)
            self.assertIsNone(metric.meets_limit)
            self.assertEqual(metric.status, "pending")

    def test_unit_terms_and_booking_math(self):
        m = self.rows["case_59"][1]
        self.assertEqual(m.primary.status, "projected")
        self.assertEqual(m.primary.inputs["projected_outcomes"], 21)
        self.assertEqual(m.primary.inputs["total_incentive_usd"], Decimal("11.55"))
        self.assertEqual(m.primary.value, Decimal("46.65"))
        self.assertIn("ad-limit_737", m.primary.sources)
        self.assertEqual(self.rows["case_54"][1].primary.value, 7)
        b = self.bundles["case_36"]
        adjusted = replace(b, request=replace(b.request, incentive_cost_usd=Decimal(5)))
        self.assertEqual(measure(adjusted)[0].primary.value, Decimal("4819.36"))
        self.assertEqual(measure(adjusted)[0].primary.inputs["incentive_usd"], 0)
        future = replace(b.request, question=b.request.question.replace("2026-12-15", "2027-01-01"))
        self.assertIsNone(measure(replace(b, request=future))[0].primary.value)

    def test_spending_constraints_are_local_and_shared(self):
        rows = self.rows["case_62"]
        self.assertEqual(rows[0].restrictions.capacity, 0)
        self.assertEqual(rows[0].restrictions.ceiling_usd, 0)
        self.assertEqual(rows[1].restrictions.ceiling_usd, 62)
        self.assertIn("ad-limit_137", rows[0].restrictions.rejected)
        self.assertEqual(self.rows["case_01"][1].restrictions.capacity, 12)
        self.assertEqual(self.rows["case_01"][1].restrictions.ceiling_usd, 55)
        a, b = self.rows["case_82"]
        self.assertEqual(a.terms.shared_cap, 110)
        self.assertEqual(a.terms.shared_ads, (a.ad_id, b.ad_id))
        self.assertEqual((a.restrictions.ceiling_usd, b.restrictions.ceiling_usd), (72, 53))
        by_ad = {m.ad_id: m.restrictions for m in self.rows["case_188"]}
        self.assertEqual(by_ad["ad_34"].ceiling_usd, 118)
        self.assertEqual(by_ad["ad_33"].ceiling_usd, 150)
        self.assertEqual(by_ad["ad_34"].sources[2], "ad-limit_662")
        self.assertEqual(by_ad["ad_33"].sources[2], "ad-limit_665")
        self.assertEqual(self.rows["case_164"][2].restrictions.ceiling_usd, 0)
        self.assertTrue(self.rows["case_293"][0].unresolved)

    def test_independent_checks_reject_corruption(self):
        b = self.bundles["case_59"]
        m = self.rows["case_59"][0]
        for bad in (replace(m, primary=replace(m.primary, value=m.primary.value + 1)),
                    replace(m, secondary=replace(m.secondary, value=Fraction(99))),
                    replace(m, secondary=replace(m.secondary, meets_limit=not m.secondary.meets_limit)),
                    replace(m, primary=replace(m.primary, sources=("unrelated",))),
                    replace(m, primary=replace(m.primary, inputs={**m.primary.inputs, "projected_outcomes": 999})),
                    replace(m, restrictions=replace(m.restrictions, ceiling_usd=Decimal(999)))):
            self.assertTrue(verify(b, bad))

    def test_interpreter_boundary(self):
        b = self.bundles["case_01"]
        def longer_review(bundle, d, limit):
            return replace(interpret(bundle, d, limit), secondary_days=14)
        self.assertEqual(measure(b, longer_review)[0].secondary.status, "partial_window")
        self.assertEqual(measure(b)[0].secondary.status, "confirmed")

    def test_pair_sensitivity_and_scale_invariance(self):
        self.assertEqual(len(self.pairs), 171)
        for left, right in self.pairs:
            self.assertNotEqual(self.rows[left][0].delivery_id, self.rows[right][0].delivery_id)
        self.assertNotEqual(signature(self.rows["case_164"], "primary"),
                            signature(self.rows["case_323"], "primary"))
        self.assertEqual(signature(self.rows["case_164"], "secondary"),
                         signature(self.rows["case_323"], "secondary"))
        b = self.bundles["case_01"]
        scaled = change(b, secondary=tuple(replace(r, numerator=r.numerator * 2,
                        denominator=r.denominator * 2) if r.numerator is not None else r
                        for r in b.client.secondary))
        self.assertEqual(signature(measure(b), "secondary"), signature(measure(scaled), "secondary"))
