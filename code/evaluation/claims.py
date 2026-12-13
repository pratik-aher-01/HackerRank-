"""Challenge the interpretation with original records, independently of the rule reader."""
from datetime import date
from decimal import Decimal
import re


def claims(b, plan, gates):
    for decision in plan.decisions:
        c = decision.candidate
        yield dict(kind="rollout" if decision.amount else "withhold", placement=c.key,
                   amount=decision.amount, sources=c.sources, grounds=decision.reasons,
                   evidence=[dict(delivery=m.delivery_id, primary=m.primary.value,
                                  secondary=m.secondary.value, status=m.secondary.status,
                                  clearance=gates[m.delivery_id].state) for m in c.evidence])
    for f in plan.comparisons:
        yield dict(kind="comparison", sources=[f.comparison_id], permitted=f.support,
                   changed=f.varied, unresolved=f.concerns, primary_change=f.primary_delta,
                   secondary_change_pp=f.secondary_delta_pp)
    if plan.proposal:
        yield dict(kind="future only", sources=plan.proposal.sources,
                   edit=plan.proposal.varied, conditions=plan.proposal.prerequisite)


def source_checks(b, plan, gates, fields, rationale):
    errors = []
    q = b.request.question
    named = list(dict.fromkeys(re.findall(r"\bad_\d+\b", q)))
    if re.search(r"\bsecond (?:variant|ad|advertisement|version)\b", q, re.I) and len(named) >= 2:
        tests = [x for x in fields["comparisons"] if x.get("status") == "proposed"]
        if len(tests) != 1 or any(named[1] not in re.findall(r"ad_\d+", arm) for arm in tests[0]["arms"]):
            errors.append("wrong requested experiment target")
    # Independent date/amount scan. Never accept the solver's cap as its own proof.
    if len(named) >= 2 and re.search(
            r"ad_\d+ and ad_\d+ together|(?:joint|shared|pooled|aggregate|combined|collective|cumulative|overall) "
            r"(?:spend\w* )?(?:cap|ceiling|limit|maximum|allowance)", q, re.I):
        dated = []
        for part in re.split(r"[.?!]\s+", q):
            days = re.findall(r"\d{4}-\d\d-\d\d", part)
            values = re.findall(r"\$(\d+(?:\.\d+)?)", part)
            if len(days) == len(values) == 1:
                try:
                    when = date.fromisoformat(days[0])
                except ValueError:
                    continue
                if when <= b.request.as_of:
                    dated.append((when, Decimal(values[0])))
        if dated and plan.amounts:
            latest = max(d for d,v in dated)
            limits = {v for d,v in dated if d == latest}
            spend = sum(v for (_,ad),v in plan.amounts.items() if ad in named)
            if len(limits)!=1 or spend > min(limits) or any(
                    x.get("shared_cap_usd") not in limits for x in fields["decision_metrics"]
                    if x["ad_variant_id"] in named):
                errors.append("source ceiling disagreement")

    mandatory = re.search(
        r"placement review|only authorize rollout|actual shoe still|"
        r"must (?:visibly )?(?:display|show|depict)|what can go live today|"
        r"sign-off is conditional|artwork must|prohibited unless|gated on|contingent on", q, re.I)
    for d in b.client.deliveries:
        if (d.scope_id,d.ad_id) not in plan.amounts:
            continue
        gate = gates[d.delivery_id]
        if mandatory and gate.state != "approved":
            errors.append("missing source-mandated approval")
        active = [x for x in b.client.limits if (x.ad_id,x.scope_id)==(d.ad_id,d.scope_id)]
        latest = max(((x.effective_on,x.reported_on) for x in active), default=None)
        for x in active:
            if (x.effective_on,x.reported_on) != latest:
                continue
            if re.search(r"no placements|approval revoked|may no longer run", x.reason, re.I):
                errors.append("revoked source")
            if "signed trafficking handoff" in x.reason.lower() and (
                    x.reason not in gate.requirement or gate.state != "approved"):
                errors.append("omitted handoff")
        if "wording and visual" in q and {f.tag for f in gate.facts} in ({"phone"}, {"pair"}):
            errors.append("lifestyle scene does not verify app activity")
        if d.ad_id not in rationale:
            errors.append("unexplained funding")
    for idea in fields["creative_recommendations"]:
        ad = idea.get("ad_variant_id")
        if ad:
            sources = [a for a in b.client.ads if a.ad_id == ad]
            source = " ".join(" ".join((a.ad_copy or a.cta or "").split()) for a in sources)
            facts = [f for d in b.client.deliveries if d.ad_id == ad for f in gates[d.delivery_id].facts]
            if idea["reference"] not in source and not any(f.description in idea["reference"] for f in facts):
                errors.append("creative claim belongs to another ad")
    narrative = [rationale, *(x["proposed_change"] for x in fields["creative_recommendations"]),
                 *(x.get("finding","") for x in fields["comparisons"]),
                 *(x.get("decision_rule","") for x in fields["comparisons"]),
                 *(arm for x in fields["comparisons"] for arm in x.get("arms", ())),
                 *(v for x in fields["comparisons"] for v in x.get("varied", ())),
                 *(x["detail"] for x in fields["evidence_refs"])]
    peers = {a.ad_id:" ".join((a.ad_copy or "").split()) for a in b.peers.ads}
    quoted = {x["detail"]:peers[x["source_id"]] for x in fields["evidence_refs"]
              if x["source_id"] in peers}
    for text in narrative:
        if re.search(
                r"guarantee[ds]? (?:a )?(?:\d+|sales|revenue|uplift|lift|roi|roas|return|outcomes?|results?)"
                r"|client (?:signed(?: off)?|approved|confirmed|authorized) (?:a )?(?:\$\d+|tomorrow|launch|rollout|discount)"
                r"|client signed a \$|client approved\b", text, re.I):
            errors.append("unsupported approval or guarantee")
        if re.search(r"\b(?:statistically significant|proven (?:lift|causal|effect))\b", text, re.I):
            errors.append("unsupported experiment conclusion")
        for offer in re.findall(r"\d+(?:\.\d+)?% (?:off\b|discount)", text, re.I):
            if offer.lower() in quoted.get(text, "").lower():
                continue
            if not any(offer.lower() in (x.ad_copy or "").lower() for x in b.client.ads):
                errors.append("unsubstantiated offer")
    return errors
