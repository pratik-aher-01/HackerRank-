"""Check constraints against filtered evidence without re-running the allocator."""
from collections import Counter, defaultdict
from decimal import Decimal

from allocation import Plan, allocate
from allocation.contracts import contract
from evaluation.experiments import diagnostics, verify_experiments
from experiments.semantics import Interpreter, interpret
from measurement import measure
from models import EvidenceBundle


def _package_violations(rules, request, plan, funded, groups):
    errors = []
    options = {o.name: o for o in rules.options}
    if len(set(plan.selected)) != len(plan.selected) or not set(plan.selected) <= options.keys():
        return ["duplicate or unknown option"]
    lines = [line for name in plan.selected for line in options[name].lines]
    exact = {line.key: line.amount for line in lines}
    if len(lines) != len(exact) or funded != exact:
        errors.append("overlapping, partial or omitted booking lines")
    if sum(x.adverse for x in lines) * 100 > request.secondary_limit_pct * sum(x.reviewed for x in lines):
        errors.append("combined secondary limit")
    by_scope = defaultdict(list)
    for line in lines:
        by_scope[line.key[0]].append(line)
        if line.key not in groups:
            errors.append("missing option placement")
            continue
        cap = groups[line.key][0].restrictions.capacity
        if cap is not None and line.outcomes > cap:
            errors.append("package capacity")
    if rules.market_limit is not None:
        for rows in by_scope.values():
            if sum(x.adverse for x in rows) * 100 > rules.market_limit * sum(x.reviewed for x in rows):
                errors.append("market secondary limit")
    return errors


def verify_plan(b: EvidenceBundle, plan: Plan, reader: Interpreter = interpret, *, clearances=None) -> list[str]:
    """Use fresh measurements, never trust the candidate's merit or eligibility bit."""
    r = b.request
    rules = contract(b)
    groups = defaultdict(list)
    metrics = measure(b)
    for row in metrics:
        groups[row.scope_id, row.ad_id].append(row)
    scopes = {s.scope_id: s for s in b.client.scopes}
    errors = []
    if r.case_id != plan.case_id:
        errors.append("case mismatch")
    keys = [x.candidate.key for x in plan.decisions]
    if len(set(keys)) != len(keys) or set(keys) != set(groups):
        errors.append("duplicate, missing or foreign placement")
    if any(not x.amount.is_finite() or x.amount < 0 or x.amount * 100 != int(x.amount * 100)
           for x in plan.decisions) or not plan.unallocated.is_finite():
        return errors + ["invalid monetary amount"]
    if plan.unallocated < 0 or sum(x.amount for x in plan.decisions) + plan.unallocated != r.budget_usd:
        errors.append("budget conservation")
    errors.extend(verify_experiments(b, plan, metrics, reader))
    funded = plan.amounts
    if funded and rules.review and (clearances is None or not rules.review.startswith("Verify the served creative")):
        errors.append("unresolved approval")
    if rules.kind == "combined":
        errors.extend(_package_violations(rules, r, plan, funded, groups))
    elif plan.selected:
        errors.append("unexpected package")
    if rules.kind in ("exclusive", "full_budget") and len(funded) > 1:
        errors.append("mutually exclusive alternatives")
    totals = defaultdict(Decimal)
    for decision in plan.decisions:
        c, amount = decision.candidate, decision.amount
        if not amount or c.key not in groups:
            continue
        sid, ad = c.key
        totals[sid] += amount
        items = groups[c.key]
        if clearances is not None:
            for row in items:
                gate = clearances.get(row.delivery_id)
                if (not gate or gate.state not in ("approved", "not-required")
                        or rules.review and gate.state != "approved"
                        or not {ad, row.delivery_id} <= set(gate.sources)):
                    errors.append("missing creative authorization")
        m = items[0]
        required = {s for x in items for field in (x.primary, x.secondary, x.restrictions)
                    for s in field.sources}
        if tuple(items) != c.evidence or not required <= set(c.sources) or not set(c.sources) <= b.source_ids():
            errors.append("unsupported evidence")
        if not scopes[sid].eligible or not any(a.ad_source == "campaign" and a.ad_id == ad
                                           for a in b.client.ads):
            errors.append("ineligible scope or ad")
        if m.restrictions.ceiling_usd is None or amount > m.restrictions.ceiling_usd:
            errors.append("individual ceiling")
        if m.terms.shared_cap is not None and ad in m.terms.shared_ads:
            used = sum(v for (_, a), v in funded.items() if a in m.terms.shared_ads)
            if used > m.terms.shared_cap:
                errors.append("shared ad cap")
        if rules.kind == "combined":
            continue
        if m.unresolved:
            errors.append("unresolved financial terms")
        if rules.kind == "exclusive" and (amount != m.terms.booking or m.primary.status != "projected"):
            errors.append("indivisible quote")
        if rules.kind == "full_budget" and amount != r.budget_usd:
            errors.append("incomplete budget block")
        ids = {x.delivery_id for x in items}
        if any(x.primary.value is None or x.primary.status not in ("projected", "confirmed") for x in items):
            errors.append("unconfirmed primary")
        if r.objective == "net_value" and sum(x.primary.value or 0 for x in items) <= 0:
            errors.append("nonpositive contribution")
        n = sum(x.primary.inputs["qualifying_outcomes"] or 0 for x in items)
        spend = sum(x.primary.inputs["spend_usd"] for x in items)
        if not n or spend <= 0 or n < (m.terms.minimum_outcomes or 0):
            errors.append("insufficient evidence")
        capacity = m.restrictions.capacity
        if capacity is not None:
            if m.terms.booking is None:
                over = amount * n > capacity * spend
            else:
                over = m.primary.inputs.get("projected_outcomes", 0) > capacity
            if over:
                errors.append("fulfillment capacity")
        if "require zero live-mode misroutes" in r.question.lower():
            for did in ids:
                checks = sorted((x for x in b.client.secondary if x.delivery_id == did and
                                 x.metric == "live_mode_misrouting_rate"), key=lambda x: x.reported_on)
                if (not checks or checks[-1].numerator != 0 or not checks[-1].denominator
                        or checks[-1].report_id not in c.sources):
                    errors.append("separate routing requirement")
        if len(items) == 1 and m.terms.audit_counts and m.secondary.status == "pending":
            events, resolved = m.terms.audit_counts
            den = m.secondary.inputs.get("denominator") or 0
            num = events + den - resolved
            if not 0 <= events <= resolved <= den or r.secondary_operator != "<=":
                errors.append("unsupported uncertainty bound")
        elif all(x.secondary.status == "confirmed" for x in items):
            num = sum(x.secondary.inputs["numerator"] for x in items)
            den = sum(x.secondary.inputs["denominator"] for x in items)
        else:
            errors.append("unsettled secondary")
            continue
        margin = 100 * num - den * r.secondary_limit_pct
        if not den or (margin > 0 if r.secondary_operator == "<=" else margin < 0):
            errors.append("secondary limit")
    for sid, amount in totals.items():
        limit = scopes[sid].max_spend_usd
        if limit is not None and amount > limit:
            errors.append("scope cap")
    return errors


def benchmark_allocations(bundles, references):
    plans = {i: allocate(b) for i, b in bundles.items()}
    errors = {i: issues for i, b in bundles.items() if (issues := verify_plan(b, plans[i]))}
    matches, mismatches = Counter(), {}
    for i, reference in references.items():
        p = plans[i]
        keys = p.amounts.keys() | reference.allocations.keys()
        matches["placement_sets"] += p.amounts.keys() == reference.allocations.keys()
        matches["matching_amounts"] += sum(p.amounts.get(k) == reference.allocations.get(k) for k in keys)
        matches["amounts_checked"] += len(keys)
        matches["exact_allocations"] += p.amounts == reference.allocations
        matches["unallocated"] += p.unallocated == reference.unallocated
        if p.amounts != reference.allocations or p.unallocated != reference.unallocated:
            mismatches[i] = dict(actual=str(p.amounts), expected=str(reference.allocations),
                                 balance=str(p.unallocated), expected_balance=str(reference.unallocated))
    scored = [p for i, p in plans.items() if i not in references]
    return dict(samples=len(references), matches=matches, mismatches=mismatches,
                experiments=diagnostics(list(plans.values())),
                sample_violations={i: e for i, e in errors.items() if i in references},
                scored=len(scored), scored_violations={i: e for i, e in errors.items() if i not in references},
                coverage=Counter("hold" if not p.amounts else "partial" if p.unallocated else "full"
                                 for p in scored),
                methods=Counter(p.method for p in scored),
                funded_placements=sum(len(p.amounts) for p in scored),
                extrapolations=[p.case_id for p in scored if any(d.extrapolation for d in p.decisions)],
                review_cases=[p.case_id for p in scored if p.review],
                review_reasons=Counter(reason for p in scored for reason in p.review),
                total_budget=str(sum(bundles[p.case_id].request.budget_usd for p in scored)),
                total_funded=str(sum(sum(p.amounts.values()) for p in scored)),
                total_unallocated=str(sum(p.unallocated for p in scored)))
