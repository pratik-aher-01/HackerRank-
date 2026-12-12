"""Project raw archive reads into a decision bundle and a separate audit trail."""
from dataclasses import dataclass, field
from datetime import date

from models import (
    ABComparison, AdLimit, Delivery, EvidenceBundle, EvidenceRecords, MarketingRequest,
    OutcomeReport, SecondaryReport, VideoSegment,
)
from .archive import Archive

DatedRecord = Delivery | OutcomeReport | SecondaryReport | AdLimit | ABComparison | VideoSegment


def exclusion_reasons(row: DatedRecord, cutoff: date) -> list[str]:
    reasons = []
    if isinstance(row, Delivery):
        if row.delivery_date > cutoff:
            reasons.append("future_delivery")
    elif row.reported_on > cutoff:
        reasons.append("future_publication")
    if isinstance(row, AdLimit) and row.effective_on > cutoff:
        reasons.append("not_yet_effective")
    return reasons


def record_key(row: DatedRecord) -> str:
    if isinstance(row, Delivery):
        return row.delivery_id
    if isinstance(row, AdLimit):
        return row.limit_id
    if isinstance(row, ABComparison):
        return f"{row.comparison_id}/{row.arm_id}/{row.delivery_id}"
    if isinstance(row, VideoSegment):
        return row.segment_report_id
    return row.report_id


@dataclass
class RetrievalTrace:
    case_id: str
    as_of: date
    decision_deadline: date
    calls: list[dict] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)
    missing: list[dict] = field(default_factory=list)

    def log(self, tool: str, key: str, ids: list[str]):
        self.calls.append({"tool": tool, "input": key, "considered": ids})

    def select(self, tool, key, rows, allowed_deliveries=None):
        self.log(tool, key, [record_key(row) for row in rows])
        visible = []
        for row in rows:
            reasons = exclusion_reasons(row, self.as_of)
            if allowed_deliveries is not None and row.delivery_id not in allowed_deliveries:
                reasons.append("delivery_not_visible")
            if reasons:
                dates = {k: v for k, v in vars(row).items()
                         if k in ("delivery_date", "reported_on", "effective_on")}
                self.excluded.append(dict(tool=tool, source_id=record_key(row),
                                          reasons=reasons, **dates))
            else:
                visible.append(row)
                if isinstance(row, (OutcomeReport, SecondaryReport)) and row.status != "confirmed":
                    self.missing.append(dict(source_id=row.report_id, status=row.status,
                                             settles_on=row.settles_on))
        return tuple(visible)


def _records(archive: Archive, request: MarketingRequest, trace: RetrievalTrace,
             *, peer: bool) -> EvidenceRecords:
    key = request.case_id
    if peer:
        deliveries = trace.select("get_peer_deliveries", key, archive.get_peer_deliveries(request))
        scopes = tuple(archive.get_peer_scope(s) for s in sorted({d.scope_id for d in deliveries}))
        for scope in scopes:
            trace.log("get_peer_scope", scope.scope_id, [scope.scope_id])
        limits = comparisons = ()
    else:
        scopes = archive.get_scopes(key)
        trace.log("get_scopes", key, [s.scope_id for s in scopes])
        if not scopes:
            raise ValueError(f"No scopes for {key}")
        deliveries = tuple(d for s in scopes for d in trace.select(
            "get_deliveries", s.scope_id, archive.get_deliveries(s.scope_id)))
        limits = tuple(limit for s in scopes for limit in trace.select(
            "get_ad_limits", s.scope_id, archive.get_ad_limits(s.scope_id)))
        comparisons = trace.select("get_ab_comparisons", key, archive.get_ab_comparisons(key),
                                   {d.delivery_id for d in deliveries})

    scope_ids = {s.scope_id for s in scopes}
    if any(s.case_id != (None if peer else key) for s in scopes):
        raise ValueError(f"Scope ownership mismatch for {key}")
    for s in scopes:
        if not any(d.scope_id == s.scope_id for d in deliveries):
            trace.missing.append(dict(source_id=s.scope_id, status="no_visible_delivery"))

    ads = []
    for ad_id in sorted({d.ad_id for d in deliveries} | {limit.ad_id for limit in limits}):
        ad = archive.get_ad_details(ad_id)
        trace.log("get_ad_details", ad_id, [ad.ad_id])
        if ad.campaign_id != request.campaign_id or ad.ad_source != ("peer" if peer else "campaign"):
            raise ValueError(f"Unexpected ad {ad_id} in {key}")
        ads.append(ad)
        for name in ("ad_copy", "cta"):
            if getattr(ad, name) is None:
                trace.missing.append(dict(source_id=ad_id, status=f"missing_{name}"))

    outcomes, secondary, segments = [], [], []
    for d in deliveries:
        if d.scope_id not in scope_ids:
            raise ValueError(f"Unexpected delivery {d.delivery_id} in {key}")
        did = d.delivery_id
        o = trace.select("get_outcome_reports", did, archive.get_outcome_reports(did))
        s = trace.select("get_secondary_reports", did, archive.get_secondary_reports(did))
        v = trace.select("get_video_metrics", did, archive.get_video_metrics(did))
        if not any(r.stage == "outcome" and (peer or r.event == request.success_event) for r in o):
            trace.missing.append(dict(source_id=did, status="no_visible_outcome"))
        if not any(peer or r.metric == request.secondary_metric for r in s):
            trace.missing.append(dict(source_id=did, status="no_visible_secondary"))
        outcomes.extend(o)
        secondary.extend(s)
        segments.extend(v)

    return EvidenceRecords(scopes, tuple(ads), deliveries, tuple(outcomes), tuple(secondary),
                           limits, comparisons, tuple(segments))


def retrieve_with_trace(archive: Archive, case_id: str) -> tuple[EvidenceBundle, RetrievalTrace]:
    request = archive.get_request(case_id)
    trace = RetrievalTrace(case_id, request.as_of, request.decision_deadline)
    trace.log("get_request", case_id, [request.case_id])
    brief = archive.get_campaign_brief(request.campaign_id)
    trace.log("get_campaign_brief", request.campaign_id, [brief.campaign_id])
    client = _records(archive, request, trace, peer=False)
    peers = _records(archive, request, trace, peer=True)
    return EvidenceBundle(request, brief, client, peers), trace


def build_evidence_bundle(archive: Archive, case_id: str) -> EvidenceBundle:
    """Decision-facing entry point. No excluded records or diagnostic metadata."""
    return retrieve_with_trace(archive, case_id)[0]
