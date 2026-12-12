"""Per-delivery calculations. Never pool deliveries or commit spend here."""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from models import Delivery, EvidenceBundle
from .selection import Selection, choose_limit, choose_outcome, choose_secondary
from .terms import Interpreter, Terms, interpret

Status = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


@dataclass(frozen=True)
class Metric:
    name: str
    value: Fraction | None
    status: Status
    sources: tuple[str, ...]
    inputs: dict
    explanation: str
    rejected: dict[str, str]
    meets_limit: bool | None = None


@dataclass(frozen=True)
class Restrictions:
    ceiling_usd: Decimal | None
    capacity: int | None
    sources: tuple[str, ...]
    inputs: dict
    explanation: str
    rejected: dict[str, str]


@dataclass(frozen=True)
class Measurement:
    delivery_id: str
    scope_id: str
    ad_id: str
    primary: Metric
    secondary: Metric
    restrictions: Restrictions
    terms: Terms
    unresolved: tuple[str, ...]


def restrictions(b, d, selection, terms):
    scope = next(s for s in b.client.scopes if s.scope_id == d.scope_id)
    limit = selection.row
    capacity = limit.remaining_capacity if limit else None
    shared = terms.shared_cap if d.ad_id in terms.shared_ads else None
    amounts = dict(budget=b.request.budget_usd, scope_cap=scope.max_spend_usd,
                   ad_cap=limit.max_spend_usd if limit else None, shared_cap=shared)
    ceiling = min(v for v in amounts.values() if v is not None)
    why = [scope.eligibility_reason, selection.reason]
    if not scope.eligible or capacity == 0 or ceiling == 0:
        ceiling = Decimal(0)
        why.append("No spend room")
    elif selection.unresolved or any("shared cap" in f for f in terms.flags):
        ceiling = None
    elif terms.booking is not None and terms.booking > ceiling:
        ceiling = Decimal(0)
        why.append("Indivisible booking exceeds available ceiling")
    else:
        why.append("Minimum monetary ceiling before any other placements")
    if shared is not None:
        why.append("Shared across " + ", ".join(terms.shared_ads))
    if capacity is not None:
        why.append("Separate fulfillment ceiling in units")
    sources = (b.request.case_id, scope.scope_id) + ((limit.limit_id,) if limit else ())
    if selection.corroborating:
        sources += selection.corroborating
        why.append("Matching sign-off on another variant confirms the placement terms")
    return Restrictions(ceiling, capacity, sources, amounts, ". ".join(why), selection.rejected)


def primary(b: EvidenceBundle, d: Delivery, choice: Selection, limits: Restrictions,
            terms: Terms) -> Metric:
    r, report = b.request, choice.row
    ids = (r.case_id, d.delivery_id)
    why = choice.reason
    data = dict(spend_usd=d.spend_usd, qualifying_outcomes=report.count if report else None)
    status = report.status if report else "unavailable"
    data["count_status"] = report.status if report else "missing"
    value = None
    if report:
        ids += (report.report_id,)
        data["settles_on"] = report.settles_on
    if report and report.count is not None:
        count, spend = report.count, d.spend_usd
        if terms.booking is not None:
            ids += limits.sources[2:]
            if spend <= 0:
                return Metric(r.objective, None, "unavailable", ids, data,
                              why + ". Cannot scale zero historical spend", choice.rejected)
            spend = terms.booking
            count = (Fraction(spend) * count) // Fraction(d.spend_usd)
            data.update(booking_usd=spend, projected_outcomes=count)
            status = "projected"
            why += ". Scale historical yield to the full quoted block and floor once"
        if r.objective == "cost_per_outcome":
            if count:
                value = Fraction(spend) / count
                why += ". Spend divided by qualifying outcomes"
            else:
                why += ". Confirmed zero outcomes, so cost per outcome is undefined"
                status = "unavailable"
        elif r.objective == "max_confirmed_outcomes":
            value = Fraction(count)
            why += ". Qualifying units only"
        elif r.objective == "net_value":
            if terms.unit_value is None:
                status = "unavailable"
                why += ". Missing applicable unit contribution"
            else:
                data.update(unit_value_usd=terms.unit_value, incentive_usd=terms.incentive,
                            total_incentive_usd=count * terms.incentive)
                value = count * (Fraction(terms.unit_value) - Fraction(terms.incentive)) - Fraction(spend)
                why += ". Qualifying units times contribution after incentive, less media once"
        else:
            raise ValueError(f"Unsupported objective {r.objective}")
    if status == "pending":
        why += ". No published count, even if the estimated settlement date has passed"
    if terms.minimum_outcomes is not None:
        data["minimum_if_unproven"] = terms.minimum_outcomes
        data["meets_minimum"] = (report.count >= terms.minimum_outcomes
                                 if report and report.count is not None else None)
    return Metric(r.objective, value, status, ids, data, why, choice.rejected)


def secondary(b: EvidenceBundle, d: Delivery, choice: Selection, terms: Terms) -> Metric:
    r, row = b.request, choice.row
    ids = (r.case_id, d.delivery_id)
    data = dict(operator=r.secondary_operator, limit_pct=r.secondary_limit_pct,
                observation_status=row.status if row else "missing")
    why = choice.reason
    value = passed = None
    status = row.status if row else "unavailable"
    if row:
        ids += (row.report_id,)
        n, total = row.numerator, row.denominator
        data.update(numerator=n, denominator=total, window_days=row.window_days,
                    settles_on=row.settles_on)
        if n is not None and total:
            value = Fraction(n * 100, total)
            elapsed = (row.reported_on - d.delivery_date).days
            if elapsed < row.window_days or row.window_days < (terms.secondary_days or 0):
                status = "partial_window"
                why += ". Incomplete observation window, limit unproven"
            else:
                limit = Fraction(r.secondary_limit_pct)
                passed = value <= limit if r.secondary_operator == "<=" else value >= limit
                why += ". Compare the unrounded percentage with the inclusive limit"
        elif total == 0:
            why += ". A zero denominator cannot establish a rate"
        elif status == "pending":
            why += ". Review pending, no measured rate"
            if terms.audit_counts and total and r.secondary_operator == "<=":
                events, resolved = terms.audit_counts
                if 0 <= events <= resolved <= total:
                    remaining = total - resolved
                    low, high = Fraction(100 * events, total), Fraction(100 * (events + remaining), total)
                    data.update(best_pct=low, worst_pct=high, worst_passes=high <= r.secondary_limit_pct,
                                additional_tolerated=max(0, min(remaining, int(
                                    Fraction(r.secondary_limit_pct) * total / 100) - events)))
                    why += ". Fixed-cohort bounds are separate from the pending point estimate"
    return Metric(r.secondary_metric, value, status, ids, data, why, choice.rejected, passed)


def measure(bundle: EvidenceBundle, interpreter: Interpreter = interpret) -> tuple[Measurement, ...]:
    result = []
    for d in bundle.client.deliveries:
        approval = choose_limit(bundle, d)
        terms = interpreter(bundle, d, approval.row)
        outcome = choose_outcome(bundle, d, terms)
        review = choose_secondary(bundle, d, terms)
        limits = restrictions(bundle, d, approval, terms)
        flags = list(terms.flags)
        flags.extend(s.reason for s in (approval, outcome, review) if s.unresolved)
        result.append(Measurement(d.delivery_id, d.scope_id, d.ad_id,
                                  primary(bundle, d, outcome, limits, terms),
                                  secondary(bundle, d, review, terms), limits, terms, tuple(flags)))
    return tuple(result)
