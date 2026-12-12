"""Evidence checks and count-based analysis, independent of assignment wording."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from measurement.engine import Measurement
from models import EvidenceBundle
from .semantics import Design, Interpreter, interpret


@dataclass(frozen=True)
class Arm:
    arm_id: str
    deliveries: tuple[str, ...]
    sources: tuple[str, ...]
    pooling: str
    reasons: tuple[str, ...]
    spend: Decimal | None
    outcomes: int | None
    primary: Fraction | None
    primary_status: str
    numerator: int | None
    denominator: int | None
    secondary_pct: Fraction | None
    secondary_status: str
    meets_limit: bool | None
    window_days: int | None


@dataclass(frozen=True)
class Finding:
    comparison_id: str
    design: Design
    arms: tuple[Arm, ...]
    varied: tuple[str, ...]
    held_fixed: tuple[str, ...]
    playback_ms: tuple[tuple[str, int, int], ...]
    concerns: tuple[str, ...]
    support: str
    primary_delta: Fraction | None
    secondary_delta_pp: Fraction | None
    leading_arm: str | None
    conclusion: str


def _definitions(b, sources):
    return {x.measurement_definition for x in b.client.outcomes
            if x.report_id in sources and x.measurement_definition}


def _arm(b, assignments, design, metrics, repeated):
    r = b.request
    ids = tuple(x.delivery_id for x in assignments)
    rows = [metrics[i] for i in ids]
    sources = {assignments[0].comparison_id, *ids}
    sources.update(v.segment_report_id for v in b.client.segments if v.delivery_id in ids)
    for m in rows:
        sources.update((m.scope_id, m.ad_id, *m.primary.sources, *m.secondary.sources))
    windows = {m.secondary.inputs.get("window_days") for m in rows}
    window = next(iter(windows)) if len(windows) == 1 else None
    reasons = []
    if repeated.intersection(ids):
        reasons.append("Repeated delivery ID")
    if len(ids) > 1:
        if len({(m.scope_id, m.ad_id) for m in rows}) != 1:
            reasons.append("Different scopes or creatives within arm")
        if not design.unique_units or design.concerns or design.assignment == "conflicting":
            reasons.extend(design.concerns or ("No verified unique units across deliveries",))
        dates = {x.delivery_date for x in b.client.deliveries if x.delivery_id in ids}
        if len(dates) != 1 or window is None:
            reasons.append("Review windows do not match")
        if any(m.primary.status == "pending" for m in rows):
            reasons.append("Qualifying outcomes pending")
        if any(m.primary.inputs["qualifying_outcomes"] is None for m in rows):
            reasons.append("Missing settled count")
        if any(m.secondary.status != "confirmed" for m in rows):
            reasons.append("Incomplete review")
        if len({(m.terms.unit_value, m.terms.incentive) for m in rows}) > 1:
            reasons.append("Different financial definitions")
        if len(_definitions(b, sources)) > 1:
            reasons.append("Conflicting measurement definitions")
    status = "blocked" if reasons else "pooled" if len(ids) > 1 else "single"
    p, s = rows[0].primary, rows[0].secondary
    p_status, s_status = p.status, s.status
    spend = count = primary = num = den = rate = passed = None
    if reasons:
        p_status = "pending" if any(m.primary.status == "pending" for m in rows) else "unavailable"
        s_status = "unavailable"
    else:
        spend = sum(m.primary.inputs["spend_usd"] for m in rows)
        counts = [m.primary.inputs["qualifying_outcomes"] for m in rows]
        count = None if None in counts else sum(counts)
        if count is not None:
            if r.objective == "cost_per_outcome":
                primary = Fraction(spend) / count if count else None
            elif r.objective == "max_confirmed_outcomes":
                primary = Fraction(count)
            elif rows[0].terms.unit_value is not None:
                terms = rows[0].terms
                primary = count * (Fraction(terms.unit_value) - Fraction(terms.incentive)) - Fraction(spend)
            p_status = "confirmed" if primary is not None else "unavailable"
        if s_status == "confirmed":
            num = sum(m.secondary.inputs["numerator"] for m in rows)
            den = sum(m.secondary.inputs["denominator"] for m in rows)
            rate = Fraction(100 * num, den)
            passed = rate <= r.secondary_limit_pct if r.secondary_operator == "<=" else rate >= r.secondary_limit_pct
        else:
            num, den = s.inputs.get("numerator"), s.inputs.get("denominator")
    return Arm(assignments[0].arm_id, ids, tuple(sorted(sources)), status, tuple(reasons),
               spend, count, primary, p_status, num, den, rate, s_status, passed, window)


def _finding(b, rows, metrics, reader):
    design = reader(rows)
    grouped = defaultdict(list)
    for x in rows:
        grouped[x.arm_id].append(x)
    assignments = [x.delivery_id for x in rows]
    ids = set(assignments)
    repeated = {i for i in ids if assignments.count(i) > 1}
    arms = tuple(_arm(b, grouped[k], design, metrics, repeated) for k in sorted(grouped))
    deliveries = [d for d in b.client.deliveries if d.delivery_id in ids]
    scopes = [s for s in b.client.scopes if s.scope_id in {d.scope_id for d in deliveries}]
    ads = {a.ad_id: a for a in b.client.ads}
    varied, fixed, concerns = set(design.changes), set(), set(design.concerns)
    if len(arms) != 2 or len(ids) != len(rows):
        concerns.add("Incomplete or repeated assignments")
    if len(_definitions(b, {s for a in arms for s in a.sources})) > 1:
        concerns.add("Conflicting measurement definitions")
    if design.assignment == "conflicting":
        concerns.add("Assignment descriptions disagree")
    for arm in arms:
        concerns.update(arm.reasons)
    for label, values in (
        ("audience", {(s.audience, s.country, s.region, s.language, s.age_band) for s in scopes}),
        ("placement", {(s.platform, s.channel, s.os, s.device) for s in scopes}),
        ("delivery date", {d.delivery_date for d in deliveries}),
        ("review window", {arm.window_days for arm in arms}),
        ("arm spend", {arm.spend for arm in arms}),
    ):
        if None in values:
            continue
        if len(values) == 1:
            fixed.add(label)
        else:
            concerns.add("Unmatched " + label)
    if not all(s.eligible for s in scopes):
        concerns.add("Includes an ineligible population")
    if design.offer_fixed:
        fixed.add("offer")
    windows = []
    for d in deliveries:
        segments = [v for v in b.client.segments if v.delivery_id == d.delivery_id]
        if segments:
            windows.append((d.delivery_id, min(v.segment_start_ms for v in segments),
                            max(v.segment_end_ms for v in segments)))
    if len(arms) == 2:
        left, right = (ads[metrics[arm.deliveries[0]].ad_id] for arm in arms)
        (fixed if left.cta == right.cta else varied).add("CTA")
        if left.cta != right.cta and design.cta_fixed:
            concerns.add("Recorded CTA differs despite claimed control")
        if left.ad_copy == right.ad_copy:
            fixed.add("copy")
        elif "copy language" not in varied:
            if left.ad_copy and (right.ad_copy or "").endswith(left.ad_copy):
                varied.add("opening line")
                fixed.add("body copy")
            else:
                varied.add("copy")
        if left.media_paths != right.media_paths:
            if "composition" not in varied:
                varied.add("attachment" if not left.media_paths or not right.media_paths else "media")
        elif len({(lo, hi) for _, lo, hi in windows}) > 1:
            varied.add("playback window")
        else:
            fixed.add("media")
    if "copy language" in varied and any(not s.language for s in scopes):
        concerns.add("Unknown audience language")
    if fixed & varied:
        concerns.add("Reported change conflicts with a recorded control")
        fixed.difference_update(varied)
    if design.needs_inspection:
        concerns.add("Served media or destination requires inspection")
    if not varied:
        concerns.add("No verified creative contrast")
    primary_delta = secondary_delta = leader = None
    if (len(arms) == 2 and all(x.pooling != "blocked" for x in arms)
            and "Conflicting measurement definitions" not in concerns):
        a, z = arms
        if None not in (a.primary, z.primary) and a.spend == z.spend:
            primary_delta = z.primary - a.primary
        if None not in (a.secondary_pct, z.secondary_pct, a.window_days) and a.window_days == z.window_days:
            secondary_delta = z.secondary_pct - a.secondary_pct
    if any(x.primary_status == "pending" or x.secondary_status == "pending" for x in arms):
        support = "pending"
        conclusion = "Wait for the outstanding reports. The unfinished arm cannot establish a win."
    elif primary_delta is None or secondary_delta is None or concerns:
        support = "inconclusive"
        conclusion = "Withhold causal credit. Resolve the audit issues or rerun under matched conditions."
    else:
        valid = [x for x in arms if x.meets_limit and x.outcomes and
                 (b.request.objective != "net_value" or x.primary > 0)]
        direction = 1 if b.request.objective == "cost_per_outcome" else -1
        if valid and (len(valid) == 1 or primary_delta):
            leader = min(valid, key=lambda x: direction * x.primary).arm_id
        isolated = (design.assignment == "randomized" and len(varied) == 1 and design.offer_fixed)
        support = ("element" if isolated else "whole_ad" if design.assignment == "randomized"
                   else "observational")
        conclusion = (f"{leader} leads among limit-compliant arms, subject to rollout approval. " if leader else
                      "No unique eligible leader. ")
        if isolated:
            conclusion += "The design isolates " + next(iter(varied)) + " in this cohort."
        elif support == "whole_ad":
            conclusion += "Compare the full ads only. Isolate one change in a randomized follow-up."
        else:
            conclusion += "Use the observed performance only. Random assignment was not established."
        best_primary = min(arms, key=lambda x: direction * x.primary)
        if primary_delta and leader and leader != best_primary.arm_id:
            conclusion += " The better primary result fails the secondary or positive-return requirement."
    return Finding(rows[0].comparison_id, design, arms, tuple(sorted(varied)), tuple(sorted(fixed)),
                   tuple(windows), tuple(sorted(concerns)), support, primary_delta, secondary_delta,
                   leader, conclusion)


def analyze(bundle: EvidenceBundle, measurements: tuple[Measurement, ...],
            reader: Interpreter = interpret) -> tuple[Finding, ...]:
    grouped = defaultdict(list)
    for row in bundle.client.comparisons:
        grouped[row.comparison_id].append(row)
    metrics = {m.delivery_id: m for m in measurements}
    return tuple(_finding(bundle, tuple(rows), metrics, reader) for rows in grouped.values())


def pooling_issue(findings, ids):
    """Require a complete, verified arm for any grouped placement."""
    arms = [arm for f in findings for arm in f.arms if ids.intersection(arm.deliveries)]
    if len(ids) == 1 and all(a.pooling == "single" for a in arms):
        return None
    if len(arms) != 1 or set(arms[0].deliveries) != ids or arms[0].pooling != "pooled":
        why = sorted({reason for arm in arms for reason in arm.reasons})
        return ", ".join(why) or "No verified assignment for all deliveries"
    return None
