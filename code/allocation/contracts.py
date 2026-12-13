"""Translate explicit booking terms into ordinary all-or-nothing options."""
import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from business import revoked, rules
from models import EvidenceBundle

Key = tuple[str, str]  # scope, ad


@dataclass(frozen=True)
class Line:
    key: Key
    amount: Decimal
    outcomes: int
    adverse: int
    reviewed: int


@dataclass(frozen=True)
class Option:
    name: str
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Contract:
    kind: str = "divisible"
    options: tuple[Option, ...] = ()
    market_limit: Decimal | None = None
    review: str = ""


def passes(rate: Fraction, operator: str, limit: Decimal) -> bool:
    return rate <= limit if operator == "<=" else rate >= limit


def _package(b: EvidenceBundle) -> Contract:
    """Read a signed two-market quote. The solver has no knowledge of the prose."""
    r = b.request
    text = r.question
    markets = {s.region: s.scope_id for s in b.client.scopes if s.eligible}
    singles = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (.+?) for (\d+) qualifying orders from "
        r"(\d+) installs with (\d+) expected uninstalls?", text)
    parts = re.search(
        r"bundle: spend \$(\d+) on (.+?) (ad_\d+) for (\d+) qualifying orders and "
        r"\$(\d+) on (.+?) (ad_\d+) for (\d+)\.", text)
    audit = re.search(
        r"bundle projects (\d+) uninstalls? from (\d+) (.+?) installs and "
        r"(\d+) from (\d+) (.+?) installs\.", text)
    global_rate = re.search(r"Apply the (\d+(?:\.\d+)?)% secondary limit to the rollout", text)
    local = re.search(r"(\d+(?:\.\d+)?)% uninstall cap in every funded market", text)
    if (len(singles) != 2 or not parts or not audit or not global_rate
            or Decimal(global_rate[1]) != r.secondary_limit_pct
            or r.objective != "max_confirmed_outcomes" or r.secondary_operator != "<="
            or "combined projected" not in text or "overlaps both standalone buys" not in text
            or not (local or "account-wide" in text)):
        raise ValueError("Incomplete price or rate rules")
    lines = [Line((markets[market], ad), Decimal(price), int(n), int(bad), int(total))
             for price, ad, market, n, total, bad in singles]
    counts = {audit[i + 2]: (int(audit[i]), int(audit[i + 1])) for i in (1, 4)}
    package = tuple(Line((markets[parts[i+1]], parts[i+2]), Decimal(parts[i]),
                         int(parts[i+3]), *counts[parts[i+1]]) for i in (1, 5))
    valid = {(d.scope_id, d.ad_id) for d in b.client.deliveries}
    keys = {x.key for x in lines}
    if (keys != {x.key for x in package} or len(counts) != 2 or len(keys) != 2
            or not keys <= valid or any(x.amount <= 0 or not x.reviewed or x.adverse > x.reviewed
                                      for x in (*lines, *package))):
        raise ValueError("Inconsistent forecast lines")
    options = tuple(Option("standalone " + line.key[0], (line,)) for line in lines)
    return Contract("combined", options + (Option("bundle", package),),
                    Decimal(local[1]) if local else None)


def contract(b: EvidenceBundle, *, semantic=None) -> Contract:
    text = b.request.question.lower()
    if revoked(text):
        return Contract(review="Resolve contradictory authorization before releasing funds")
    if semantic is not None and semantic.status in ("unresolved", "contradictory"):
        return Contract(review=f"Resolve {semantic.status} semantic restriction before releasing funds")
    if "fixed booking options" in text or "combined projected" in text:
        try:
            return _package(b)
        except (ValueError, KeyError):
            return Contract(review="Confirm indivisible package prices, overlap and review populations")
    if ("no partial blocks" in text or "full-budget alternatives" in text or
            any(l.reason.lower().startswith(("signed indivisible booking", "signed account finance"))
                for l in b.client.limits)):
        return Contract("exclusive")
    if "one more" in text and "block" in text and b.request.objective == "net_value":
        return Contract("full_budget")
    # These conditions refer to the actual artwork/footage in the booked unit.
    # An attractive historical result cannot establish production clearance.
    policy = semantic.rules if semantic is not None else rules(b, {x.limit_id for x in b.client.limits})
    if policy.creative:
        return Contract(review="Verify the served creative against the current placement approval")
    return Contract()
