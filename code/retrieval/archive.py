"""Raw source access for retrieval and audit only. Reports here can be future-dated."""
import csv
import re
import sqlite3
from dataclasses import fields
from datetime import date
from decimal import Decimal
from pathlib import Path

from models import (
    ABComparison, AdLimit, Advertisement, CampaignBrief, CaseScope, Delivery,
    MarketingRequest, OutcomeReport, SecondaryReport, VideoSegment,
)

DATASET = Path(__file__).resolve().parents[2] / "dataset"
TABLES = ("ads", "case_scopes", "delivery_report", "outcome_reports",
          "secondary_reports", "ad_limits", "ab_tests", "video_segment_metrics")


def read_requests(path: Path) -> dict[str, MarketingRequest]:
    requests = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if reader.fieldnames != [field.name for field in fields(MarketingRequest)]:
            raise ValueError(f"Unexpected request header in {path.name}")
        for row in reader:
            key = row["case_id"]
            if not key or key in requests or None in row or None in row.values():
                raise ValueError(f"Duplicate or invalid request in {path.name} at {reader.line_num}")
            for name in ("as_of", "decision_deadline"):
                row[name] = date.fromisoformat(row[name])
            for name in ("budget_usd", "secondary_limit_pct"):
                row[name] = Decimal(row[name])
            for name in ("outcome_value_usd", "incentive_cost_usd"):
                row[name] = Decimal(row[name]) if row[name] else None
            if row["secondary_operator"] not in ("<=", ">="):
                raise ValueError(f"Invalid secondary operator for {key}")
            requests[key] = MarketingRequest(**row)
    return requests


def parse_brief(path: Path) -> CampaignBrief:
    text = path.read_text(encoding="utf-8")
    items = dict(re.findall(r"^- \*\*(.+?)\*\* (.+)$", text, re.M))

    def amount(key: str) -> Decimal:
        match = re.search(r"USD ([0-9,]+(?:\.\d+)?)", items[key])
        if not match:
            raise ValueError(f"Missing {key} in {path.name}")
        return Decimal(match[1].replace(",", ""))

    return CampaignBrief(
        items["Campaign ID"].strip("`"), text.splitlines()[0].removeprefix("# "),
        text.split("## What the campaign is about", 1)[1].split("##", 1)[0].strip(),
        items["Primary metric"], items["Qualifying outcome"], amount("Total budget"),
        amount("Testing allowance"), items["Decision deadline"],
        path.relative_to(path.parent.parent).as_posix(), text,
    )


def _record(model, row: sqlite3.Row):
    values = dict(row)
    for name, value in values.items():
        if value is None:
            continue
        if name in ("delivery_date", "reported_on", "effective_on", "settles_on"):
            values[name] = date.fromisoformat(value)
        elif name.endswith("_usd"):
            values[name] = Decimal(str(value))
        elif name == "eligible":
            values[name] = bool(value)
    return model(**values)


class Archive:
    """Open once per run. Only immutable shared briefs and the small ad catalog are cached."""

    def __init__(self, root: Path = DATASET):
        self.root = Path(root).resolve()
        self.scored = read_requests(self.root / "marketing_requests.csv")
        self.samples = read_requests(self.root / "sample_marketing_requests.csv")
        if self.scored.keys() & self.samples.keys():
            raise ValueError("Overlapping scored and sample IDs")
        self._briefs = {}
        for path in sorted((self.root / "campaign_briefs").glob("*.md")):
            brief = parse_brief(path)
            if brief.campaign_id in self._briefs:
                raise ValueError(f"Duplicate brief {brief.campaign_id}")
            self._briefs[brief.campaign_id] = brief

        self._db = sqlite3.connect(":memory:", uri=True)
        self._db.row_factory = sqlite3.Row
        try:
            for table in TABLES:
                uri = (self.root / f"{table}.sqlite").as_uri() + "?mode=ro&immutable=1"
                self._db.execute("ATTACH DATABASE ? AS ?", (uri, table))
            self._db.execute("PRAGMA query_only=ON")
            self._ads = {a.ad_id: a for a in self._rows(Advertisement, "SELECT * FROM ads ORDER BY ad_id")}
        except Exception:
            self._db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._db.close()

    def _rows(self, model, sql, *params):
        return tuple(_record(model, r) for r in self._db.execute(sql, params))

    def get_request(self, case_id: str) -> MarketingRequest:
        if case_id in self.scored:
            return self.scored[case_id]
        return self.samples[case_id]

    def get_campaign_brief(self, campaign_id: str) -> CampaignBrief:
        return self._briefs[campaign_id]

    def get_scopes(self, case_id: str) -> tuple[CaseScope, ...]:
        self.get_request(case_id)
        return self._rows(CaseScope, "SELECT * FROM case_scopes WHERE case_id=? ORDER BY scope_id", case_id)

    def get_deliveries(self, scope_id: str) -> tuple[Delivery, ...]:
        return self._rows(Delivery, "SELECT * FROM delivery_report WHERE scope_id=? ORDER BY delivery_id", scope_id)

    def get_ad_details(self, ad_id: str) -> Advertisement:
        return self._ads[ad_id]

    def get_outcome_reports(self, delivery_id: str) -> tuple[OutcomeReport, ...]:
        return self._rows(OutcomeReport, """
            SELECT * FROM outcome_reports WHERE delivery_id=? ORDER BY reported_on, report_id
        """, delivery_id)

    def get_secondary_reports(self, delivery_id: str) -> tuple[SecondaryReport, ...]:
        return self._rows(SecondaryReport, """
            SELECT * FROM secondary_reports WHERE delivery_id=? ORDER BY reported_on, report_id
        """, delivery_id)

    def get_ad_limits(self, scope_id: str) -> tuple[AdLimit, ...]:
        return self._rows(AdLimit, """
            SELECT * FROM ad_limits WHERE scope_id=? ORDER BY reported_on, limit_id
        """, scope_id)

    def get_ab_comparisons(self, case_id: str) -> tuple[ABComparison, ...]:
        return self._rows(ABComparison, """
            SELECT t.* FROM ab_tests t JOIN delivery_report d USING(delivery_id)
            JOIN case_scopes s USING(scope_id) WHERE s.case_id=?
            ORDER BY comparison_id, arm_id, delivery_id
        """, case_id)

    def get_video_metrics(self, delivery_id: str) -> tuple[VideoSegment, ...]:
        return self._rows(VideoSegment, """
            SELECT * FROM video_segment_metrics WHERE delivery_id=?
            ORDER BY segment_start_ms, segment_report_id
        """, delivery_id)

    def get_peer_deliveries(self, request: MarketingRequest) -> tuple[Delivery, ...]:
        """An explicit extract takes precedence over broader, named-brand discovery."""
        named = set(re.findall(r"\bdelivery_\d+\b", request.question))
        peers = self._rows(Delivery, """
            SELECT d.* FROM delivery_report d JOIN ads a USING(ad_id)
            JOIN case_scopes s USING(scope_id)
            WHERE a.campaign_id=? AND a.ad_source='peer' AND s.case_id IS NULL
            ORDER BY delivery_id
        """, request.campaign_id)
        if named:
            return tuple(d for d in peers if d.delivery_id in named)
        return tuple(d for d in peers if self._ads[d.ad_id].brand.casefold() in request.question.casefold())

    def peer_creatives(self, request):
        """Catalog only. Do not widen a named performance extract."""
        rows = self._db.execute("""
            SELECT DISTINCT a.ad_id FROM ads a JOIN delivery_report d USING(ad_id)
            JOIN case_scopes s USING(scope_id)
            WHERE a.ad_source='peer' AND a.campaign_id=? AND s.case_id IS NULL
              AND d.delivery_date<=? ORDER BY a.ad_id
        """, (request.campaign_id, request.as_of.isoformat()))
        return tuple(self._ads[k] for k, in rows if self._ads[k].brand.casefold() in request.question.casefold())

    def get_peer_scope(self, scope_id: str) -> CaseScope:
        scope, = self._rows(CaseScope, """
            SELECT * FROM case_scopes WHERE scope_id=? AND case_id IS NULL
        """, scope_id)
        return scope
