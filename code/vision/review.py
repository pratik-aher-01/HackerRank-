"""Placement context stays here. Facts are evidence, never authorization."""
from collections import defaultdict
from dataclasses import dataclass
import unicodedata

from .inspection import Reading, Session
from .planning import Task
from .providers import Failure


@dataclass(frozen=True)
class Assessment:
    task: Task
    state: str
    reason: str
    readings: tuple[Reading, ...]


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def assess(task, readings):
    """A differing observation on identical pixels is an open dispute."""
    readings = tuple(readings)
    claims = defaultdict(set)
    seen = set()
    ambiguous = False
    for reading in readings:
        if reading.task.identity() != task.identity():
            raise ValueError("Evidence belongs to a different visual task")
        for f in reading.facts:
            if f.asset_hash != task.source.sha256 or f.topic not in task.topics:
                raise ValueError("Unsupported evidence source or topic")
            if task.region:
                x, y, r, b = f.region
                left, top, right, bottom = task.region
                if not left <= x < r <= right or not top <= y < b <= bottom:
                    raise ValueError("Evidence outside the required crop")
            if task.interval:
                lo, hi = task.interval
                if f.timestamp_us is None or not lo * 1000 <= f.timestamp_us < hi * 1000:
                    raise ValueError("Evidence outside playback")
            if f.state == "uncertain":
                ambiguous = True
                continue
            claims[f.topic, f.pixels, f.pts, f.region].add(normalize(f.value))
            if f.state == "observed" and f.value.strip():
                seen.add(f.topic)
    if any(len(values) > 1 for values in claims.values()):
        return Assessment(task, "uncertain", "Conflicting accounts of the same pixels. Inspect directly.", readings)
    if task.expected_title and not any(normalize(task.expected_title) == normalize(f.value)
            for read in readings for f in read.facts if f.topic == "title" and f.state == "observed"):
        return Assessment(task, "uncertain" if ambiguous else "insufficient",
                          "No exact title witness in inspected pixels. Absence is unproven.", readings)
    if not set(task.topics) <= seen:
        return Assessment(task, "uncertain" if ambiguous else "insufficient",
                          "Some requested details lack legible evidence.", readings)
    return Assessment(task, "observed", "Direct claims recorded. Verify meaning and co-occurrence separately.", readings)


def investigate(root, task, primary: Session, verifier: Session | None = None):
    """One initial inspection, one bounded refinement, optionally one independent check."""
    if primary.provider.name != "gemini":
        raise ValueError("Initial inspection uses the primary provider")
    readings = []
    try:
        first = primary.read(root, task)
        readings.append(first)
        result = assess(task, readings)
        if result.state == "observed":
            return result
        if task.interval or set(task.topics).intersection(("address", "disclaimer", "title")):
            readings.append(primary.read(root, task, refine=True))
            result = assess(task, readings)
        if verifier and verifier.provider.name == "nvidia" and result.state != "observed":
            readings.append(verifier.read(root, task))
        return assess(task, readings)
    except Failure as err:
        # No automatic provider switch on service errors. An interrupted run
        # can replay every completed read from the journal's content cache.
        return Assessment(task, assess(task, readings).state,
                          f"Review incomplete ({err.category}). Retain available evidence.", tuple(readings))
