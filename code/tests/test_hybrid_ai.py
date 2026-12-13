"""Hybrid AI semantic interpretation, production multimodal path, and pre-serialization audit tests."""
from dataclasses import replace
from decimal import Decimal
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from allocation import allocate
from evaluation.scored import audit
from presentation import render
from retrieval import Archive, build_evidence_bundle
from semantic import interpret_business
from solution import CampaignAgent
from vision.eligibility import Evidence, inspect
from vision.inspection import Fact, Reading
from vision.planning import Task
from vision.providers import Provider, Usage
from vision.review import assess


def ask(b, q):
    return replace(b, request=replace(b.request, question=q))


def _mock_provider(payload, status=200):
    body = json.dumps({
        "candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps(payload)}]},
        }],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45, "totalTokenCount": 165},
    }).encode()
    return Provider("gemini", limit=2, transport=lambda name, req, timeout: (status, body))


class HybridAITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Archive()
        cls.addClassCleanup(cls.db.__exit__)

    def test_selective_ai_skips_straightforward_case(self):
        b = build_evidence_bundle(self.db, "case_36")
        provider = _mock_provider({})
        res = interpret_business(b, provider=provider)
        self.assertFalse(res.ai_used)
        self.assertEqual(provider.remaining, 2)

    def test_ai_extracts_unfamiliar_ceiling_and_validates_excerpt(self):
        b = build_evidence_bundle(self.db, "case_82")
        excerpt = "Spend for ad_135 and ad_136 cannot go past $95 starting 2026-10-05."
        unfamiliar = ask(b, "Evaluate delivery. " + excerpt)
        payload = {
            "restriction_status": "confirmed",
            "shared_ceiling": {
                "members": ["ad_135", "ad_136"],
                "amount_usd": "95",
                "effective_on": "2026-10-05",
                "excerpt": excerpt,
            },
            "creative_requirements": [],
            "experiment_target": None,
            "exceptions_or_negations": [],
        }
        provider = _mock_provider(payload)
        res = interpret_business(unfamiliar, provider=provider, force_ai=True)
        self.assertTrue(res.ai_used)
        self.assertTrue(res.ai_validated)
        self.assertEqual(res.status, "confirmed")
        self.assertIsNotNone(res.rules.ceiling)
        self.assertEqual(res.rules.ceiling.amount, Decimal("95"))

    def test_ai_cannot_invent_ungrounded_ceiling_or_override_confirmed(self):
        b = build_evidence_bundle(self.db, "case_82")
        # Attempt to relax $110 cap to $999 with ungrounded excerpt
        payload = {
            "restriction_status": "absent",
            "shared_ceiling": {
                "members": ["ad_135", "ad_136"],
                "amount_usd": "999",
                "effective_on": "2026-10-05",
                "excerpt": "Invented relaxation to $999 on 2026-10-05.",
            },
            "creative_requirements": [],
            "experiment_target": None,
            "exceptions_or_negations": [],
        }
        res = interpret_business(b, provider=_mock_provider(payload), force_ai=True)
        self.assertEqual(res.status, "unresolved")
        self.assertEqual(res.rules.ceiling.amount, Decimal("110"))

    def test_unresolved_mandatory_restriction_on_provider_failure(self):
        b = build_evidence_bundle(self.db, "case_82")
        broken = ask(b, b.request.question.replace("is $110", "is $110 or $200"))
        failing_provider = Provider("gemini", limit=1, transport=lambda n, r, t: (429, b"{}"))
        res = interpret_business(broken, provider=failing_provider)
        self.assertTrue(res.ai_used)
        self.assertFalse(res.ai_validated)
        self.assertEqual(res.status, "unresolved")

    def test_evidence_provenance_distinguishes_sources(self):
        self.assertEqual(Evidence(0, "a.jpg", "h", None, None, "t", "d", None, None).provenance, "manual_review")
        self.assertEqual(Evidence(0, "a.jpg", "h", None, None, "t", "d", None, "call_1").provenance, "historical_model_observation")
        self.assertEqual(Evidence(0, "a.jpg", "h", None, None, "t", "d", None, "fresh:call_2").provenance, "fresh_inference")

    def test_production_agent_triggers_multimodal_on_uncached_input(self):
        agent = CampaignAgent(self.db, sessions=(object(),))
        with patch("vision.eligibility.OBSERVATIONS", {}), patch("vision.eligibility.investigate") as inv:
            row = agent.answer("case_78")
            self.assertTrue(inv.called)
            # Without verified clearance, spend must remain withheld
            self.assertEqual(json.loads(row["allocations_json"]), [])

    def test_pre_serialization_fabrication_caught_independently(self):
        b = build_evidence_bundle(self.db, "case_78")
        g = inspect(self.db.root, b)
        p = allocate(b, clearances=g)
        # Inject fabrication BEFORE render() so row == expected
        tampered_proposal = replace(p.proposal, varied="Launch a 90% discount tomorrow, client approved")
        tampered_plan = replace(p, proposal=tampered_proposal)
        row, _ = render(b, tampered_plan, g)
        errors = audit(self.db.root, b, tampered_plan, g, row)
        self.assertIn("unsupported approval or guarantee", errors)
        self.assertIn("unsubstantiated offer", errors)

    def test_causal_campaign_agent_changes_allocation_with_validated_ai(self):
        b = build_evidence_bundle(self.db, "case_82")
        excerpt = "Spend for ad_135 and ad_136 cannot go past $95 starting 2026-10-05."
        unfamiliar = ask(b, "Evaluate delivery. " + excerpt)
        payload = {
            "restriction_status": "confirmed",
            "shared_ceiling": {
                "members": ["ad_135", "ad_136"],
                "amount_usd": "95",
                "effective_on": "2026-10-05",
                "excerpt": excerpt,
            },
            "creative_requirements": [],
            "experiment_target": None,
            "exceptions_or_negations": [],
        }
        with patch("solution.retrieve_with_trace", return_value=(unfamiliar, type("T", (), {"log": lambda *a: None})())):
            row_off = CampaignAgent(self.db, semantic_provider=None).answer("case_82")
            row_on = CampaignAgent(self.db, semantic_provider=_mock_provider(payload)).answer("case_82")
        self.assertEqual(sum(x["allocation_usd"] for x in json.loads(row_off["allocations_json"])), 125)
        self.assertEqual(sum(x["allocation_usd"] for x in json.loads(row_on["allocations_json"])), 95)

    def test_accepts_mandatory_prohibitions_and_rejects_negated_or_misleading_excerpts(self):
        b = build_evidence_bundle(self.db, "case_82")
        for mandatory in (
            "Combined spend for ad_135 and ad_136 must not exceed $95 starting 2026-10-05.",
            "Never spend more than $95 across ad_135 and ad_136 starting 2026-10-05.",
        ):
            unfamiliar = ask(b, "Evaluate delivery. " + mandatory)
            payload = {
                "restriction_status": "confirmed",
                "shared_ceiling": {
                    "members": ["ad_135", "ad_136"],
                    "amount_usd": "95",
                    "effective_on": "2026-10-05",
                    "excerpt": mandatory,
                },
                "creative_requirements": [],
                "experiment_target": None,
                "exceptions_or_negations": [],
            }
            res = interpret_business(unfamiliar, provider=_mock_provider(payload), force_ai=True)
            self.assertEqual(res.status, "confirmed", mandatory)
            self.assertIsNotNone(res.rules.ceiling, mandatory)
            self.assertEqual(res.rules.ceiling.amount, Decimal("95"), mandatory)

        cases = [
            ("Historical revenue for ad_135 and ad_136 reached $95 on 2026-10-05.", ["ad_135", "ad_136"]),
            ("Spend for ad_135 and ad_136 is $95 per order starting 2026-10-05.", ["ad_135", "ad_136"]),
            ("The cap for ad_135 and ad_136 is not $95 starting 2026-10-05.", ["ad_135", "ad_136"]),
            ("Spend for ad_135 cannot go past $95 starting 2026-10-05.", ["ad_135", "ad_136"]),
        ]
        for excerpt, members in cases:
            unfamiliar = ask(b, "Evaluate delivery. " + excerpt)
            payload = {
                "restriction_status": "confirmed",
                "shared_ceiling": {
                    "members": members,
                    "amount_usd": "95",
                    "effective_on": "2026-10-05",
                    "excerpt": excerpt,
                },
                "creative_requirements": [],
                "experiment_target": None,
                "exceptions_or_negations": [],
            }
            res = interpret_business(unfamiliar, provider=_mock_provider(payload), force_ai=True)
            self.assertEqual(res.status, "unresolved", excerpt)
            self.assertIsNone(res.rules.ceiling, excerpt)

    def test_unrelated_asset_or_playback_window_cannot_authorize(self):
        b = build_evidence_bundle(self.db, "case_86")
        from vision.planning import plan
        p = plan(self.db.root, b)
        video_task = next(t for t in p.tasks if t.interval is not None)
        wrong_hash_fact = Fact("rider", "person", "observed", "wrong_hash", "px", (0, 0, 10, 10),
                               video_task.interval[0] * 1000, 0, "1/1000", "frame", "m", "k")
        with self.assertRaises(ValueError):
            assess(video_task, [Reading(video_task, (wrong_hash_fact,), False, Usage(1, 10))])
        outside_pts_fact = Fact("rider", "person", "observed", video_task.source.sha256, "px", (0, 0, 10, 10),
                                (video_task.interval[1] + 500) * 1000, 0, "1/1000", "frame", "m", "k")
        with self.assertRaises(ValueError):
            assess(video_task, [Reading(video_task, (outside_pts_fact,), False, Usage(1, 10))])


if __name__ == "__main__":
    unittest.main()

