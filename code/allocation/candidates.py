"""Keep the historical ranking separate from authorization to spend."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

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


def candidates(b: EvidenceBundle, measurements: tuple[Measurement, ...], policy: Contract):
    grouped = defaultdict(list)
    for m in measurements:
        grouped[m.scope_id, m.ad_id].append(m)
    scopes = {s.scope_id: s for s in b.client.scopes}
    for key, rows in grouped.items():
        yield _candidate(b, key, tuple(rows), scopes[key[0]], policy)


def _candidate(b, key, rows, scope, policy):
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
    if policy.review:
        review.append(policy.review)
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
    # Combining split deliveries requires the same placement, arm and verified
    # cohort. An ineligible refill can also invalidate the treatment's roster.
    arms = {(x.comparison_id, x.arm_id) for x in assignments}
    related = [x for x in b.client.comparisons if (x.comparison_id, x.arm_id) in arms]
    if scope.eligible and (len(rows) > 1 or len(related) > 1):
        evidence = " ".join(x.assignment_method.lower() for x in related)
        if (len(arms) != 1 or {x.delivery_id for x in related} != ids or
                not any(t in evidence for t in ("disjoint subjects", "passed deduplication")) or
                len({m.secondary.inputs.get("window_days") for m in rows}) != 1):
            review.append("Verify split-arm eligibility, deduplication and matching windows")
    if review:
        blocked.extend(review)

    spend = sum(Fraction(m.primary.inputs["spend_usd"]) for m in rows)
    count = sum(m.primary.inputs["qualifying_outcomes"] or 0 for m in rows)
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

        if all(m.secondary.status == "confirmed" for m in rows):
            adverse = sum(m.secondary.inputs["numerator"] for m in rows)
            total = sum(m.secondary.inputs["denominator"] for m in rows)
            rate = Fraction(100 * adverse, total)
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
