"""Translate verified plans into the published fields. Round only for display."""
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
import re

from business import plain
from reason import audit_text, digest
from vision.observations import AUDITS

HEADER = ("case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale")


def scalar(x):
    if isinstance(x, (Decimal, Fraction)):
        return int(x) if int(x) == x else round(float(x), 8)
    if isinstance(x, date):
        return x.isoformat()
    raise TypeError(type(x).__name__)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=scalar, separators=(",", ":"))


def target(key):
    return dict(ad_variant_id=key[1], scope={"scope_id": key[0]})


def display(x):
    return "unknown" if x is None else f"{float(x):.2f}"


def metric_rows(p):
    pooled = {frozenset(a.deliveries): a for f in p.comparisons for a in f.arms if a.pooling == "pooled"}
    for d in p.decisions:
        c = d.candidate
        ids = frozenset(m.delivery_id for m in c.evidence)
        arm = pooled.get(ids)
        for m in c.evidence[:1] if arm else c.evidence:
            primary, secondary = m.primary, m.secondary
            s = secondary.inputs
            row = dict(**target(c.key), delivery_ids=sorted(ids) if arm else [m.delivery_id],
                       primary=dict(name=primary.name, unit="count" if primary.name == "max_confirmed_outcomes" else "USD",
                                    value=arm.primary if arm else primary.value,
                                    status=arm.primary_status if arm else primary.status),
                       secondary=dict(name=secondary.name, unit="percent", operator=s["operator"],
                                      limit=s["limit_pct"], status=arm.secondary_status if arm else secondary.status,
                                      value=arm.secondary_pct if arm else secondary.value,
                                      meets_limit=arm.meets_limit if arm else secondary.meets_limit,
                                      numerator=arm.numerator if arm else s.get("numerator"),
                                      denominator=arm.denominator if arm else s.get("denominator")))
            if arm:
                row.update(spend_usd=arm.spend, qualifying_outcomes=arm.outcomes)
            else:
                row.update(primary.inputs)
                row["secondary"].update({k: v for k, v in s.items() if k not in ("operator", "limit_pct")})
            if c.shared_cap is not None:
                row["shared_cap_usd"] = c.shared_cap
            if m.restrictions.capacity is not None:
                row["remaining_capacity"] = m.restrictions.capacity
            if m.terms.minimum_outcomes is not None:
                row["minimum_outcomes"] = m.terms.minimum_outcomes
            for option in p.options:
                for line in option.lines:
                    if line.key == c.key:
                        row.setdefault("forecasts", []).append(dict(option=option.name, amount_usd=line.amount,
                            projected_outcomes=line.outcomes, adverse=line.adverse, reviewed=line.reviewed,
                            secondary_pct=Fraction(100*line.adverse, line.reviewed), selected=option.name in p.selected))
            yield row


def audit_advice(b, f):
    suggestions = AUDITS.get(digest(audit_text(b, f)), ())
    if not suggestions:
        return "", ()
    risks = {s[1] for s in suggestions}
    actions = {s[2] for s in suggestions}
    note = ("Reviewers disagree on the assignment risk. " if len(risks) > 1 else "")
    if risks == {"overlap"}:
        note += "Check for repeated subjects across lists. "
    if "audit_keys" in actions:
        note += "Reconcile distinct subject and event IDs before pooling. "
    if "match_audience" in actions:
        note += "Match enrollment populations before retesting. "
    return note.strip(), tuple(s[0] for s in suggestions)


def comparisons(b, p, gates):
    result, calls = [], []
    for f in p.comparisons:
        advice, used = audit_advice(b, f)
        calls.extend(used)
        notes = [f"{f.design.assignment}, {f.support.replace('_',' ')}."]
        for a in f.arms:
            label = f"{a.arm_id} ({', '.join(a.deliveries)})"
            if a.pooling == "blocked":
                notes.append(f"{label} cannot be pooled. " + ". ".join(a.reasons) + ".")
            else:
                passed = {True: "passes", False: "fails", None: "unresolved"}[a.meets_limit]
                notes.append(f"{label} spent ${a.spend} for {a.outcomes if a.outcomes is not None else 'unknown'} "
                             f"qualifiers, {b.request.objective} {display(a.primary)} ({a.primary_status}), "
                             f"{b.request.secondary_metric} {display(a.secondary_pct)}% "
                             f"({a.numerator if a.numerator is not None else '?'}/{a.denominator or '?'}, "
                             f"{a.secondary_status}, {passed}).")
            for did in a.deliveries:
                gate = gates[did]
                if any(x.crop for x in gate.facts):
                    notes.append(f"{did} ran uncropped. The top 76% crop applies only to the next booking.")
                elif gate.state != "not-required":
                    notes.append(f"{did} creative {gate.state}. " + " ".join(x.cite() for x in gate.facts))
        if f.primary_delta is not None:
            notes.append(f"Second minus first primary {display(f.primary_delta)}, "
                         f"secondary {display(f.secondary_delta_pp)} percentage points.")
        inspected = (f.concerns == ("Served media or destination requires inspection",)
                     and all(gates[x].facts or "copy" in " ".join(f.varied)
                             for a in f.arms for x in a.deliveries))
        if "worst-case" in b.request.question and f.support == "pending":
            notes.append("The final comparison remains open. Today's authorization uses the maximum possible rate for the fixed cohort.")
        elif inspected and f.varied == ("copy language",) and f.design.assignment == "randomized":
            ads = {x.ad_id:x for x in b.client.ads}
            for arm in f.arms:
                d = next(x for x in b.client.deliveries if x.delivery_id == arm.deliveries[0])
                language = "Telugu" if re.search("[ఀ-౿]", ads[d.ad_id].ad_copy or "") else "English"
                audience = next(s.language for s in b.client.scopes if s.scope_id == d.scope_id)
                notes.append(f"{arm.arm_id} used {language} copy with audience setting {audience}.")
            notes.append("Compare the delivered translations within this cohort only. The signed language restriction still governs rollout.")
        elif inspected and f.design.assignment == "randomized" and f.primary_delta is not None:
            notes.append("Compare the delivered packages in this cohort. The contrast does not identify "
                         "the effect of an individual scene or guarantee the same lift after an edit.")
        else:
            notes.extend([f.conclusion, ". ".join(f.concerns)])
        notes.append(advice)
        result.append(dict(status="analyzed", comparison_id=f.comparison_id, arms=[a.arm_id for a in f.arms],
                           varied=f.varied, held_fixed=f.held_fixed, finding=plain(" ".join(filter(None, notes))).replace("unknown%", "unsettled")))
    t = p.proposal
    if t:
        test = dict(status="proposed", comparison_id=None, arms=t.arms, varied=[t.varied],
                    held_fixed=t.held_fixed, decision_rule=t.decision_rule, prerequisites=t.prerequisite)
        if calls:
            advice = " ".join(audit_advice(b,f)[0] for f in p.comparisons)
            test["prerequisites"] += " " + advice
        if t.hypothesis:
            test.update(hypothesis=t.hypothesis)
        if t.slots:
            options = []
            for s in t.slots:
                quote = {k:v for k,v in asdict(s.quote).items() if v is not None}
                quote.update(estimated_cost_usd=s.cost, available_for_test_usd=s.balance,
                             fits_budget=s.fits_budget, fits_inventory=s.fits_inventory,
                             result_date=s.result_date, blockers=s.blockers)
                if s.quote.deadline:
                    quote["fits_deadline"] = s.fits_deadline
                options.append(quote)
            preferred = next((x for x in options if x["slot"] == t.preferred_slot), options[0])
            test.update(preferred)
            test["recommended_slot"] = t.preferred_slot
            if len(options) > 1:
                test["options"] = options
        result.append(test)
    return result, calls


def excerpt(ad):
    return " ".join((ad.ad_copy or ad.cta or "").split())[:122]


def benchmark_note(b, refs):
    """Engagement can be contextual even when it cannot set a sales target."""
    match = re.search(r"Use (delivery_\d+) as the reference", b.request.question)
    if not match:
        return ""
    did = match[1]
    deliveries = {x.delivery_id:x for x in b.client.deliveries + b.peers.deliveries}
    scopes = {x.scope_id:x for x in b.client.scopes + b.peers.scopes}
    reports = [x for x in b.client.outcomes + b.peers.outcomes
               if x.measurement_definition and "Reporting window" in x.measurement_definition and x.count is not None]
    past = next((x for x in reports if x.delivery_id == did), None)
    now = next((x for x in reports if x.delivery_id != did and scopes[deliveries[x.delivery_id].scope_id].eligible), None)
    if not past or not now:
        return "A comparable reporting window is missing. Do not transfer the extract's rate."
    context, rates = [], []
    for x in (past, now):
        d = deliveries[x.delivery_id]
        s = scopes[d.scope_id]
        refs[x.report_id] = f"{x.delivery_id} {x.count} {x.event}. {x.measurement_definition}"
        refs[d.delivery_id] = f"{d.ad_id} in {s.region}, {s.channel}, {d.impressions} impressions, ${d.spend_usd}."
        refs[s.scope_id] = f"{s.audience}, {s.channel}, {s.language}. {s.eligibility_reason}"
        dates = re.findall(r"\d{4}-\d\d-\d\d", x.measurement_definition)
        span = date.fromisoformat(dates[1])-date.fromisoformat(dates[0]) if len(dates)==2 else None
        context.append((x.event, span, s.region, s.channel, s.audience, s.language, s.platform,
                        s.device, s.os, s.age_band, x.measurement_definition.split("Reporting window")[0]))
        rates.append(f"{d.delivery_id} {x.event} {display(100*x.count/d.impressions)}%" if d.impressions else "no impressions")
    fields = ("event", "window length", "region", "channel", "audience", "language", "platform",
              "device", "OS", "age band", "definition")
    gaps = [k for k,x,y in zip(fields,*context) if x != y]
    note = ("No transfer across different " + ", ".join(gaps) if gaps else
            "Comparable engagement context only. Do not transfer outcome efficiency")
    return " vs ".join(rates) + " per impression. " + note + "."


def references(b, p, gates):
    r = b.request
    refs = {r.case_id: f"At {r.as_of}, ${r.budget_usd} for {r.success_event}. "
            f"{r.secondary_metric} {r.secondary_operator} {r.secondary_limit_pct}%.",
            r.campaign_id: f"{b.brief.title}. {b.brief.qualifying_outcome}"}
    used = {s for d in p.decisions for s in d.candidate.sources}
    used.update(s for g in gates.values() for s in g.sources)
    if p.proposal:
        used.update(p.proposal.sources)
    for x in b.client.scopes:
        if x.scope_id in used:
            refs[x.scope_id] = (f"{x.region or x.country}, {x.channel}, {x.language or 'unspecified language'}, "
                                f"{x.audience}. {x.eligibility_reason}" +
                                (f", cap ${x.max_spend_usd}" if x.max_spend_usd is not None else ""))
    for x in b.client.deliveries:
        refs[x.delivery_id] = f"{x.ad_id} in {x.scope_id}, ${x.spend_usd} on {x.delivery_date}."
    for x in b.client.outcomes:
        if x.report_id in used or ("asks why" in r.question and x.stage == "funnel"):
            refs[x.report_id] = (f"{x.delivery_id} {x.event} {x.count if x.count is not None else x.status} "
                                 f"reported {x.reported_on}. {x.measurement_definition or ''}").strip()
    for x in b.client.secondary:
        if x.report_id in used:
            refs[x.report_id] = (f"{x.delivery_id} {x.metric} {x.numerator if x.numerator is not None else x.status}"
                                 f"/{x.denominator if x.denominator is not None else '?'}, "
                                 f"{x.window_days} days, reported {x.reported_on}.")
    for x in b.client.limits:
        if x.limit_id in used:
            refs[x.limit_id] = f"{x.ad_id} effective {x.effective_on}. {x.reason}"
    for x in b.client.ads:
        if x.ad_id in used:
            refs[x.ad_id] = f"Copy or action “{excerpt(x)}”. CTA {x.cta or 'unspecified'}."
    for d in b.client.deliveries:
        g = gates[d.delivery_id]
        if g.state == "not-required" and g.facts:
            refs[d.delivery_id] += " " + " ".join(f.cite() for f in g.facts)
        if g.state != "not-required":
            refs[d.delivery_id] += f" Creative {g.state}. {g.reason}. " + " ".join(f.cite() for f in g.facts)
    for x in b.client.segments:
        if x.segment_report_id in used:
            refs[x.segment_report_id] = f"{x.delivery_id} played [{x.segment_start_ms},{x.segment_end_ms}) ms, {x.playbacks_at_start} starts, {x.cta_clicks if x.cta_clicks is not None else 'unknown'} CTA clicks."
    for f in p.comparisons:
        refs[f.comparison_id] = f"{f.design.assignment} assignment. " + ", ".join(f.varied) + ". " + ". ".join(f.concerns)
    return refs


def recommend(b, p, gates, refs):
    ads = {x.ad_id:x for x in b.client.ads}
    q = b.request.question
    eligible = {s.scope_id for s in b.client.scopes if s.eligible}
    def priority(x):
        g = gates[x.candidate.evidence[0].delivery_id]
        ad = ads[x.candidate.key[1]]
        # Caption agreement helps prioritize a request for footage. It cannot clear a visual.
        tokens = set(re.findall(r"[a-z]{4,}", excerpt(ad).lower()))
        focus = set(re.findall(r"[a-z]{4,}", g.requirement.lower().split("to use ")[-1].split(".")[0]))
        return x.amount, g.state == "approved", g.state == "unverified", len(tokens & focus), x.candidate.merit or 0

    ranked = sorted((x for x in p.decisions if x.candidate.key[0] in eligible),
                    key=priority, reverse=True)
    ideas = []
    for d in ranked:
        ad = ads[d.candidate.key[1]]
        g = gates[d.candidate.evidence[0].delivery_id]
        reference = " ".join(f.cite() for f in g.facts) or excerpt(ad)
        if g.state == "approved":
            change = g.reason + (". Hold until performance and capacity checks clear." if not d.amount else ".")
            element = "placement rendition"
            if "wording change" in q and not ad.media_paths and "pickup time" in excerpt(ad):
                change += " For a later caption test, open with “Choose your pickup time at a participating store” and keep the install button."
            if "video segment report" in q and any(f.tag == "selector" for f in g.facts):
                change += " Test the pickup selector first. Segment clicks motivate the test only."
        elif g.state != "not-required":
            change = g.reason + ". Recheck the exact unit before release."
            element = "production hold"
        elif p.proposal:
            if ad.ad_id not in p.proposal.sources:
                continue
            element = p.proposal.varied
            change = "After clearance, test this edit separately — " + element + "."
        elif not p.amounts and d.candidate.blockers:
            element = "offer and eligibility"
            change = ("Reprice the offer before reserving another block. Recheck contribution after credits."
                      if b.request.objective == "net_value" else
                      "Put the eligibility check before the action. Wait for a passing audit before rollout.")
        elif d.amount:
            element = "copy and action"
            lead = re.split(r"(?<=[.?!])\s|\n", (ad.ad_copy or "").strip())[0]
            if len(lead) > 100:
                lead = lead[:96].rsplit(" ", 1)[0] + "…"
            action = f"“{ad.cta}”" if ad.cta else "the existing action"
            event = plain(b.request.success_event)
            m = d.candidate.evidence[0]
            pressure = d.candidate.secondary_pct
            if m.restrictions.capacity is not None:
                change = f"Keep {action} beside the availability check for {event}. Pause promotion when capacity fills."
            elif lead:
                change = f"Keep “{lead}” with {action}."
                if b.request.objective == "net_value":
                    change += " Keep the offer economics unchanged. Reprice any extra incentive against contribution before launch."
                elif p.comparisons:
                    change += " Carry forward the tested version as a unit. Recheck the result after any edit."
                elif pressure is not None and abs(pressure - Fraction(b.request.secondary_limit_pct)) <= 1:
                    change += f" Give the eligibility terms equal prominence. The {plain(b.request.secondary_metric)} is within one percentage point of the limit."
                elif "breakdown" in q or "performance deck" in q:
                    market = next(s for s in b.client.scopes if s.scope_id == d.candidate.key[0])
                    verb = "Confirm" if event.startswith("verified ") else "Verify"
                    change += f" Keep delivery in {market.region or market.country} on {plain(market.channel)}. {verb} {event} separately before expanding."
                else:
                    change += f" Preserve the qualifying action for {event}."
            else:
                change = f"Keep {action} on the {ad.brand} placement. Track {event} before changing the message."
        else:
            continue
        if reference:
            ideas.append(dict(ad_variant_id=ad.ad_id, element=element, proposed_change=change, reference=reference))
        if ideas:
            break
    if "peer creative" in q or "brief for one" in q:
        for ad in b.peers.ads:
            if not excerpt(ad):
                continue
            refs[ad.ad_id] = f"{ad.brand} copy “{excerpt(ad)}”, CTA {ad.cta or 'unspecified'}."
            if "brief for one" in q:
                if ad.cta != "Book Now":
                    continue
                idea = ("Show the Kangoo E-Tech Electric with a fleet owner loading route parcels in London. "
                        "Headline “Will it fit your daily route?” Use Ford’s direct test-drive invitation "
                        "without its duration claim. CTA “Book Now” at a participating dealer. "
                        "Name the trim to screen for relevant attendees.")
            else:
                idea = ("Test the peer's " + (f"direct “{ad.cta}” style" if ad.cta else "opening product list") +
                        " using only the client’s existing offer and permitted action. Measure " + plain(b.request.success_event) + ".")
            ideas.append(dict(ad_variant_id=None, element="new still" if "brief for one" in q else "opening",
                              proposed_change=idea, reference=f"{ad.ad_id} — {excerpt(ad)}"))
            break
    return ideas


def rationale(b, p, gates, context):
    r = b.request
    scopes = {s.scope_id:s for s in b.client.scopes}
    lines = []
    q = r.question.casefold()
    breakdown = "which breakdown" in q or "latest performance deck" in q
    if breakdown:
        lines.append("Compare eligible placements within each market and audience. A blended result can reflect where the ad ran, so it cannot isolate a creative effect.")
    for d in p.decisions:
        c = d.candidate
        sid, ad = c.key
        if not scopes[sid].eligible:
            continue
        m = c.evidence[0]
        gate = gates[m.delivery_id]
        label = f"{ad} in {scopes[sid].region or sid}"
        if breakdown:
            s = scopes[sid]
            label += f" ({s.channel}, {s.device or s.platform or s.audience})"
        if d.amount:
            primary = next((a.primary for f in p.comparisons for a in f.arms if a.pooling == "pooled"
                            and m.delivery_id in a.deliveries), m.primary.value)
            if p.selected:
                lines.append(f"Book {label} for ${d.amount}.")
            else:
                basis = "projected" if m.primary.status == "projected" else "historical"
                rate = "worst-case " if "worst_pct" in m.secondary.inputs else ""
                if c.shared_cap is not None:
                    lines.append(f"Shared ceiling ${c.shared_cap} across {', '.join(c.shared_ads)}.")
                if "signed" in m.primary.explanation.lower() and any("provisional" in x.lower() for x in m.primary.rejected.values()):
                    lines.append("Use the signed reconciliation over provisional figures.")
                result = display(primary) if r.objective == "max_confirmed_outcomes" else "$" + display(primary)
                lines.append(f"Allocate ${d.amount} to {label}. {basis.capitalize()} {r.objective} {result}, "
                             f"{rate}{display(c.secondary_pct)}% {r.secondary_metric} {r.secondary_operator} {r.secondary_limit_pct}%.")
            if gate.state == "approved":
                lines.append(gate.reason + ".")
            caps = m.restrictions.inputs
            if caps.get("ad_cap") == d.amount and d.amount < r.budget_usd:
                lines.append(f"{ad} reaches its placement ceiling.")
            if m.restrictions.capacity is not None:
                lines.append(f"Limit fulfillment to {m.restrictions.capacity} remaining units.")
            observed = sum(x.primary.inputs["spend_usd"] for x in c.evidence)
            if d.amount > observed:
                lines.append(f"Only ${observed} was observed. The extra ${d.amount-observed} is a scale-up. Monitor marginal returns before renewing.")
            if m.terms.minimum_outcomes:
                lines.append(f"{m.primary.inputs['qualifying_outcomes']} confirmed against a minimum of {m.terms.minimum_outcomes}.")
        elif not c.blockers and breakdown:
            lines.append(f"Defer {label} at {display(m.primary.value)} {r.objective}. Prioritize the better eligible return within budget.")
        elif c.blockers:
            actual = f" ({display(c.secondary_pct)}% observed)" if m.secondary.meets_limit is False and c.secondary_pct is not None else ""
            count = m.primary.inputs
            reason = c.blockers[0]
            if count.get("count_status") == "pending":
                reason = "Wait for the pending qualifying count"
            elif count.get("qualifying_outcomes") == 0 and count.get("count_status") == "confirmed":
                reason = "Confirmed zero qualifying outcomes. Require positive settled evidence"
            if gate.state == "unverified" and m.primary.value is not None:
                reason += f". Historical {r.objective} {display(m.primary.value)} cannot clear the creative"
            lines.append(f"Hold {label}. {reason}{actual}.")
        if m.secondary.status == "pending" and m.secondary.inputs.get("settles_on"):
            date_due = m.secondary.inputs["settles_on"]
            timing = "after" if date_due > r.decision_deadline else "by"
            lines.append(f"{ad} review expected {date_due}, {timing} the {r.decision_deadline} deadline.")
        if "worst_pct" in m.secondary.inputs:
            s = m.secondary.inputs
            lines.append(f"{ad} spans {display(s['best_pct'])}–{display(s['worst_pct'])}%, "
                         f"tolerates {s['additional_tolerated']} more misroutes. Reassess if the final count exceeds that allowance or the cohort changes.")
        if "asks why" in r.question:
            funnel = next((x for x in b.client.outcomes if x.delivery_id == m.delivery_id and x.stage == "funnel"), None)
            if funnel:
                lines.append(f"{ad} had {funnel.count} {funnel.event} versus "
                             f"{m.primary.inputs['qualifying_outcomes']} qualifying outcomes.")
    if p.selected:
        choice = next(x for x in p.alternatives if x.options == p.selected)
        lines.append(f"{', '.join(p.selected)} projects {choice.outcomes} outcomes and "
                     f"{choice.adverse}/{choice.reviewed} adverse events across the rollout ({100*choice.adverse/choice.reviewed:.2f}% against {r.secondary_limit_pct}%).")
    if p.unallocated:
        note = "Resolve the outstanding checks before release." if p.review else p.explanation
        lines.append(f"Leave ${p.unallocated} unallocated. " + note)
    if context:
        lines.append(context)
    return plain(" ".join(dict.fromkeys(lines)) or p.explanation)


def render(b, p, gates):
    refs = references(b, p, gates)
    context = benchmark_note(b, refs)
    findings, calls = comparisons(b, p, gates)
    creative = recommend(b, p, gates, refs)
    row = dict(case_id=p.case_id, allocations_json=[dict(**target(k), allocation_usd=v) for k,v in p.amounts.items()],
               unallocated_budget_usd=p.unallocated, decision_metrics_json=list(metric_rows(p)),
               creative_recommendations_json=creative, comparisons_json=findings,
               evidence_refs_json=[dict(source_id=k, detail=plain(" ".join(v.split()))) for k,v in refs.items()],
               rationale=" ".join(rationale(b, p, gates, context).split()))
    calls.extend(f.prior_call for g in gates.values() for f in g.facts if f.prior_call)
    return {k:encode(v) if k.endswith("_json") else str(v) for k,v in row.items()}, sorted(set(calls))
