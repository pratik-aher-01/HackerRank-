"""Independent identities and source checks. Does not call the measurement engine."""
from fractions import Fraction

from models import EvidenceBundle


def verify(b: EvidenceBundle, m) -> list[str]:
    errors = []

    def check(ok, message):
        if not ok:
            errors.append(message)

    r, c = b.request, b.client
    d = next((x for x in c.deliveries if x.delivery_id == m.delivery_id), None)
    if not d or (d.scope_id, d.ad_id) != (m.scope_id, m.ad_id):
        return ["unknown delivery or placement"]
    p, s, limits = m.primary, m.secondary, m.restrictions
    for x in (p, s):
        check(set(x.sources) <= b.source_ids() and {r.case_id, d.delivery_id} <= set(x.sources),
              "missing or foreign source")
        check(not set(x.sources).intersection(x.rejected), "cited a rejected source")
    check((p.name, s.name) == (r.objective, r.secondary_metric), "metric identity")
    check(p.inputs.get("spend_usd") == d.spend_usd, "historical spend")
    reports = [x for x in c.outcomes if x.report_id in p.sources]
    reviews = [x for x in c.secondary if x.report_id in s.sources]
    check(len(reports) <= 1 and len(reviews) <= 1, "multiple snapshots")
    if not reports:
        check(p.value is None and p.status == "unavailable", "unsupported primary")
        check(all(x.report_id in p.rejected for x in c.outcomes if x.delivery_id == d.delivery_id),
              "unexplained missing outcome")
    else:
        o = reports[0]
        check(o.delivery_id == d.delivery_id and o.stage == "outcome" and o.event == r.success_event,
              "wrong outcome cohort")
        check(o.count == p.inputs.get("qualifying_outcomes"), "qualifying count")
        check(o.reported_on <= r.as_of, "late outcome")
        n, spend = o.count, Fraction(d.spend_usd)
        if n is None:
            check(p.value is None and p.status == ("pending" if o.settles_on else "unavailable"),
                  "unsettled outcome")
        else:
            if m.terms.booking is not None and spend > 0:
                price = Fraction(m.terms.booking)
                check(any(l.limit_id in p.sources and l.max_spend_usd == price and
                          (l.scope_id, l.ad_id) == (d.scope_id, d.ad_id) for l in c.limits),
                      "unsupported quote")
                projected = p.inputs.get("projected_outcomes")
                check(type(projected) is int and projected * spend <= n * price < (projected + 1) * spend,
                      "projection violates whole-unit bounds")
                check(p.inputs.get("booking_usd") == price, "booking price")
                n, spend = projected or 0, price
            undefined = ((p.name == "cost_per_outcome" and n == 0)
                         or (p.name == "net_value" and m.terms.unit_value is None)
                         or (m.terms.booking is not None and d.spend_usd == 0))
            if undefined:
                check(p.value is None and p.status == "unavailable", "undefined primary")
            else:
                check(p.status == ("projected" if m.terms.booking is not None else "confirmed"),
                      "primary status")
                if p.name == "cost_per_outcome":
                    check(p.value is not None and p.value * n == spend, "cost identity")
                elif p.name == "max_confirmed_outcomes":
                    check(p.value == n, "volume identity")
                elif p.name == "net_value" and m.terms.unit_value is not None:
                    credit = n * Fraction(m.terms.incentive)
                    check(p.inputs.get("total_incentive_usd") == credit and
                          p.inputs.get("unit_value_usd") == m.terms.unit_value and
                          p.inputs.get("incentive_usd") == m.terms.incentive, "contribution inputs")
                    check(p.value is not None and
                          p.value + spend + credit == n * Fraction(m.terms.unit_value), "net identity")

    if not reviews:
        check(s.value is None and s.meets_limit is None and s.status == "unavailable",
              "unsupported secondary")
        check(all(x.report_id in s.rejected for x in c.secondary if x.delivery_id == d.delivery_id),
              "unexplained missing review")
    else:
        x = reviews[0]
        check(x.delivery_id == d.delivery_id and x.metric == r.secondary_metric and
              x.reported_on <= r.as_of, "wrong secondary cohort")
        num, den = x.numerator, x.denominator
        check((s.inputs.get("numerator"), s.inputs.get("denominator"), s.inputs.get("window_days"))
              == (num, den, x.window_days), "secondary inputs")
        check((s.inputs.get("operator"), s.inputs.get("limit_pct")) ==
              (r.secondary_operator, r.secondary_limit_pct), "secondary rule")
        if num is None or not den:
            pending = num is None and x.settles_on and den != 0
            check(s.value is None and s.meets_limit is None and
                  s.status == ("pending" if pending else "unavailable"), "missing rate")
            if "worst_pct" in s.inputs and m.terms.audit_counts and den:
                events, done = m.terms.audit_counts
                check(s.inputs["worst_pct"] * den == 100 * (events + den - done) and
                      s.inputs["best_pct"] * den == events * 100 and
                      s.inputs["worst_passes"] == (100 * (events + den - done) <= r.secondary_limit_pct * den),
                      "audit bounds")
        else:
            check(s.value is not None and s.value * den == num * 100, "rate identity")
            partial = (x.reported_on - d.delivery_date).days < x.window_days or (
                x.window_days < (m.terms.secondary_days or 0))
            margin = num * 100 - r.secondary_limit_pct * den
            expected = margin >= 0 if r.secondary_operator == ">=" else margin <= 0
            check(s.meets_limit is (None if partial else expected), "limit check")
            check(s.status == ("partial_window" if partial else "confirmed"), "review status")

    scope = next(x for x in c.scopes if x.scope_id == d.scope_id)
    cap = limits.ceiling_usd
    local = [x for x in c.limits if x.limit_id in limits.sources and
             (x.scope_id, x.ad_id) == (d.scope_id, d.ad_id)]
    check(set(limits.sources) <= b.source_ids() and d.scope_id in limits.sources, "limit sources")
    check(limits.capacity == (local[0].remaining_capacity if local else None), "capacity")
    if cap is None:
        check(bool(m.unresolved), "unexplained missing ceiling")
    else:
        ceilings = [r.budget_usd, scope.max_spend_usd] + [l.max_spend_usd for l in local]
        if d.ad_id in m.terms.shared_ads:
            ceilings.append(m.terms.shared_cap)
        bounds = [v for v in ceilings if v is not None]
        if not scope.eligible or limits.capacity == 0 or (
                m.terms.booking is not None and any(v < m.terms.booking for v in bounds)):
            check(cap == 0, "blocked placement")
        else:
            check(cap in bounds and all(0 <= cap <= v for v in bounds), "spend ceiling")
    return errors
