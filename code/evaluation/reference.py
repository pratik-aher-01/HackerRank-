"""Offline worked-plan checks. No production code reads reference plans."""
import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from models import EvidenceBundle, EvidenceReference

HEADER = ("case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale")
STATUSES = {"pending", "unavailable", "confirmed", "projected", "partial_window"}
Placement = tuple[str, str]  # scope_id, ad_variant_id


@dataclass
class PlanFacts:
    """Order-independent facts for subsequent comparisons. No accuracy score."""
    allocations: dict[Placement, Decimal]
    unallocated: Decimal
    metrics: dict[Placement, dict]
    references: tuple[EvidenceReference, ...]
    comparisons: list[dict]
    creatives: list[dict]
    rationale: str

    def decision_facts(self) -> dict:
        """Compare placements, metric meaning and citations without comparing prose."""
        return {
            "placements": frozenset(self.allocations),
            "metrics": {(key, label): tuple(item[label][k] for k in ("name", "unit", "status"))
                        for key, item in self.metrics.items() for label in ("primary", "secondary")},
            "limit_checks": {key: item["secondary"]["meets_limit"]
                             for key, item in self.metrics.items()},
            "sources": frozenset(x.source_id for x in self.references),
            "comparisons": frozenset((x["status"], x["comparison_id"]) for x in self.comparisons),
        }

    def amounts(self) -> dict:
        """Expose typed numbers by placement. A missing metric stays distinct from zero."""
        result = {("balance",): self.unallocated}
        result.update({("allocation", *key): value for key, value in self.allocations.items()})
        for key, item in self.metrics.items():
            for label in ("primary", "secondary"):
                value = item[label]["value"]
                result[label, *key] = None if value is None else number(value)
        return result


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    require(type(value) in (int, Decimal), "Expected JSON number")
    result = Decimal(value)
    require(result.is_finite(), "Non-finite number")
    return result


def array(text):
    def invalid(value):
        raise ValueError(f"Invalid JSON constant {value}")

    result = json.loads(text, parse_float=Decimal, parse_constant=invalid)
    require(isinstance(result, list) and all(isinstance(x, dict) for x in result),
            "Expected a JSON array of objects")
    return result


def placement(item, valid):
    require(isinstance(item["scope"], dict), "Missing scope")
    key = item["scope"]["scope_id"], item["ad_variant_id"]
    require(key in valid, f"Unknown client placement {key}")
    return key


def validate_row(row: dict, bundle: EvidenceBundle) -> PlanFacts:
    request, records = bundle.request, bundle.client
    require(row["case_id"] == request.case_id, "Wrong case")
    require(row["rationale"].strip(), "Empty rationale")
    data = {k: array(row[k]) for k in HEADER if k.endswith("_json")}
    scopes = {s.scope_id: s for s in records.scopes}
    placements = {(d.scope_id, d.ad_id) for d in records.deliveries}
    allocations = {}
    totals = defaultdict(Decimal)
    for item in data["allocations_json"]:
        key = placement(item, placements)
        require(key not in allocations, "Duplicate allocation")
        scope = scopes[key[0]]
        require(scope.eligible is True, "Ineligible allocation")
        amount = number(item["allocation_usd"])
        require(amount > 0, "Nonpositive allocation")
        allocations[key] = amount
        totals[key[0]] += amount
        require(scope.max_spend_usd is None or totals[key[0]] <= scope.max_spend_usd,
                "Scope cap exceeded")
        limits = [x for x in records.limits if (x.scope_id, x.ad_id) == key]
        # Competing versions need reconciliation. Worked examples have at most one.
        if len(limits) == 1:
            cap = limits[0].max_spend_usd
            require(limits[0].remaining_capacity != 0 and (cap is None or amount <= cap),
                    "Ad capacity or cap exceeded")
    balance = Decimal(row["unallocated_budget_usd"])
    require(balance.is_finite() and balance >= 0 and
            balance + sum(allocations.values()) == request.budget_usd, "Budget mismatch")

    metrics = {}
    for item in data["decision_metrics_json"]:
        key = placement(item, placements)
        require(key not in metrics, "Duplicate placement metric")
        metrics[key] = item
        for label, expected in (("primary", request.objective), ("secondary", request.secondary_metric)):
            m = item[label]
            require(m["name"] == expected and m["status"] in STATUSES and m["unit"],
                    f"Invalid {label} metric")
            if m["value"] is not None:
                number(m["value"])
        secondary = item["secondary"]
        require(secondary["operator"] == request.secondary_operator and
                number(secondary["limit"]) == request.secondary_limit_pct and
                type(secondary["meets_limit"]) in (bool, type(None)), "Invalid secondary rule")
    require(allocations.keys() <= metrics.keys(), "Funded placement lacks metrics")

    known = bundle.source_ids()
    references = []
    for item in data["evidence_refs_json"]:
        ref = EvidenceReference(item["source_id"], item["detail"])
        require(ref.source_id in known and isinstance(ref.detail, str) and ref.detail.strip(),
                f"Unknown or empty citation {ref.source_id}")
        references.append(ref)
    require(references, "No evidence references")
    require(len(set(references)) == len(references), "Duplicate source reference")
    for item in data["creative_recommendations_json"]:
        require(item["ad_variant_id"] is None or item["ad_variant_id"] in {a.ad_id for a in records.ads},
                "Unknown creative")
        require(item["element"] and item["proposed_change"], "Empty creative recommendation")
        if "source_id" in item:
            require(item["source_id"] in known, "Unknown creative citation")
    for item in data["comparisons_json"]:
        for name in ("arms", "varied", "held_fixed"):
            require(isinstance(item[name], list) and item[name] and
                    all(isinstance(x, str) and x.strip() for x in item[name]), f"Invalid {name}")
        require(len(set(item["arms"])) >= 2, "Missing comparison arms")
        if item["status"] == "analyzed":
            arms = {x.arm_id for x in records.comparisons if x.comparison_id == item["comparison_id"]}
            require(arms == set(item["arms"]) and item["finding"], "Invalid recorded comparison")
        else:
            require(item["status"] == "proposed" and item["comparison_id"] is None
                    and item["decision_rule"], "Invalid proposed test")
    return PlanFacts(allocations, balance, metrics, tuple(references), data["comparisons_json"],
                     data["creative_recommendations_json"], row["rationale"])


def read_plans(path: Path, bundles: dict[str, EvidenceBundle]) -> dict[str, PlanFacts]:
    plans = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        require(reader.fieldnames == list(HEADER), "Unexpected output header")
        for row in reader:
            case_id = row["case_id"]
            require(case_id in bundles and case_id not in plans, f"Unknown or duplicate case {case_id}")
            require(None not in row and None not in row.values(), f"Malformed CSV row {case_id}")
            try:
                plans[case_id] = validate_row(row, bundles[case_id])
            except (ValueError, TypeError, KeyError, InvalidOperation) as exc:
                raise ValueError(f"{case_id}: {exc}") from exc
    require(plans.keys() == bundles.keys(), f"Missing cases {sorted(bundles.keys() - plans.keys())}")
    return plans


def load_references(root: Path, samples: dict[str, EvidenceBundle]) -> dict[str, PlanFacts]:
    with (root / "output.csv").open(encoding="utf-8-sig", newline="") as f:
        require(list(csv.reader(f)) == [list(HEADER)], "Invalid template")
    guide = (root / "output_json.md").read_text(encoding="utf-8")
    for name in HEADER:
        if name.endswith("_json"):
            require(f"## {name}" in guide, f"Missing field guide section {name}")
    return read_plans(root / "sample_output.csv", samples)
