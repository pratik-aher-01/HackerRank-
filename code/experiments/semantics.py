"""Replaceable interpretation of the design notes. No counts, scores or spend."""
from dataclasses import dataclass
import re
from typing import Callable, Literal

from models import ABComparison


@dataclass(frozen=True)
class Design:
    assignment: Literal["randomized", "observational", "unknown", "conflicting"]
    unique_units: bool
    concerns: tuple[str, ...]
    offer_fixed: bool
    changes: tuple[str, ...]
    needs_inspection: bool
    evidence: tuple[tuple[str, str], ...]  # delivery and assignment excerpt
    cta_fixed: bool = False


Interpreter = Callable[[tuple[ABComparison, ...]], Design]


def interpret(rows: tuple[ABComparison, ...]) -> Design:
    """Conservative local reader. Unrecognized assertions supply no positive proof.

    Require corroboration across records. Contrary evidence takes priority over
    design intent. Structured cohort checks are performed separately.
    """
    # Quoted targeting labels describe the audience, not the assignment protocol.
    methods = [re.sub(r'(?:from|of) [“"][^”"]+[”"]', "cohort", x.assignment_method.casefold())
               for x in rows]
    fixed = [x.held_fixed.casefold() for x in rows]
    claims = " ".join(x.changed_element.casefold() for x in rows)
    random = []
    unique = []
    concerns = set()
    for text, controls in zip(methods, fixed):
        negative = r"\b(?:non[ -]?|not (?:assigned )?|no )random\w*"
        observational = re.search(negative + r"|observational|self.selected|opt.in", text)
        lottery = re.search(r"\brandom(?:ly|i[sz](?:ed|ation))?\b|by lottery", re.sub(negative, "", text))
        random.append("observational" if observational else "randomized" if lottery else "unknown")
        if observational and lottery:
            concerns.add("Assignment descriptions disagree")

        # An exclusive split between arms alone says nothing about repeated
        # subjects within an arm. Require evidence about the units themselves.
        exclusive = "mutually exclusive" in controls or "mutually exclusive" in text
        unit = r"\b(?:person|subject|participant|user|household)\b"
        one_per_unit = re.search(r"\b(?:one|once|single)\b[^.]{0,36}" + unit +
                                 "|" + unit + r"[^.]{0,28}\bonce\b", text)
        audited = re.search(r"\b(?:non.overlapping|disjoint|distinct eligible keys)\b", text)
        cleared = re.search(r"(?:passed|verified|confirmed) deduplication|deduplication (?:passed|succeeded)", text)
        global_audit = re.search(r"across (?:all|both)|entire experiment|same roster", text)
        unique.append(bool((one_per_unit and (audited or global_audit)) or
                           (exclusive and cleared and "roster" in text)))

        # Keep adverse assertions even when positive assertions are present.
        residual = re.sub(r"\bno (?:replacements?|overlap|duplicates?)\b|non.overlapping", "", text + " " + controls)
        if re.search(r"\boverlap\w*|repeat (?:shoppers|subjects)|\bduplicates?\b|counted twice|in both batches", residual):
            concerns.add("Possible repeated subjects or events")
        if re.search(r"\breplacements?\b|replaced|replenish\w*|audience expansion|unlinked|outside the roster", residual):
            concerns.add("Replacement or audience contamination")
        if re.search(r"failed|pending|still open|not (?:verified|deduplicated|disjoint|mutually exclusive)"
                     r"|cannot (?:verify|confirm)|no cross.list|within each (?:batch|delivery) only"
                     r"|rescind\w*|retract\w*|appear twice|audit withdrawn", residual):
            concerns.add("Roster or linkage check not established")
        if re.search(r"high.intent|only households that responded|self.selected", text):
            concerns.add("Selection into the treatment cohort")

    assignment = random[0] if len(set(random)) == 1 else "conflicting"
    if assignment == "conflicting" or "Assignment descriptions disagree" in concerns:
        assignment = "conflicting"
        concerns.add("Assignment descriptions disagree")
    changes = []
    if "featured flavor" in claims and "composition" in claims:
        changes.extend(("composition", "flavor"))
    if "different advertised" in claims and "destination" in claims:
        changes.extend(("advertised edition", "destination"))
    if "copy language" in claims or "different languages" in claims:
        changes.append("copy language")
    if "offer changed" in claims:
        changes.append("offer")
    inspect = any("verify the treatment" in x.changed_element.casefold() for x in rows)
    return Design(assignment, all(unique) and not concerns, tuple(sorted(concerns)),
                  all("offer" in x for x in fixed),
                  tuple(changes), inspect, tuple((x.delivery_id, x.assignment_method) for x in rows),
                  any("cta" in x for x in fixed))
