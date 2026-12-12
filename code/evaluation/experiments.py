"""Audit reported arm membership, numerical identities and future quotes independently."""
from collections import Counter, defaultdict
from datetime import timedelta
from fractions import Fraction
from math import ceil

from experiments.proposals import read_quotes


def _check_arm(b, arm, members, design, metrics, repeated):
    ids = [x.delivery_id for x in members]
    if Counter(arm.deliveries) != Counter(ids):
        return ["assignment membership"]
    rows = [metrics[i] for i in ids]
    required = {members[0].comparison_id, *ids}
    for m in rows:
        required.update([m.scope_id, m.ad_id, *m.primary.sources, *m.secondary.sources])
    required.update(v.segment_report_id for v in b.client.segments if v.delivery_id in ids)
    errors = [] if set(arm.sources) == required else ["arm evidence"]
    windows = {m.secondary.inputs.get("window_days") for m in rows}
    dates = {d.delivery_date for d in b.client.deliveries if d.delivery_id in ids}
    definitions = {o.measurement_definition for o in b.client.outcomes
                   if o.report_id in required and o.measurement_definition}
    split = len(ids) > 1
    safe = (design.unique_units and not design.concerns and design.assignment != "conflicting"
            and len({(m.scope_id, m.ad_id, m.terms.unit_value, m.terms.incentive) for m in rows}) == 1
            and len(dates) == len(windows) == 1 and None not in windows and len(definitions) <= 1
            and all(m.primary.inputs["count_status"] == m.secondary.status == "confirmed" for m in rows))
    if repeated.intersection(ids) or (split and not safe):
        if arm.pooling != "blocked" or not arm.reasons or any(v is not None for v in (
                arm.primary, arm.outcomes, arm.spend, arm.numerator, arm.denominator,
                arm.secondary_pct, arm.meets_limit)):
            errors.append("unverified delivery pooling")
        return errors
    if arm.pooling != ("pooled" if split else "single"):
        errors.append("incorrect aggregation status")
    r = b.request
    counts = [m.primary.inputs["qualifying_outcomes"] for m in rows]
    count = None if None in counts else sum(counts)
    spend = sum(m.primary.inputs["spend_usd"] for m in rows)
    if (arm.spend, arm.outcomes, arm.window_days) != (spend, count, next(iter(windows))):
        errors.append("arm inputs")
    if r.objective == "cost_per_outcome":
        correct = (arm.primary is not None and arm.primary * count == spend) if count else arm.primary is None
    elif r.objective == "max_confirmed_outcomes":
        correct = arm.primary == count
    else:
        t = rows[0].terms
        correct = (arm.primary is not None and
                   arm.primary + Fraction(spend) + count * Fraction(t.incentive) == count * Fraction(t.unit_value)
                   if count is not None and t.unit_value is not None else arm.primary is None)
    status = "confirmed" if arm.primary is not None else rows[0].primary.status
    if not correct or arm.primary_status != status:
        errors.append("arm objective")
    if arm.secondary_status != rows[0].secondary.status:
        errors.append("arm review status")
    if rows[0].secondary.status == "confirmed":
        n = sum(m.secondary.inputs["numerator"] for m in rows)
        d = sum(m.secondary.inputs["denominator"] for m in rows)
        margin = 100 * n - d * r.secondary_limit_pct
        passes = margin <= 0 if r.secondary_operator == "<=" else margin >= 0
        if ((arm.numerator, arm.denominator, arm.meets_limit) != (n, d, passes)
                or arm.secondary_pct is None or d * arm.secondary_pct != 100 * n):
            errors.append("arm secondary")
    elif arm.secondary_pct is not None or arm.meets_limit is not None:
        errors.append("unsettled arm rate")
    return errors


def _check_trial(b, plan, metrics):
    approved = {s for m in metrics for s in m.restrictions.sources}
    quotes = read_quotes(b, approved)
    test = plan.proposal
    if not test:
        return ["omitted trial estimate"] if quotes else []
    if (tuple(x.quote for x in test.slots) != quotes or not set(test.sources) <= b.source_ids()
            or not all(q.source_id in test.sources for q in quotes)):
        return ["trial sources"]
    errors, possible = [], []
    balance = b.request.budget_usd - sum(plan.amounts.values())
    for x in test.slots:
        q = x.quote
        cost = q.total_quote if q.media_per_arm is None else q.media_per_arm + q.setup + q.media_per_arm
        affordable = None if cost is None else cost <= balance and cost <= b.brief.testing_allowance_usd
        inventory = end = on_time = None
        if q.minimum_per_arm is not None:
            if q.available_per_arm is not None:
                inventory = q.minimum_per_arm <= q.available_per_arm
            if q.start and q.daily_per_arm and q.reporting_days is not None:
                days = ceil(Fraction(q.minimum_per_arm, q.daily_per_arm))
                end = q.start + timedelta(days=q.reporting_days + days)
        if end and q.deadline:
            on_time = end <= q.deadline
        ok = (affordable and (q.minimum_per_arm is None or inventory) and
              (not q.deadline or on_time) and q.daily_per_arm != 0)
        if ok:
            possible.append(q)
        if (x.balance_after_estimate != (balance - cost if cost is not None else None)
                or (x.cost, x.balance, x.fits_budget, x.fits_inventory, x.result_date, x.fits_deadline)
                != (cost, balance, affordable, inventory, end, on_time) or bool(x.blockers) == bool(ok)):
            errors.append("trial feasibility")
    largest = max(possible, key=lambda q: q.minimum_per_arm or 0, default=None)
    if test.preferred_slot != (largest.slot if largest else None):
        errors.append("unsupported trial selection")
    return errors


def _check_contrast(b, f, metrics):
    if len(f.arms) != 2 or any(a.pooling == "blocked" for a in f.arms):
        return ["incomplete contrast"] if (f.primary_delta is not None or f.secondary_delta_pp is not None
                or f.leading_arm or f.support not in ("pending", "inconclusive")) else []
    errors = []
    a, z = f.arms
    r = b.request
    if f.primary_delta is not None and (a.spend != z.spend or None in (a.primary, z.primary)
                                        or a.primary + f.primary_delta != z.primary):
        errors.append("invalid arm contrast")
    if f.secondary_delta_pp is not None and (a.window_days != z.window_days
            or None in (a.secondary_pct, z.secondary_pct, a.window_days)
            or a.secondary_pct + f.secondary_delta_pp != z.secondary_pct):
        errors.append("invalid review contrast")
    if f.support in ("pending", "inconclusive"):
        if f.leading_arm is not None:
            errors.append("unsupported winner")
        return errors
    if f.primary_delta is None or f.secondary_delta_pp is None or f.concerns or f.design.concerns:
        errors.append("incomplete contrast")
        return errors
    if f.support == "element":
        catalog = {ad.ad_id: ad for ad in b.client.ads}
        left, right = (catalog[metrics[arm.deliveries[0]].ad_id] for arm in f.arms)
        edits = sum((left.cta != right.cta, left.ad_copy != right.ad_copy, left.media_paths != right.media_paths))
        if edits > 1 or len(f.varied) != 1 or len(f.design.changes) > 1 or not f.design.offer_fixed:
            errors.append("confounded element")
    allowed = [x for x in f.arms if x.meets_limit and x.outcomes and x.primary is not None
               and (r.objective != "net_value" or x.primary > 0)]
    expected = None
    if allowed and (len(allowed) == 1 or a.primary != z.primary):
        choose = min if r.objective == "cost_per_outcome" else max
        expected = choose(allowed, key=lambda x: x.primary).arm_id
    if f.leading_arm != expected:
        errors.append("unsupported winner")
    return errors


def verify_experiments(b, plan, measurements, reader):
    errors = _check_trial(b, plan, measurements)
    metrics = {m.delivery_id: m for m in measurements}
    records = defaultdict(list)
    for row in b.client.comparisons:
        records[row.comparison_id].append(row)
    if Counter(f.comparison_id for f in plan.comparisons) != Counter(records.keys()):
        return errors + ["comparison coverage"]
    approved = []
    grouped_ids = set()
    for f in plan.comparisons:
        rows = records[f.comparison_id]
        design = reader(tuple(rows))
        counts = Counter(x.delivery_id for x in rows)
        repeated = {i for i, n in counts.items() if n > 1}
        groups = defaultdict(list)
        for row in rows:
            groups[row.arm_id].append(row)
        if design != f.design or Counter(a.arm_id for a in f.arms) != Counter(groups.keys()):
            errors.append("comparison design")
            continue
        for arm in f.arms:
            members = groups[arm.arm_id]
            issues = _check_arm(b, arm, members, design, metrics, repeated)
            errors.extend(issues)
            if len(members) > 1 or repeated.intersection(arm.deliveries):
                grouped_ids.update(x.delivery_id for x in members)
                if arm.pooling == "pooled" and not issues:
                    approved.append(set(arm.deliveries))
        if f.support in ("element", "whole_ad") and (
                design.assignment != "randomized" or design.concerns or design.needs_inspection or f.concerns):
            errors.append("unsupported attribution")
        if all(a.deliveries and set(a.deliveries) <= metrics.keys() for a in f.arms):
            errors.extend(_check_contrast(b, f, metrics))
    for key in plan.amounts:
        ids = {i for i, m in metrics.items() if (m.scope_id, m.ad_id) == key}
        if (len(ids) > 1 or ids & grouped_ids) and approved.count(ids) != 1:
            errors.append("unverified delivery pooling")
    return errors


def diagnostics(plans):
    findings = [f for p in plans for f in p.comparisons]
    trials = [p.proposal for p in plans if p.proposal]
    return dict(comparisons=len(findings), assignments=sum(len(a.deliveries) for f in findings for a in f.arms),
                design=Counter(f.design.assignment for f in findings),
                support=Counter(f.support for f in findings),
                aggregation=Counter(a.pooling for f in findings for a in f.arms),
                blocked={p.case_id: a.reasons for p in plans for f in p.comparisons
                         for a in f.arms if a.pooling == "blocked"},
                proposals=len(trials), priced=sum(bool(t.slots) for t in trials),
                feasible_quotes=sum(t.preferred_slot is not None for t in trials),
                beyond_history_usd=str(sum(d.scale_check.additional_exposure
                                           for p in plans for d in p.decisions if d.scale_check)))
