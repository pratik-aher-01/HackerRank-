"""Check delivered fields, original records and cross-field identities outside the solver."""
from business import plain
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import re

from evaluation.allocation import verify_plan
from evaluation.verify import verify
from presentation import HEADER, render
from evaluation.claims import source_checks
from vision.media import _path
from vision.observations import OBSERVATIONS


def check_exchange(b, p):
    """A feasible one-cent swap disproves optimality for an ordinary divisible buy."""
    if p.method != "divisible ranking" or any(d.candidate.shared_cap is not None for d in p.decisions):
        return []
    rates = {}
    for d in p.decisions:
        c = d.candidate
        if c.blockers or len(c.evidence) != 1:
            continue
        m = c.evidence[0]
        value = m.primary.value if b.request.objective == "net_value" else m.primary.inputs["qualifying_outcomes"]
        rates[c.key] = Fraction(value) / Fraction(m.primary.inputs["spend_usd"])
    for d in p.decisions:
        c = d.candidate
        if c.key not in rates or d.amount >= c.ceiling:
            continue
        sid = c.key[0]
        cap = next(s.max_spend_usd for s in b.client.scopes if s.scope_id == sid)
        room = cap is None or sum(v for (s,_), v in p.amounts.items() if s==sid) < cap
        if room and p.unallocated >= Decimal("0.01"):
            return ["unused feasible room"]
        if any(k in rates and rates[k] < rates[c.key] and (room or k[0]==sid) for k in p.amounts):
            return ["dominated allocation"]
    return []


def parse(row):
    def invalid(value):
        raise ValueError("non-finite number")
    if tuple(row) != HEADER or not row["rationale"].strip():
        raise ValueError("invalid header or missing rationale")
    fields = {}
    for k, v in row.items():
        if "\n" in v or "\r" in v:
            raise ValueError("multiline output")
        if k.endswith("_json"):
            values = json.loads(v, parse_float=Decimal, parse_constant=invalid)
            if not isinstance(values, list) or any(type(x) is not dict for x in values):
                raise ValueError("expected array of objects")
            fields[k[:-5]] = values
    return fields


def close(value, exact):
    if exact is None:
        return value is None
    return type(value) in (Decimal, int) and abs(Fraction(value)-exact) <= Fraction(1, 10**8)


def placement(x):
    return x["scope"]["scope_id"], x["ad_variant_id"]


def media_issues(root, b, gates, p):
    errors = []
    ads = {x.ad_id:x for x in b.client.ads}
    for d in b.client.deliveries:
        g = gates[d.delivery_id]
        ad = ads[d.ad_id]
        if g.state == "approved":
            text = g.requirement.casefold()
            if not text or (not g.facts and not any(k in text for k in (
                    "body copy", "caption-only", "copy", "wording", "message", "text proof"))):
                errors.append("approval without visual or copy support")
            if "exactly one image" in text and len(ad.media_paths) != 1:
                errors.append("attachment count")
            if "caption-only" in text and (ad.media_paths or ad.cta != "Install Now"):
                errors.append("text booking")
            if "telugu body" in text and not re.search("[ఀ-౿]", ad.ad_copy or ""):
                errors.append("language")
            if "top 76%" in text and not any(f.crop and f.tag=="no_address" for f in g.facts):
                errors.append("unverified crop")
            if "gallery" in text and not any(f.attachment > 0 and f.tag=="in_hand" for f in g.facts):
                errors.append("attachment order")
            if (d.scope_id,d.ad_id) in p.amounts and not set(g.sources) <= b.source_ids():
                errors.append("creative sources")
        for f in g.facts:
            if (not 0 <= f.attachment < len(ad.media_paths) or ad.media_paths[f.attachment] != f.asset
                    or sha256(_path(root, f.asset).read_bytes()).hexdigest() != f.sha256):
                errors.append("incorrect source or position")
            if (f.tag, f.description, f.timestamp_us, f.prior_call) not in OBSERVATIONS.get(
                    (f.sha256, f.window, f.crop), ()):
                errors.append("unsupported observation")
            if f.asset.endswith(".mp4") and (f.timestamp_us is None or not f.window or not any(
                    s.delivery_id == d.delivery_id and s.segment_start_ms*1000 <= f.timestamp_us < s.segment_end_ms*1000
                    and s.segment_report_id in g.sources for s in b.client.segments)):
                errors.append("frame outside playback")
    return errors


def check_metrics(b, p, fields):
    errors = []
    observed = Counter()
    m = {m.delivery_id:m for d in p.decisions for m in d.candidate.evidence}
    pooled = {frozenset(a.deliveries):a for f in p.comparisons for a in f.arms if a.pooling=="pooled"}
    for x in fields["decision_metrics"]:
        ids = x["delivery_ids"]
        observed.update(ids)
        rows = [m[k] for k in ids]
        first = rows[0]
        if any(placement(x) != (item.scope_id,item.ad_id) for item in rows):
            errors.append("metric scope")
        a = pooled.get(frozenset(ids))
        if len(ids)>1 and not a:
            errors.append("unverified pooling")
        primary, secondary = x["primary"],x["secondary"]
        r = b.request
        if (primary["name"] != r.objective or primary["unit"] != ("count" if r.objective=="max_confirmed_outcomes" else "USD")
                or secondary["name"] != r.secondary_metric or secondary["unit"] != "percent"
                or secondary["operator"] != r.secondary_operator or secondary["limit"] != r.secondary_limit_pct):
            errors.append("metric definition")
        if (not close(primary["value"], a.primary if a else first.primary.value)
                or primary["status"] != (a.primary_status if a else first.primary.status)
                or x["spend_usd"] != sum(row.primary.inputs["spend_usd"] for row in rows)
                or x["qualifying_outcomes"] != (a.outcomes if a else first.primary.inputs["qualifying_outcomes"])):
            errors.append("primary value or inputs")
        if (not close(secondary["value"], a.secondary_pct if a else first.secondary.value)
                or secondary["meets_limit"] is not (a.meets_limit if a else first.secondary.meets_limit)
                or secondary["status"] != (a.secondary_status if a else first.secondary.status)
                or secondary["numerator"] != (a.numerator if a else first.secondary.inputs.get("numerator"))
                or secondary["denominator"] != (a.denominator if a else first.secondary.inputs.get("denominator"))):
            errors.append("secondary value or inputs")
        for key in ("projected_outcomes", "booking_usd", "unit_value_usd", "total_incentive_usd"):
            if not a and x.get(key) != first.primary.inputs.get(key):
                errors.append("forecast or economics")
        for key in ("best_pct","worst_pct","additional_tolerated"):
            if not a and not close(secondary.get(key),first.secondary.inputs.get(key)):
                errors.append("uncertainty bounds")
    if observed != Counter(m.keys()):
        errors.append("metric coverage")
    return errors


def audit(root, b, p, gates, row):
    fields = parse(row)
    errors = verify_plan(b, p, clearances=gates)
    errors.extend(check_exchange(b,p))
    errors.extend(media_issues(root,b,gates,p))
    r = b.request
    if row["case_id"] != r.case_id or b.brief.campaign_id != r.campaign_id:
        errors.append("wrong request or brief")
    if any(x.case_id != r.case_id for x in b.client.scopes):
        errors.append("foreign client scope")
    for records in (b.client,b.peers):
        for group in vars(records).values():
            for x in group:
                if any(getattr(x,k,r.as_of) > r.as_of for k in ("delivery_date","effective_on","reported_on")):
                    errors.append("late source")
    amounts = {placement(x):x["allocation_usd"] for x in fields["allocations"]}
    if (amounts != p.amounts or len(amounts) != len(fields["allocations"])
            or any(type(x) not in (Decimal,int) or x <= 0 for x in amounts.values())
            or sum(amounts.values()) + Decimal(row["unallocated_budget_usd"]) != r.budget_usd):
        errors.append("serialized spending")
    refs = {x["source_id"]:x["detail"] for x in fields["evidence_refs"]}
    needed = {r.case_id,r.campaign_id}
    for decision in p.decisions:
        needed.update(decision.candidate.sources)
        for m in decision.candidate.evidence:
            errors.extend(verify(b,m))
            if gates[m.delivery_id].state != "not-required":
                needed.update(gates[m.delivery_id].sources)
                if gates[m.delivery_id].reason not in refs.get(m.delivery_id,""):
                    errors.append("missing approval detail")
    if p.proposal:
        needed.update(p.proposal.sources)
    if (not needed <= refs.keys() <= b.source_ids() or len(refs) != len(fields["evidence_refs"])
            or any(not x.strip() for x in refs.values())):
        errors.append("missing, repeated or unknown citation")
    for report in b.client.outcomes + b.client.secondary + b.peers.outcomes:
        if report.report_id in refs and report.delivery_id not in refs[report.report_id]:
            errors.append("citation points to different delivery")
    errors.extend(check_metrics(b,p,fields))
    for idea in fields["creative_recommendations"]:
        ad = idea["ad_variant_id"]
        reference = idea["reference"]
        if (not idea["element"] or not idea["proposed_change"] or not reference
                or ad is not None and ad not in refs
                or not any(reference in text for text in refs.values()) and
                not any(reference == f"{a.ad_id} — " + " ".join((a.ad_copy or "").split())[:122]
                        and a.ad_id in refs for a in b.peers.ads)):
            errors.append("unsupported creative reference")
    tests = fields["comparisons"]
    analyzed = {x["comparison_id"]:x for x in tests if x["status"]=="analyzed"}
    proposed = [x for x in tests if x["status"]=="proposed"]
    if (set(analyzed) != {f.comparison_id for f in p.comparisons}
            or len(proposed)!=int(bool(p.proposal)) or len(tests)!=len(analyzed)+len(proposed)):
        errors.append("comparison coverage")
    for x in tests:
        if any(type(x[k]) is not list or any(type(y) is not str for y in x[k])
               for k in ("arms","held_fixed","varied")):
            errors.append("invalid test schema")
    for f in p.comparisons:
        x = analyzed.get(f.comparison_id)
        if x:
            finding = x["finding"]
            if f.support != "element" and "design isolates" in finding:
                errors.append("unjustified causal credit")
            for arm in f.arms:
                if arm.pooling != "blocked" and any(
                        f"{float(v):.2f}" not in finding for v in (arm.primary, arm.secondary_pct) if v is not None):
                    errors.append("missing arm result")
        if x and (x["arms"] != [a.arm_id for a in f.arms] or x["varied"] != list(f.varied)
                  or x["held_fixed"] != list(f.held_fixed)
                  or any(k not in x["finding"] for a in f.arms for k in (a.arm_id,*a.deliveries))
                  or f.comparison_id not in refs):
            errors.append("unsupported comparison")
    if proposed and p.proposal:
        x = proposed[0]
        if (x["comparison_id"] is not None or len(set(x["arms"]))!=2 or not x["held_fixed"]
                or not x["varied"] or plain(r.objective) not in x["decision_rule"] or plain(r.secondary_metric) not in x["decision_rule"]):
            errors.append("incomplete proposal")
        for slot in p.proposal.slots:
            card = next((z for z in x.get("options",[x]) if z.get("slot")==slot.quote.slot), {})
            if (card.get("estimated_cost_usd")!=slot.cost or card.get("available_for_test_usd")!=p.unallocated
                    or card.get("fits_budget") is not slot.fits_budget or card.get("fits_deadline") is not slot.fits_deadline):
                errors.append("incorrect test cost or timing")
    errors.extend(source_checks(b, p, gates, fields, row["rationale"]))
    # Serialization integrity is separate from source checks. A valid record ID
    # alone cannot justify appended claims or changes to a supported template.
    expected, _ = render(b, p, gates)
    for key in ("rationale", "creative_recommendations_json", "comparisons_json", "evidence_refs_json"):
        if row[key] != expected[key]:
            errors.append("changed narrative in " + key)
    return sorted(set(errors))
