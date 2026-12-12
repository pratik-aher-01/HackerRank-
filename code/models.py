"""Immutable source records. A bundle contains only records visible at the cutoff."""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

Status = Literal["pending", "unavailable", "confirmed"]


@dataclass(frozen=True)
class MarketingRequest:
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"]
    success_event: str
    outcome_value_usd: Decimal | None
    incentive_cost_usd: Decimal | None
    secondary_metric: str
    secondary_operator: Literal["<=", ">="]
    secondary_limit_pct: Decimal


@dataclass(frozen=True)
class CampaignBrief:
    campaign_id: str
    title: str
    description: str
    primary_metric: str
    qualifying_outcome: str
    total_budget_usd: Decimal
    testing_allowance_usd: Decimal
    decision_deadline: str  # Relative language and exceptions in the brief
    source_path: str
    markdown: str


@dataclass(frozen=True)
class CaseScope:
    scope_id: str
    case_id: str | None
    country: str
    region: str | None
    audience: str
    platform: str
    channel: str
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    eligible: bool | None
    max_spend_usd: Decimal | None

    @property
    def eligibility_reason(self) -> str:
        if self.eligible is None:
            return "Peer benchmark only"
        if not self.eligible:
            return "Source marks scope ineligible (eligible=0)"
        if self.max_spend_usd == 0:
            return "Eligible scope with zero spend cap"
        return "Source marks scope eligible (eligible=1)"


@dataclass(frozen=True)
class Advertisement:
    ad_id: str
    campaign_id: str
    ad_copy: str | None
    cta: str | None
    media_path: str
    ad_source: Literal["campaign", "peer"]
    brand: str

    @property
    def media_paths(self) -> tuple[str, ...]:
        return tuple(s.strip() for s in self.media_path.splitlines() if s.strip())


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    scope_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: int | None
    video_starts: int | None
    spend_usd: Decimal
    ad_id: str


def count_status(value: int | None, settles_on: date | None) -> Status:
    # A settlement estimate alone can never supply a measurement.
    if value is None:
        return "pending" if settles_on is not None else "unavailable"
    return "confirmed"


@dataclass(frozen=True)
class OutcomeReport:
    report_id: str
    delivery_id: str
    event: str
    stage: Literal["funnel", "outcome"]
    count: int | None
    reported_on: date
    settles_on: date | None
    measurement_definition: str | None

    @property
    def status(self) -> Status:
        return count_status(self.count, self.settles_on)


@dataclass(frozen=True)
class SecondaryReport:
    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None
    denominator: int | None
    window_days: int
    reported_on: date
    settles_on: date | None

    @property
    def status(self) -> Status:
        if self.denominator == 0:
            return "unavailable"
        if self.denominator is None and self.settles_on is None:
            return "unavailable"
        return count_status(self.numerator, self.settles_on)


@dataclass(frozen=True)
class AdLimit:
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Decimal | None
    remaining_capacity: int | None
    effective_on: date
    reported_on: date
    reason: str


@dataclass(frozen=True)
class ABComparison:
    """A single delivery assignment. Multiple deliveries can form one arm."""
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


@dataclass(frozen=True)
class VideoSegment:
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: date


@dataclass(frozen=True)
class EvidenceReference:
    source_id: str
    detail: str


@dataclass(frozen=True)
class EvidenceRecords:
    scopes: tuple[CaseScope, ...]
    ads: tuple[Advertisement, ...]
    deliveries: tuple[Delivery, ...]
    outcomes: tuple[OutcomeReport, ...]
    secondary: tuple[SecondaryReport, ...]
    limits: tuple[AdLimit, ...]
    comparisons: tuple[ABComparison, ...]
    segments: tuple[VideoSegment, ...]

    def source_ids(self) -> set[str]:
        return {
            *(s.scope_id for s in self.scopes),
            *(a.ad_id for a in self.ads),
            *(d.delivery_id for d in self.deliveries),
            *(r.report_id for r in self.outcomes + self.secondary),
            *(limit.limit_id for limit in self.limits),
            *(c.comparison_id for c in self.comparisons),
            *(v.segment_report_id for v in self.segments),
        }


@dataclass(frozen=True)
class EvidenceBundle:
    request: MarketingRequest
    brief: CampaignBrief
    client: EvidenceRecords
    peers: EvidenceRecords

    def source_ids(self) -> set[str]:
        return {self.request.case_id, self.brief.campaign_id} | (
            self.client.source_ids() | self.peers.source_ids()
        )

    def as_dict(self) -> dict:
        result = asdict(self)
        for name in ("client", "peers"):
            records = getattr(self, name)
            for field, prop in (("scopes", "eligibility_reason"), ("ads", "media_paths"),
                                ("outcomes", "status"), ("secondary", "status")):
                for item, row in zip(result[name][field], getattr(records, field)):
                    item[prop] = getattr(row, prop)
        return result
