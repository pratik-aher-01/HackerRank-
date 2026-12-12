"""Select one observation per delivery without adding replacement snapshots."""
from dataclasses import dataclass, field

from models import AdLimit, Delivery, EvidenceBundle, OutcomeReport, SecondaryReport
from .terms import Terms


@dataclass
class Selection:
    row: OutcomeReport | SecondaryReport | AdLimit | None = None
    reason: str = ""
    rejected: dict[str, str] = field(default_factory=dict)
    unresolved: bool = False
    corroborating: tuple[str, ...] = ()


def identifier(row):
    return row.limit_id if isinstance(row, AdLimit) else row.report_id


def conflict(result, rows, reason):
    result.unresolved = True
    result.reason = reason
    result.rejected.update({identifier(x): reason for x in rows})
    return result


def pick(result, rows, chosen, reason, rejection):
    result.row = chosen
    result.reason = reason
    result.rejected.update({identifier(x): rejection for x in rows if x != chosen})
    return result


def choose_outcome(b: EvidenceBundle, d: Delivery, terms: Terms) -> Selection:
    result = Selection(reason="No qualifying observation in the visible cohort")
    candidates = []
    for row in b.client.outcomes:
        if row.delivery_id != d.delivery_id:
            continue
        text = (row.measurement_definition or "").casefold()
        if row.stage != "outcome" or row.event != b.request.success_event:
            result.rejected[row.report_id] = "Funnel stage or different qualifying event"
        elif any(word in text for word in ("operational dashboard", "provisional", "preview only")):
            result.rejected[row.report_id] = "Operational or provisional measurement"
        elif terms.required_definition and terms.required_definition not in text:
            result.rejected[row.report_id] = "Does not match the required measurement definition"
        else:
            candidates.append(row)
    if not candidates:
        return result
    # A signed review or explicit final replaces ordinary snapshots. Multiple
    # unrelated definitions with equal authority require human interpretation.
    authoritative = [x for x in candidates if (x.measurement_definition or "").lower()
                     .startswith(("signed ", "final "))]
    pool = authoritative or candidates
    definitions = {(x.measurement_definition or "").lower().split("signed review replacing")[0].strip()
                   for x in pool}
    winner = max(pool, key=lambda x: x.reported_on)
    replacement = "replacing the cumulative snapshot" in (winner.measurement_definition or "").lower()
    if len(definitions) > 1 and not replacement:
        return conflict(result, candidates, "Conflicting qualifying definitions without clear replacement")
    if sum(x.reported_on == winner.reported_on for x in pool) > 1:
        return conflict(result, candidates, "Conflicting snapshots on the same date")
    reason = ("Signed or final reconciliation of the requested event" if authoritative
              else "Matching event and delivery under the same definition")
    return pick(result, candidates, winner, reason, "Superseded snapshot or lower authority")


def choose_secondary(b: EvidenceBundle, d: Delivery, terms: Terms) -> Selection:
    result = Selection(reason="No visible report for the requested secondary metric")
    rows = []
    for row in b.client.secondary:
        if row.delivery_id != d.delivery_id:
            continue
        if row.metric != b.request.secondary_metric:
            result.rejected[row.report_id] = "Different metric or audit population"
        else:
            rows.append(row)
    if not rows:
        return result
    pool = rows
    if terms.secondary_days is not None:
        pool = [s for s in rows if s.window_days == terms.secondary_days]
        if not pool:
            if all(s.window_days < terms.secondary_days for s in rows):
                pool = rows
            else:
                return conflict(result, rows, "Incompatible review window")
    if len({s.window_days for s in pool}) > 1:
        return conflict(result, rows, "Conflicting review windows")
    latest = max(pool, key=lambda s: s.reported_on)
    if sum(s.reported_on == latest.reported_on for s in pool) > 1:
        return conflict(result, rows, "Conflicting snapshots on the same date")
    return pick(result, rows, latest, "Latest matching review for this delivery and window",
                "Earlier review or different window, not an additional cohort")


def choose_limit(b: EvidenceBundle, d: Delivery) -> Selection:
    result = Selection(reason="No visible placement-specific restriction")
    rows = [x for x in b.client.limits if (x.scope_id, x.ad_id) == (d.scope_id, d.ad_id)]
    if not rows:
        return result
    current = [x for x in rows if not any(w in x.reason.lower() for w in
               ("provisional", "preliminary", "unsigned", "working draft", "superseded by"))]
    if not current:
        return conflict(result, rows, "Only provisional restrictions are available")
    # Another variant can explicitly confirm the same placement sign-off.
    # Match the text and dates, never copy another variant's monetary limit.
    prefix = "cross-check this unit against the same placement sign-off. "
    def confirms(x, other):
        if (x.scope_id, x.reported_on, x.effective_on) != (
                other.scope_id, other.reported_on, other.effective_on) or x.ad_id == other.ad_id:
            return False
        left, right = x.reason.lower(), other.reason.lower()
        return left == prefix + right or right == prefix + left

    confirmed = {x: tuple(y.limit_id for y in b.client.limits if confirms(x, y)) for x in current}
    # Explicit updated or signed approvals outrank earlier proposals.
    strong = [x for x in current if x.reason.lower().startswith(
        ("signed ", "current signed", "updated operations", "approved ")) or confirmed[x]]
    pool = strong or current
    chosen = max(pool, key=lambda x: (x.effective_on, x.reported_on))
    if sum((x.effective_on, x.reported_on) == (chosen.effective_on, chosen.reported_on)
           for x in pool) > 1:
        return conflict(result, rows, "Conflicting approvals with equal precedence")
    if len(pool) > 1 and not strong:
        return conflict(result, rows, "Competing restrictions require interpretation")
    result.corroborating = confirmed[chosen]
    return pick(result, rows, chosen, "Applicable approval for this scope and ad",
                "Superseded or provisional approval")
