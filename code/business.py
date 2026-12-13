"""Extract only from the filtered client's records. No model-generated prices or IDs."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re


@dataclass(frozen=True)
class Clause:
    source: str
    excerpt: str
    effective: date | None = None
    amount: Decimal | None = None
    members: tuple = ()
    membership_excerpt: str = ""


@dataclass(frozen=True)
class Rules:
    objective: str
    cutoff: date
    secondary: tuple
    eligible: tuple
    restrictions: tuple[Clause, ...]
    creative: tuple[Clause, ...]
    ceiling: Clause | None
    target: str | None
    issues: tuple[str, ...]


def plain(text):
    names = {"cost_per_outcome":"cost per qualifying outcome", "net_value":"net contribution",
             "max_confirmed_outcomes":"qualifying outcomes", "partial_window":"partial window"}
    return re.sub(r"\b[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)+\b", lambda m:names.get(m[0], m[0].replace("_"," ")), text)


def sentences(text):
    return re.split(r"(?<=[.?!])\s+", text.strip())


def revoked(text):
    return bool(re.search(
        r"\b(?:no placements? (?:are |is )?(?:authorized|permitted)|no longer (?:run|approved|authorized)"
        r"|(?:approval|clearance|authorization) (?:is |has been )?(?:revoked|withdrawn|rescinded)"
        r"|(?:do not|never|must not) (?:approve|authorize|fund|release|run)\b"
        r"|(?:suspend|cancel|freeze) (?:all |the )?(?:rollout|spend|booking))", text, re.I))


def creative_clauses(text):
    for part in sentences(text):
        if re.search(r"follow-up creative test|must commit|^count |^credit |^use the first ", part, re.I):
            continue
        if re.match(r"^(?:draft|hypothetical|optional|example only|superseded|previously\b|in a future test)", part, re.I):
            continue
        if re.search(r"\bnot a (?:placement|creative|rollout) (?:approval|requirement|gate)\b", part, re.I):
            continue
        if re.search(r"placement (?:approval|review)|signed storefront artwork clearance|check the address visible"
                     r"|decide what can go live today"
                     r"|(?:only|must|require\w*|condition\w*|contingent|gated|prohibit\w*|blocked|blocking|unless)\b.{0,60}"
                     r"(?:creative|artwork|rollout|footage|depict|show|display|visible|feature|contain|caption|launch|unit)"
                     r"|(?:creative|artwork|placement|rollout|sign.off|approval|release|delivery)\b.{0,50}"
                     r"(?:only if|conditional on|contingent on|gated on|must show|must use|requires|depends on|restricted to|prohibited unless|unless)", part, re.I):
            yield part


def shared(b):
    """Bind named members and dated USD amounts by clause, independently of label."""
    r = b.request
    clauses = sentences(r.question)
    groups = []
    amounts = []
    for part in clauses:
        ids = tuple(dict.fromkeys(re.findall(r"\bad_\d+\b", part)))
        if len(ids) >= 2 and re.search(r"together|joint|combined|across|shared|collective|aggregate|between|cumulative|total|overall|as a group", part, re.I):
            groups.append((ids, part))
        if "$" in part and re.search(r"effective|as of|in force|starting|from \d{4}-", part, re.I):
            amounts.append(part)
    if not groups and not re.search(r"\b(?:shared|joint|pooled|aggregate|combined|collective|cumulative|overall) (?:spend\w* )?(?:cap|ceiling|limit|maximum|allowance)\b", r.question, re.I):
        return None, ()
    failure = None, ("Unresolved shared cap or membership",)
    if len(groups) != 1 or not amounts:
        return failure
    members, source = groups[0]
    if re.search(r"\b(?:not|except|separate|excludes?)\b", source, re.I):
        return failure
    if not set(members) <= {x.ad_id for x in b.client.deliveries}:
        return failure
    if any("$" in part and part not in amounts and re.search(
            r"\b(?:ceiling|limit|cap|combined|together|aggregate|override)\b", part, re.I) for part in clauses):
        return failure
    history = []
    for part in amounts:
        dates = re.findall(r"\b\d{4}-\d\d-\d\d\b", part)
        dollars = re.findall(r"\$(\d+(?:\.\d{1,2})?)(?!\d|\.\d)", part)
        if (len(dates) != 1 or len(dollars) != 1 or
                re.search(r"\b(?:not|cancelled|indicative|proposed|draft|each|per ad)\b", part, re.I)):
            return failure
        try:
            day = date.fromisoformat(dates[0])
        except ValueError:
            return failure
        if day <= r.as_of:
            history.append(Clause(r.case_id, part, day, Decimal(dollars[0]), members, source))
    if not history:
        return failure
    latest = max(x.effective for x in history)
    current = [x for x in history if x.effective == latest]
    return (current[0], ()) if len({x.amount for x in current}) == 1 else failure


def requested_target(b):
    q = b.request.question.casefold()
    named = list(dict.fromkeys(re.findall(r"\bad_\d+\b", q)))
    lookup = {x.delivery_id:x.ad_id for x in b.client.deliveries}
    eligible = {s.scope_id for s in b.client.scopes if s.eligible}
    active = list(dict.fromkeys(d.ad_id for d in b.client.deliveries if d.scope_id in eligible))
    order = named or active
    ordinals = {"first": 0, "second": 1, "third": 2}
    ord_match = re.search(r"\b(first|second|third) (?:variant|ad|advertisement|version)\b", q)
    if ord_match:
        idx = ordinals[ord_match[1]]
        return order[idx] if len(order) > idx and order[idx] in lookup.values() else ""
    if re.search(r"\b(?:test|retest|trial|compare)\b[^.?!]{0,35}\b(?:challenger|existing treatment)\b", q):
        ids = {lookup.get(x.delivery_id) for x in b.client.comparisons
               if re.search(r"\b(?:treatment|challenger)\b", x.changed_element, re.I)
               and lookup.get(x.delivery_id) in active}
        if len(ids)==1:
            return ids.pop()
        controls = {lookup.get(x.delivery_id) for x in b.client.comparisons
                    if re.search(r"\b(?:incumbent|control)\b", x.changed_element, re.I)}
        others = set(active) - controls
        return others.pop() if not ids and len(controls)==len(others)==1 else ""
    if re.search(r"\b(?:test|retest|trial|compare)\b[^.?!]{0,35}\b(?:control|incumbent)\b", q):
        controls = {lookup.get(x.delivery_id) for x in b.client.comparisons
                    if re.search(r"\b(?:incumbent|control)\b", x.changed_element, re.I)
                    and lookup.get(x.delivery_id) in active}
        if len(controls) == 1:
            return controls.pop()
        return order[0] if order and order[0] in lookup.values() else ""
    if re.search(r"\bother (?:variant|ad|advertisement|version)\b", q):
        remaining = set(active) - set(named)
        return remaining.pop() if len(named)==len(remaining)==1 else ""
    return None


def rules(b, selected=()):
    r = b.request
    ceiling, issues = shared(b)
    restrictions = tuple(Clause(x.limit_id, x.reason, x.effective_on, x.max_spend_usd, (x.ad_id,))
                         for x in b.client.limits if x.limit_id in selected)
    creative = tuple(Clause(r.case_id, part) for part in creative_clauses(r.question))
    creative += tuple(x for x in restrictions if re.search(
        r"signed trafficking handoff|cross-check this unit|only cleared render", x.excerpt, re.I))
    if revoked(r.question) or any(revoked(x.excerpt) for x in restrictions):
        issues += ("Obtain fresh authorization after the conflicting instruction",)
    return Rules(r.objective, r.as_of, (r.secondary_metric, r.secondary_operator, r.secondary_limit_pct),
                 tuple(x.scope_id for x in b.client.scopes if x.eligible),
                 restrictions, creative, ceiling, requested_target(b), issues)
