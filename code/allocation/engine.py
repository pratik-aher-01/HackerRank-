"""Small deterministic allocation solver for a single remaining budget."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import combinations, permutations

from experiments.comparison import Finding, analyze
from experiments.proposals import propose
from experiments.semantics import Interpreter, interpret
from experiments.trials import Proposal
from measurement import measure
from measurement.terms import interpret as interpret_terms
from models import EvidenceBundle
from .candidates import Candidate, candidates
from .contracts import Contract, Key, Option, contract, passes


@dataclass(frozen=True)
class ScaleCheck:
    observed_spend: Decimal
    additional_exposure: Decimal
    confirmed_outcomes: int
    minimum: int | None
    alternative: Key | None
    break_even_yield_ratio: Fraction | None


@dataclass(frozen=True)
class Decision:
    candidate: Candidate
    amount: Decimal
    reasons: tuple[str, ...]
    extrapolation: bool = False
    scale_check: ScaleCheck | None = None


@dataclass(frozen=True)
class OptionCheck:
    options: tuple[str, ...]
    outcomes: int
    adverse: int
    reviewed: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    case_id: str
    method: str
    decisions: tuple[Decision, ...]
    unallocated: Decimal
    explanation: str
    review: tuple[str, ...]
    selected: tuple[str, ...] = ()
    alternatives: tuple[OptionCheck, ...] = ()
    options: tuple[Option, ...] = ()
    comparisons: tuple[Finding, ...] = ()
    proposal: Proposal | None = None

    @property
    def amounts(self) -> dict[Key, Decimal]:
        return {d.candidate.key: d.amount for d in self.decisions if d.amount}


def monetary_room(b, c, funded, scope_caps):
    used = sum(funded.values())
    scope_used = sum(v for (s, _), v in funded.items() if s == c.key[0])
    room = min(c.ceiling, b.request.budget_usd - used, scope_caps[c.key[0]] - scope_used)
    if c.shared_cap is not None and c.key[1] in c.shared_ads:
        shared = sum(v for (_, a), v in funded.items() if a in c.shared_ads)
        room = min(room, c.shared_cap - shared)
    return max(Decimal(0), room)


def _flexible(b, eligible, caps):
    ranked = sorted(eligible, key=lambda c: (-c.merit, c.key))
    # With nested caps the highest return per dollar can consume all its room.
    # A shared group crossing a scope can instead make a lower-ranked buy better.
    groups = [{x.key for x in ranked if x.key[1] in c.shared_ads}
              for c in ranked if c.shared_cap is not None]
    scopes = [{x.key for x in ranked if x.key[0] == s} for s in caps]
    crossing = any(g & s and g - s and s - g for g in groups for s in scopes)
    orders = permutations(ranked) if crossing else (ranked,)
    best, best_value = {}, Fraction(-1)
    for order in orders:
        funded, score = {}, Fraction(0)
        for c in order:
            amount = monetary_room(b, c, funded, caps)
            if amount:
                funded[c.key] = amount
                score += Fraction(amount) * c.merit
        if score > best_value:
            best, best_value = funded, score
    return best, "crossing caps enumeration" if crossing else "divisible ranking"


def _balance_note(b, rows, funded, caps):
    notes = []
    for c in rows:
        if c.blockers:
            if c.review or not c.ceiling:
                continue
            notes.extend(c.blockers)
            continue
        scope_id = c.key[0]
        if sum(v for (s, _), v in funded.items() if s == scope_id) >= caps[scope_id]:
            notes.append(f"Reopen scope capacity at {scope_id}")
        elif c.shared_cap is not None and sum(
                v for (_, ad), v in funded.items() if ad in c.shared_ads) >= c.shared_cap:
            notes.append("Raise the shared approval for " + ", ".join(c.shared_ads))
        elif funded.get(c.key, 0) >= c.ceiling:
            notes.append(f"Raise the spend or fulfillment ceiling on {c.key[1]} in {scope_id}")
    return ". ".join(dict.fromkeys(notes)) or "Reopen an eligible placement with capacity"


def _packages(b, policy, eligible, caps):
    candidates_by_key = {c.key: c for c in eligible}
    checks = []
    best, chosen, best_score = {}, (), (0, 0)
    for size in range(1, len(policy.options) + 1):
        for options in combinations(policy.options, size):
            names = tuple(o.name for o in options)
            lines = [line for o in options for line in o.lines]
            funded, reasons = {}, []
            markets = defaultdict(list)
            for line in lines:
                if line.key in funded:
                    reasons.append("Overlapping booking rights")
                    continue
                c = candidates_by_key.get(line.key)
                if not c or line.amount > monetary_room(b, c, funded, caps):
                    reasons.append("Ineligible or exceeds available spend")
                elif c.evidence[0].restrictions.capacity is not None and (
                        line.outcomes > c.evidence[0].restrictions.capacity):
                    reasons.append("Projected volume exceeds capacity")
                funded[line.key] = line.amount
                markets[line.key[0]].append(line)
            adverse = sum(x.adverse for x in lines)
            total = sum(x.reviewed for x in lines)
            outcomes = sum(x.outcomes for x in lines)
            if not passes(Fraction(100 * adverse, total), b.request.secondary_operator,
                          b.request.secondary_limit_pct):
                reasons.append("Combined projected rate exceeds the account limit")
            if policy.market_limit is not None:
                for scope, part in markets.items():
                    if 100 * sum(x.adverse for x in part) > policy.market_limit * sum(x.reviewed for x in part):
                        reasons.append(f"{scope} exceeds its market rate limit")
            checks.append(OptionCheck(names, outcomes, adverse, total, tuple(reasons)))
            score = outcomes, -sum(funded.values())
            if not reasons and score > best_score:
                best, chosen, best_score = funded, names, score
    return best, chosen, tuple(checks)


def allocate(b: EvidenceBundle, reader: Interpreter = interpret, *, clearances=None, semantic=None) -> Plan:
    policy = contract(b, semantic=semantic)
    metrics = measure(b, (lambda b_, d_, l_: interpret_terms(b_, d_, l_, semantic=semantic)) if semantic is not None else interpret_terms)
    findings = analyze(b, metrics, reader)
    rows = tuple(candidates(b, metrics, policy, findings, clearances))
    eligible = [c for c in rows if not c.blockers]
    budget = b.request.budget_usd
    caps = {s.scope_id: s.max_spend_usd if s.max_spend_usd is not None else budget
            for s in b.client.scopes}
    selected = checks = ()
    if policy.kind == "combined":
        funded, selected, checks = _packages(b, policy, eligible, caps)
        method = "package enumeration"
    elif policy.kind in ("exclusive", "full_budget"):
        method = "exclusive block enumeration"
        funded = {}
        choices = [(c, c.evidence[0].terms.booking if policy.kind == "exclusive" else budget)
                   for c in eligible]
        choices = [(c, price) for c, price in choices if price and price <= c.ceiling]
        if choices:
            winner, price = min(choices, key=lambda pair: (-pair[0].merit, pair[1], pair[0].key))
            funded[winner.key] = price
    else:
        funded, method = _flexible(b, eligible, caps)

    decisions = []
    for c in rows:
        amount = funded.get(c.key, Decimal(0))
        if c.blockers:
            reasons = c.blockers
        elif policy.kind == "combined":
            reasons = ("Part of the best feasible signed package" if amount else
                       "Not in the highest-volume feasible package. See option checks",)
        elif policy.kind != "divisible":
            reasons = ("Best feasible whole block" if amount else
                       "Another mutually exclusive block yields more or costs less at equal return",)
        elif amount:
            reasons = ("Funded by historical return per dollar within remaining limits",)
        else:
            reasons = ("Budget or shared room used by a higher or equally ranked placement",)
        inputs = c.evidence[0].restrictions.inputs
        beyond_history = (policy.kind == "divisible" and inputs["scope_cap"] is None
                          and inputs["ad_cap"] is None and c.shared_cap is None
                          and amount > sum(m.primary.inputs["spend_usd"] for m in c.evidence))
        scale = None
        if beyond_history:
            observed = sum(m.primary.inputs["spend_usd"] for m in c.evidence)
            backup = max((x for x in eligible if x.key != c.key and x.ceiling > funded.get(x.key, 0)),
                         key=lambda x: x.merit, default=None)
            scale = ScaleCheck(observed, amount - observed,
                               sum(m.primary.inputs["qualifying_outcomes"] for m in c.evidence),
                               c.evidence[0].terms.minimum_outcomes, backup.key if backup else None,
                               backup.merit / c.merit if backup else None)
            reasons += ("Spend exceeds the observed cohort. Recheck marginal yield before scaling further.",)
        decisions.append(Decision(c, amount, reasons, beyond_history, scale))
    balance = budget - sum(funded.values())
    review = tuple(sorted({flag for c in rows for flag in c.review}))
    if not budget:
        explanation = "No budget remains for rollout."
    elif not balance:
        explanation = "The feasible placements use the available budget."
    elif review:
        explanation = "Hold the remaining budget pending review. " + ". ".join(review)
    elif policy.kind == "combined":
        explanation = ("The signed options cannot be split or combined with overlapping rights. "
                       "A smaller compatible quote or a revised rate forecast could release the balance.")
    elif policy.kind != "divisible":
        explanation = ("No additional positive, compatible whole booking fits. "
                       "Reconsider if prices, terms or qualifying results change.")
    else:
        explanation = "No further supported spend. " + _balance_note(b, rows, funded, caps)
    return Plan(b.request.case_id, method, tuple(decisions), balance, explanation,
                review, selected, checks, policy.options, findings,
                propose(b, decisions, balance, findings, gates=clearances, semantic=semantic))
