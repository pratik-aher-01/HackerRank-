"""Integration checks against the supplied archive plus adversarial in-memory changes."""
import csv
import json
import re
import sqlite3
import sys
import unittest
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.pairs import changed_sources, request_pairs
from models import AdLimit
from retrieval import Archive, build_evidence_bundle, retrieve_with_trace
from retrieval.archive import DATASET
from retrieval.evidence import exclusion_reasons, record_key


def raw_rows(table):
    path = DATASET / f"{table}.sqlite"
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        # table comes only from the fixed names in this test.
        return [dict(row) for row in connection.execute(f'SELECT * FROM "{table}"')]
    finally:
        connection.close()


def plain(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = Archive()
        cls.addClassCleanup(cls.archive.__exit__)
        cls.results = {i: retrieve_with_trace(cls.archive, i)
                       for i in (*cls.archive.scored, *cls.archive.samples)}

    def test_all_requests_and_briefs(self):
        self.assertEqual((len(self.archive.scored), len(self.archive.samples)), (500, 37))
        self.assertEqual(len(self.results), 537)
        self.assertEqual(len({b.brief.campaign_id for b, _ in self.results.values()}), 30)
        for i, (b, t) in self.results.items():
            self.assertEqual(b.request.case_id, i)
            self.assertEqual(t.case_id, i)
            self.assertEqual(b.request.campaign_id, b.brief.campaign_id)
            self.assertIn(b.brief.campaign_id, b.brief.markdown)
            self.assertTrue(b.brief.description and b.brief.primary_metric and b.brief.qualifying_outcome)
            self.assertIsInstance(b.request.budget_usd, Decimal)
            self.assertIsInstance(b.request.secondary_limit_pct, Decimal)
            self.assertLessEqual(b.request.as_of, b.request.decision_deadline)
            self.assertTrue(b.client.scopes and b.client.deliveries)

    def test_full_source_projection(self):
        """Independent table scans verify every client row and field, including absences."""
        scopes = raw_rows("case_scopes")
        deliveries = raw_rows("delivery_report")
        ads = {r["ad_id"]: r for r in raw_rows("ads")}
        owners = {r["scope_id"]: r["case_id"] for r in scopes}
        parent = {r["delivery_id"]: r["scope_id"] for r in deliveries}
        self.assertEqual(len(owners), len(scopes))
        self.assertEqual(len(parent), len(deliveries))
        self.assertEqual(set(owners.values()) - {None}, set(self.results))
        expected = defaultdict(lambda: defaultdict(list))
        exclusions = defaultdict(Counter)
        sources = {
            "scopes": scopes, "deliveries": deliveries,
            "outcomes": raw_rows("outcome_reports"), "secondary": raw_rows("secondary_reports"),
            "segments": raw_rows("video_segment_metrics"), "limits": raw_rows("ad_limits"),
            "comparisons": raw_rows("ab_tests"),
        }
        self.assertEqual([len(x) for x in sources.values()], [1239, 2155, 4571, 2193, 594, 792, 210])
        self.assertEqual(len(ads), 221)
        for name, rows in sources.items():
            for row in rows:
                sid = row["scope_id"] if "scope_id" in row else parent[row["delivery_id"]]
                i = owners[sid]
                if "ad_id" in row:
                    ad = ads[row["ad_id"]]
                    self.assertEqual(ad["ad_source"], "campaign" if i else "peer")
                    if i:
                        self.assertEqual(ad["campaign_id"], self.results[i][0].request.campaign_id)
                if not i:
                    continue
                cutoff = self.results[i][0].request.as_of.isoformat()
                if any(row.get(field, "") > cutoff for field in
                       ("delivery_date", "reported_on", "effective_on")):
                    exclusions[i][row.get("report_id") or row["limit_id"]] += 1
                else:
                    expected[i][name].append(row)
        for i, (bundle, trace) in self.results.items():
            with self.subTest(case=i):
                self.assertEqual(Counter(x["source_id"] for x in trace.excluded), exclusions[i])
                fields = expected[i]
                fields["ads"] = [ads[k] for k in {d["ad_id"] for d in fields["deliveries"]}]
                for name, actual in vars(bundle.client).items():
                    raw = Counter(tuple(sorted(r.items())) for r in fields[name])
                    got = Counter(tuple(sorted((k, plain(v)) for k, v in vars(r).items())) for r in actual)
                    self.assertEqual(got, raw, (i, name))
                    self.assertTrue(all(n == 1 for n in got.values()))

    def test_read_only_and_unknown_identifiers(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.archive._db.execute("CREATE TABLE main.forbidden(x)")
        for bad in ("", "case_99999", "case_01' OR 1=1 --"):
            with self.assertRaises(KeyError):
                build_evidence_bundle(self.archive, bad)
        self.assertEqual(self.archive.get_deliveries("' OR 1=1 --"), ())
        with self.assertRaises(KeyError):
            self.archive.get_ad_details("unknown")

    def test_peers_and_explicit_extracts(self):
        peer_count = 0
        for b, _ in self.results.values():
            requested = set(re.findall(r"\bdelivery_\d+\b", b.request.question))
            local = {d.delivery_id for d in b.client.deliveries}
            peer = {d.delivery_id for d in b.peers.deliveries}
            self.assertTrue(requested <= local | peer)
            if requested:
                self.assertEqual(peer, requested - local)
            self.assertFalse(b.client.source_ids() & b.peers.source_ids())
            self.assertTrue(all(s.case_id is None and s.eligible is None for s in b.peers.scopes))
            self.assertTrue(all(a.ad_source == "peer" and a.campaign_id == b.request.campaign_id
                                for a in b.peers.ads))
            self.assertTrue(all(r.delivery_id in peer for r in b.peers.outcomes + b.peers.secondary))
            peer_count += bool(peer)
        self.assertEqual(peer_count, 19)

    def test_media_and_nullability(self):
        ads = [self.archive.get_ad_details(r["ad_id"]) for r in raw_rows("ads")]
        paths = {p for a in ads for p in a.media_paths}
        actual = {p.relative_to(DATASET).as_posix() for p in (DATASET / "media").rglob("*") if p.is_file()}
        self.assertEqual(paths, actual)
        self.assertEqual(len(paths), 88)
        self.assertEqual(Counter(len(a.media_paths) for a in ads), {0: 8, 1: 207, 3: 3, 8: 3})
        self.assertEqual(sum(a.ad_copy is None for a in ads), 3)
        self.assertEqual(sum(a.cta is None for a in ads), 18)
        self.assertTrue(any(b.request.incentive_cost_usd is None for b, _ in self.results.values()))
        for b, _ in self.results.values():
            for a in b.client.ads:
                self.assertIs(a, self.archive.get_ad_details(a.ad_id))
            for s in b.client.scopes:
                self.assertTrue(s.eligibility_reason)
                if s.eligible is False:
                    self.assertIn("ineligible", s.eligibility_reason)

    def test_trace_and_dates(self):
        for b, t in self.results.values():
            trace = json.loads(json.dumps(asdict(t), default=str))
            self.assertEqual(trace["as_of"], b.request.as_of.isoformat())
            self.assertEqual(trace["decision_deadline"], b.request.decision_deadline.isoformat())
            considered = {k for c in t.calls for k in c["considered"]}
            excluded = {r["source_id"] for r in t.excluded}
            self.assertTrue(excluded <= considered)
            self.assertTrue(all(x["reasons"] for x in t.excluded))
            self.assertFalse(b.source_ids() & excluded)
            for group in (b.client, b.peers):
                for r in (group.outcomes + group.secondary + group.limits + group.comparisons +
                          group.segments + group.deliveries):
                    self.assertIn(record_key(r), considered - excluded)
                    self.assertLessEqual(getattr(r, "reported_on", date.min), b.request.as_of)
                    self.assertLessEqual(getattr(r, "effective_on", date.min), b.request.as_of)
                    self.assertLessEqual(getattr(r, "delivery_date", date.min), b.request.as_of)
                for d in group.deliveries:
                    self.assertIsInstance(d.spend_usd, Decimal)
        self.assertEqual(sum(bool(t.excluded) for _, t in self.results.values()), 232)
        self.assertEqual(sum(len(t.excluded) for _, t in self.results.values()), 309)

    def test_status_is_per_snapshot(self):
        rows = [r for b, _ in self.results.values() for r in b.client.outcomes]
        self.assertTrue(any(r.count == 0 and r.status == "confirmed" for r in rows))
        pending = next(r for r in rows if r.count is None)
        self.assertEqual(pending.status, "pending")
        self.assertEqual(replace(pending, settles_on=None).status, "unavailable")
        self.assertTrue(any(r.status == "pending" and r.settles_on <= b.request.as_of
                            for b, _ in self.results.values() for r in b.client.outcomes))
        secondary = next(r for b, _ in self.results.values() for r in b.client.secondary
                         if r.numerator == 0)
        self.assertEqual(secondary.status, "confirmed")
        self.assertEqual(replace(secondary, denominator=0).status, "unavailable")
        self.assertEqual(replace(secondary, numerator=None, denominator=None).status, "unavailable")
        self.assertTrue(any(x["status"] == "no_visible_outcome"
                            for _, t in self.results.values() for x in t.missing))

    def test_cutoff_boundaries_and_future_mutation(self):
        b, t = self.results["case_164"]
        cutoff = b.request.as_of
        tomorrow = cutoff + timedelta(days=1)
        self.assertEqual(exclusion_reasons(replace(b.client.deliveries[0], delivery_date=tomorrow),
                                           cutoff), ["future_delivery"])
        for kind in ("outcomes", "secondary", "comparisons", "segments", "limits"):
            source = next(getattr(case.client, kind)[0] for case, _ in self.results.values()
                          if getattr(case.client, kind))
            if isinstance(source, AdLimit):
                source = replace(source, effective_on=cutoff)
                self.assertEqual(exclusion_reasons(replace(source, reported_on=cutoff,
                                 effective_on=tomorrow), cutoff), ["not_yet_effective"])
            self.assertEqual(exclusion_reasons(replace(source, reported_on=cutoff), cutoff), [])
            self.assertEqual(exclusion_reasons(replace(source, reported_on=tomorrow), cutoff),
                             ["future_publication"])
        original = self.archive.get_outcome_reports

        def poison(delivery_id):
            return tuple(replace(r, count=99999999, measurement_definition="POISON")
                         if r.reported_on > cutoff else r for r in original(delivery_id))

        self.assertTrue(t.excluded)
        with patch.object(self.archive, "get_outcome_reports", side_effect=poison):
            bundle, trace = retrieve_with_trace(self.archive, b.request.case_id)
        self.assertEqual(bundle, b)
        self.assertEqual(trace, t)
        self.assertNotIn("POISON", repr((bundle, trace)))

    def test_paired_requests(self):
        pairs = request_pairs(DATASET / "marketing_requests.csv")
        self.assertEqual(len(pairs), 171)
        self.assertEqual(len({x for pair in pairs for x in pair}), 342)
        for i, j in pairs:
            first, second = self.results[i][0], self.results[j][0]
            self.assertEqual(first.request, replace(second.request, case_id=i))
            self.assertFalse({x.scope_id for x in first.client.scopes} &
                             {x.scope_id for x in second.client.scopes})
            self.assertFalse({x.delivery_id for x in first.client.deliveries} &
                             {x.delivery_id for x in second.client.deliveries})
            self.assertTrue(changed_sources(first, second), (i, j))
            self.assertFalse(changed_sources(first, first))

    def test_future_limit_terms_and_secondary_values_cannot_leak(self):
        seen = Counter()
        get_limits = self.archive.get_ad_limits
        get_secondary = self.archive.get_secondary_reports

        def modified_limits(scope_id):
            for row in get_limits(scope_id):
                if row.reported_on > cutoff or row.effective_on > cutoff:
                    seen["limits"] += 1
                    row = replace(row, reason="POISON", max_spend_usd=Decimal("123456789"))
                yield row

        def modified_secondary(delivery_id):
            for row in get_secondary(delivery_id):
                if row.reported_on > cutoff:
                    seen["secondary"] += 1
                    row = replace(row, numerator=123456789, denominator=123456789)
                yield row

        with patch.object(self.archive, "get_ad_limits",
                          side_effect=lambda key: tuple(modified_limits(key))), \
             patch.object(self.archive, "get_secondary_reports",
                          side_effect=lambda key: tuple(modified_secondary(key))):
            for i, (bundle, trace) in self.results.items():
                if any(r["tool"] in ("get_ad_limits", "get_secondary_reports") for r in trace.excluded):
                    cutoff = bundle.request.as_of
                    self.assertEqual(retrieve_with_trace(self.archive, i), (bundle, trace))
        self.assertEqual(seen, {"limits": 184, "secondary": 71})

    def test_ikea_diagnostic_keeps_competing_measurements(self):
        for case, signed in (("case_164", [23]), ("case_323", [23, 13])):
            b, trace = self.results[case]
            d = next(d for d in b.client.deliveries if d.ad_id == "ad_01"
                     and any(s.scope_id == d.scope_id and s.eligible for s in b.client.scopes))
            rows = [r for r in b.client.outcomes if r.delivery_id == d.delivery_id and r.stage == "outcome"]
            self.assertEqual([r.count for r in rows if r.measurement_definition.startswith("Signed")], signed)
            self.assertEqual([r.count for r in rows if r.measurement_definition.startswith("Operational")], [27])
            self.assertNotIn("outcome-report_1882", json.dumps(b.as_dict(), default=str))
        self.assertIn("outcome-report_1882", {r["source_id"] for r in self.results["case_164"][1].excluded})
