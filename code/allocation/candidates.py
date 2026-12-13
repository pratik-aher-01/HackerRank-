"""Keep the historical ranking separate from authorization to spend."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from experiments.comparison import pooling_issue
from measurement.engine import Measurement
from models import EvidenceBundle
from .contracts import Contract, Key, passes


@dataclass(frozen=True)
class Candidate:
    key: Key
    evidence: tuple[Measurement, ...]
    sources: tuple[str, ...]
    merit: Fraction | None
    ceiling: Decimal
    blockers: tuple[str, ...]
    review: tuple[str, ...]
    secondary_pct: Fraction | None
    shared_ads: tuple[str, ...]
    shared_cap: Decimal | None


def capacity_ceiling(units: int, count: int, spend: Fraction) -> Decimal:
    """Largest whole-cent buy within the unit capacity at the observed yield."""
    return Decimal((100 * units * spend) // count) / 100


def candidates(b: EvidenceBundle, measurements: tuple[Measurement, ...], policy: Contract, findings,
               clearances=None):
    grouped = defaultdict(list)
    for m in measurements:
        grouped[m.scope_id, m.ad_id].append(m)
    scopes = {s.scope_id: s for s in b.client.scopes}
    for key, rows in grouped.items():
        yield _candidate(b, key, tuple(rows), scopes[key[0]], policy, findings, clearances)


def _candidate(b, key, rows, scope, policy, findings, clearances):
    r = b.request
    first = rows[0]
    terms = first.terms
    blocked, review = [], []
    combined = policy.kind == "combined"
    ceiling = first.restrictions.ceiling_usd
    if not scope.eligible:
        blocked.append("Ineligible scope. A new approval would be needed")
    if ceiling == 0:
        blocked.append("No available spend or fulfillment room. Reopen the binding limit")
    if ceiling is None:
        review.append("Reconcile the conflicting spending limits")
    creative_review = policy.review.startswith("Verify the served creative")
    if clearances is None or (policy.review and not creative_review):
        if policy.review:
            review.append(policy.review)
    elif scope.eligible:
        for row in rows:
            approval = clearances.get(row.delivery_id)
            if not approval or approval.state == "not-required" and policy.review:
                review.append(policy.review or "Missing clearance")
            elif approval.state == "rejected":
                blocked.append(approval.reason)
            elif approval.state not in ("approved", "not-required"):
                review.append(approval.reason)
    if not combined and scope.eligible:
        review.extend(first.unresolved)
    sources = {src for m in rows for part in (m.primary, m.secondary, m.restrictions)
               for src in part.sources}
    sources.add(key[1])
    ids = {m.delivery_id for m in rows}
    if "require zero live-mode misroutes" in r.question.lower():
        for did in ids:
            audit = max((x for x in b.client.secondary if x.delivery_id == did
                         and x.metric == "live_mode_misrouting_rate"),
                        key=lambda x: x.reported_on, default=None)
            if audit:
                sources.add(audit.report_id)
            if not audit or not audit.denominator or audit.numerator != 0:
                blocked.append("Require a separate live-mode audit proving zero misroutes")
    assignments = [x for x in b.client.comparisons if x.delivery_id in ids]
    sources.update(x.comparison_id for x in assignments)
    issue = pooling_issue(findings, ids)
    if issue:
        if scope.eligible:
            review.append("Verify split-arm evidence. " + issue)
        # Never construct even a provisional combined yield from overlapping rows.
        return Candidate(key, rows, tuple(sorted(sources)), None, ceiling or Decimal(0),
                         tuple(blocked + review + [issue]), tuple(review), None,
                         terms.shared_ads, terms.shared_cap)
    if review:
        blocked.extend(review)

    pooled = next((arm for f in findings for arm in f.arms
                   if arm.pooling == "pooled" and set(arm.deliveries) == ids), None)
    spend = Fraction(pooled.spend if pooled else first.primary.inputs["spend_usd"])
    count = pooled.outcomes if pooled else first.primary.inputs["qualifying_outcomes"] or 0
    merit = rate = None
    if combined:
        if terms.booking is not None or any(flag for flag in first.unresolved
                                            if not flag.startswith("Separate fixed options")):
            blocked.append("Confirm compatible package terms")
        if not any(line.key == key for option in policy.options for line in option.lines):
            blocked.append("No signed forecast option covers this placement")
    else:
        if any(m.primary.status not in ("confirmed", "projected") or m.primary.value is None
               for m in rows) or not count or not spend:
            blocked.append("Need settled positive qualifying outcomes and usable spend")
        elif policy.kind == "exclusive":
            if terms.booking is None or len(rows) != 1 or first.primary.status != "projected":
                blocked.append("Need a signed indivisible quote and its projection")
            else:
                merit = first.primary.value
        elif r.objective == "net_value":
            merit = sum(m.primary.value for m in rows) / spend
        else:
            # Minimizing cost per outcome and ranking divisible volume by
            # outcomes per dollar give the same order at a fixed budget.
            merit = count / spend
        if merit is not None and merit <= 0:
            blocked.append("No positive return. Revisit after an improved contribution or price")
        if terms.minimum_outcomes is not None and count < terms.minimum_outcomes:
            blocked.append(f"Need at least {terms.minimum_outcomes} confirmed outcomes")

        if pooled:
            rate = pooled.secondary_pct
        elif first.secondary.status == "confirmed":
            rate = first.secondary.value
        elif len(rows) == 1 and "worst_pct" in first.secondary.inputs:
            rate = first.secondary.inputs["worst_pct"]
        if rate is None:
            blocked.append("Need a settled secondary review or an authorized worst-case bound")
        elif not passes(rate, r.secondary_operator, r.secondary_limit_pct):
            blocked.append(f"Secondary rate must be {r.secondary_operator} {r.secondary_limit_pct}%")

        capacity = first.restrictions.capacity
        if capacity is not None and count and ceiling is not None:
            if terms.booking is not None:
                if first.primary.inputs.get("projected_outcomes", 0) > capacity:
                    blocked.append("Block exceeds remaining fulfillment capacity")
            else:
                ceiling = min(ceiling, capacity_ceiling(capacity, count, spend))
                if not ceiling:
                    blocked.append("No room within remaining fulfillment capacity")
        if policy.kind == "full_budget" and (ceiling is None or ceiling < r.budget_usd):
            blocked.append("Cannot buy the full budget block")

    return Candidate(key, rows, tuple(sorted(sources)), merit, ceiling or Decimal(0),
                     tuple(blocked), tuple(review), rate, terms.shared_ads, terms.shared_cap)
