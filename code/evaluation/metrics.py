"""Evaluate reference-covered placements only. All client deliveries remain auditable."""
from collections import Counter, defaultdict
from fractions import Fraction

from measurement import measure
from .verify import verify


def compare_samples(measurements, plans):
    checks = defaultdict(Counter)
    mismatches = []
    covered = expected = 0

    def record(test, ok, detail=None):
        checks[test]["total"] += 1
        checks[test]["matched"] += int(ok)
        if not ok:
            mismatches.append((case_id, key, test, detail))

    for case_id, plan in plans.items():
        sources = {ref.source_id for ref in plan.references}
        for key, item in plan.metrics.items():
            expected += 1
            rows = [m for m in measurements[case_id] if (m.scope_id, m.ad_id) == key]
            if len(rows) != 1:
                mismatches.append((case_id, key, "coverage", len(rows)))
                continue
            covered += 1
            row = rows[0]
            for label, metric in (("primary", row.primary), ("secondary", row.secondary)):
                target = item[label]
                record(label + "_status", target["status"] == metric.status, metric.status)
                if target["value"] is None:
                    record(label + "_null", metric.value is None)
                else:
                    # The published worked cells display up to two decimals.
                    # Compare to the nearest half-cent or half of 0.01 percentage point.
                    ok = metric.value is not None and abs(metric.value - Fraction(target["value"])) <= Fraction(1, 200)
                    record(label + "_numeric", ok, str(metric.value))
                prefix = "outcome-report_" if label == "primary" else "secondary-report_"
                reports = [x for x in metric.sources if x.startswith(prefix)]
                record(label + "_citation", len(reports) == 1 and reports[0] in sources, reports)
            record("secondary_limit", row.secondary.meets_limit is item["secondary"]["meets_limit"])
            for field, input_name in (("spend_usd", "spend_usd"), ("qualifying_outcomes", "qualifying_outcomes")):
                if field in item:
                    record(field, item[field] == row.primary.inputs[input_name])
    return dict(covered=covered, expected=expected, checks=dict(checks), mismatches=mismatches)


def signature(measurements, field):
    """Detect changes to the actual values or states, independent of ID churn."""
    result = Counter()
    for row in measurements:
        metric = getattr(row, field)
        value = ((metric.status, metric.value, metric.meets_limit) if field != "restrictions"
                 else (metric.ceiling_usd, metric.capacity, row.terms.shared_cap))
        result[value] += 1
    return result


def benchmark_metrics(bundles, plans, pairs):
    rows = {i: measure(b) for i, b in bundles.items()}
    verification = []
    unresolved = defaultdict(set)
    eligible_unresolved = set()
    stats = Counter()
    for i, items in rows.items():
        b = bundles[i]
        eligible = {s.scope_id for s in b.client.scopes if s.eligible}
        for row in items:
            issues = verify(b, row)
            if issues:
                verification.append((i, row.delivery_id, issues))
            if i not in plans:
                stats["primary_" + row.primary.status] += 1
                stats["secondary_" + row.secondary.status] += 1
                for flag in row.unresolved:
                    unresolved[flag].add(i)
                    if row.scope_id in eligible:
                        eligible_unresolved.add(i)

    changes = Counter()
    for left, right in pairs:
        changed = [field for field in ("primary", "secondary", "restrictions")
                   if signature(rows[left], field) != signature(rows[right], field)]
        changes.update(changed)
        changes["any" if changed else "unchanged"] += 1
    return dict(sample=compare_samples(rows, plans), deliveries_checked=sum(map(len, rows.values())),
                verification_errors=verification, scored_status=stats,
                unresolved_cases={k: sorted(v) for k, v in unresolved.items()},
                eligible_cases_flagged=sorted(eligible_unresolved), paired_changes=changes)
