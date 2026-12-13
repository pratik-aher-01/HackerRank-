"""Small, replaceable interpretation boundary. No archive or reference answer access."""
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable

from business import shared as shared_clause, revoked
from models import AdLimit, Delivery, EvidenceBundle


@dataclass(frozen=True)
class Terms:
    unit_value: Decimal | None
    incentive: Decimal = Decimal(0)
    booking: Decimal | None = None
    shared_cap: Decimal | None = None
    shared_ads: tuple[str, ...] = ()
    minimum_outcomes: int | None = None
    secondary_days: int | None = None
    required_definition: str | None = None
    audit_counts: tuple[int, int] | None = None  # adverse events, resolved cohort
    flags: tuple[str, ...] = ()


Interpreter = Callable[[EvidenceBundle, Delivery, AdLimit | None], Terms]


def interpret(bundle: EvidenceBundle, delivery: Delivery, limit: AdLimit | None, *, semantic=None) -> Terms:
    """Extract only explicit, dated terms. Leave ambiguous economics unpriced."""
    r = bundle.request
    q = r.question.lower()
    flags = []
    unit, fee = r.outcome_value_usd, r.incentive_cost_usd or Decimal(0)
    price = shared = audit = None
    clause, issues = shared_clause(bundle)
    if semantic is not None:
        if semantic.status in ("unresolved", "contradictory"):
            flags.append(f"Resolve {semantic.status} semantic restriction")
        elif semantic.rules.ceiling is not None and (clause is None or semantic.rules.ceiling.amount < clause.amount):
            clause = semantic.rules.ceiling
            issues = ()
    flags.extend(issues)
    members = clause.members if clause else ()
    if clause:
        shared = clause.amount
    if limit and revoked(limit.reason):
        flags.append("Resolve withdrawn authorization with the placement owner")

    minimum = re.search(r"at least (\d+) confirmed outcomes", q)
    if "unproven option" in q and not minimum:
        flags.append("Unresolved evidence minimum")

    reason = limit.reason.lower() if limit else ""
    if "signed contribution terms published and effective" in q:
        signed = re.search(r"published and effective on ([\d-]+) are (.+?)(?:\. |$)", q)
        unit = None
        if signed and date.fromisoformat(signed[1]) <= r.as_of:
            # A second product can omit the repeated unit description.
            offers = re.findall(r"\$(\d+(?:\.\d+)?) (?:per qualifying unit )?for (ad_\d+)", signed[2])
            values = {Decimal(v) for v, ad in offers if ad == delivery.ad_id}
            if len(values) == 1:
                unit = values.pop()
        if "already reflect" in q and "offer credits" in q:
            fee = Decimal(0)

    if "signed indivisible booking" in reason or "signed account finance terms" in reason:
        price = limit.max_spend_usd
        if "signed account finance terms" in reason:
            match = re.search(r"contribution is \$(\d+(?:\.\d+)?) per qualifying", reason)
            unit = Decimal(match[1]) if match else None
            if "before the per-order incentive" in reason:
                if r.incentive_cost_usd is None:
                    unit = None
                    flags.append("Missing per-order incentive")
            elif fee:
                unit = None
                flags.append("Unclear whether contribution includes incentive")
    if ("whole qualifying outcomes" in q or "no partial blocks" in q) and price is None:
        flags.append("No applicable complete booking quote")
    if "fixed booking options" in q:
        flags.append("Separate fixed options and combined rate require plan-level review")
    if r.objective == "net_value" and unit is None:
        flags.append("No unambiguous applicable contribution")
    if "worst-case" in q and "denominator stays" in q:
        match = re.search(r"handoff records (\d+) misroutes among the (\d+) adjudicated", q)
        if match and "at most one misroute" in q:
            audit = (int(match[1]), int(match[2]))
        else:
            flags.append("Unresolved audit bounds")

    return Terms(unit, fee, price, shared, members, int(minimum[1]) if minimum else None,
                 7 if r.secondary_metric.startswith("seven_day_") else None,
                 "signed seven-day reconciliation" if "signed seven-day reconciliation" in q else None,
                 audit, tuple(flags))
