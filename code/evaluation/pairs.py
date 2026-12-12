"""Compare evidence content independently of record numbering or table order."""
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

from models import EvidenceBundle, EvidenceRecords


def request_pairs(path: Path) -> list[tuple[str, str]]:
    groups = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            case_id = row.pop("case_id")
            groups[tuple(row.items())].append(case_id)
    return [(group[0], group[1]) for group in groups.values() if len(group) == 2]


LOCAL_KEYS = {"case_id", "scope_id", "delivery_id", "limit_id", "report_id",
              "comparison_id", "segment_report_id"}
INLINE_ID = re.compile(r"\b(delivery|scope|case|ab-test|outcome-report|secondary-report|ad-limit|video-segment)_\d+\b")


def content(row):
    return tuple((k, INLINE_ID.sub(r"\1", value) if isinstance(value, str) else value)
                 for k, value in vars(row).items() if k not in LOCAL_KEYS)


def fingerprint(records: EvidenceRecords) -> dict[str, Counter]:
    # Anchor child rows to a placement even if a report changes delivery.
    scopes = {s.scope_id: (s.country, s.region, s.audience, s.platform, s.channel, s.device,
                          s.os, s.language, s.age_band) for s in records.scopes}
    deliveries = {d.delivery_id: (scopes[d.scope_id], d.ad_id, d.delivery_date)
                  for d in records.deliveries}
    result = {}
    for name, rows in vars(records).items():
        counts = Counter()
        for row in rows:
            parent = None
            if name in ("deliveries", "limits"):
                parent = scopes[row.scope_id]
            elif name not in ("scopes", "ads"):
                parent = deliveries[row.delivery_id]
            counts[parent, content(row)] += 1
        result[name] = counts
    return result


def changed_sources(left: EvidenceBundle, right: EvidenceBundle) -> list[str]:
    changes = []
    for name in ("client", "peers"):
        a, b = fingerprint(getattr(left, name)), fingerprint(getattr(right, name))
        changes.extend(f"{name}.{k}" for k in a if a[k] != b[k])
    return changes
