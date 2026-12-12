"""Prospective trials are costed against, never deducted from, rollout balance."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


@dataclass(frozen=True)
class Quote:
    source_id: str
    slot: str
    media_per_arm: Decimal | None = None
    setup: Decimal = Decimal(0)
    total_quote: Decimal | None = None
    minimum_per_arm: int | None = None
    available_per_arm: int | None = None
    daily_per_arm: int | None = None
    start: date | None = None
    reporting_days: int | None = None
    deadline: date | None = None


@dataclass(frozen=True)
class Feasibility:
    quote: Quote
    cost: Decimal | None
    balance: Decimal
    balance_after_estimate: Decimal | None
    fits_budget: bool | None
    fits_inventory: bool | None
    result_date: date | None
    fits_deadline: bool | None
    blockers: tuple[str, ...]


def assess(q: Quote, balance: Decimal, allowance: Decimal) -> Feasibility:
    if q.total_quote is not None and (q.media_per_arm is not None or q.setup):
        raise ValueError("An all-in quote cannot also specify component prices")
    if any(x is not None and x < 0 for x in (q.media_per_arm, q.total_quote, q.setup,
           q.minimum_per_arm, q.available_per_arm, q.daily_per_arm, q.reporting_days)):
        raise ValueError("Negative quote input")
    cost = q.total_quote
    if q.media_per_arm is not None:
        cost = 2 * q.media_per_arm + q.setup
    fits = None if cost is None else cost <= min(balance, allowance)
    inventory = end = timely = None
    reasons = []
    if fits is False:
        reasons.append("Both arms and fees exceed the remaining balance or test allowance")
    if q.minimum_per_arm is not None:
        if q.available_per_arm is not None:
            inventory = q.available_per_arm >= q.minimum_per_arm
        if inventory is not True:
            reasons.append("Insufficient or unconfirmed unique enrollment per arm")
        if q.start and q.daily_per_arm and q.reporting_days is not None:
            days = (q.minimum_per_arm + q.daily_per_arm - 1) // q.daily_per_arm
            end = q.start + timedelta(days=days + q.reporting_days)
        elif q.daily_per_arm == 0:
            reasons.append("No delivery throughput")
    if q.deadline:
        timely = end <= q.deadline if end else None
        if timely is not True:
            reasons.append("Readout late or timing unverified")
    if cost is None:
        reasons.append("Price not established")
    room = balance - cost if cost is not None else None
    return Feasibility(q, cost, balance, room, fits, inventory, end, timely, tuple(reasons))


@dataclass(frozen=True)
class Proposal:
    arms: tuple[str, str]
    varied: str
    held_fixed: tuple[str, ...]
    decision_rule: str
    sources: tuple[str, ...]
    slots: tuple[Feasibility, ...]
    preferred_slot: str | None
    prerequisite: str
    hypothesis: str | None = None
