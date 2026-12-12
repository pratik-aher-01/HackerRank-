"""Blind served-window search benchmark. Expected events are local evaluation data only."""
from dataclasses import asdict, replace
import time

from retrieval import build_evidence_bundle
from vision.planning import plan
from vision.providers import Failure
from .visual_reference import _normal

# Conservative positive intervals in original microseconds from direct local frame
# review. These are not claims about first onset or final disappearance.
EVENTS = (("SAMSUNG presents", 0, 1001001), ("Quick Share", 9134134, 11302970))


def event_score(facts):
    visible = [f for f in facts if f.topic == "title" and f.state == "observed"]
    results = []
    for title, lo, hi in EVENTS:
        times = [f.timestamp_us for f in visible if _normal(f.value) == _normal(title)]
        results.append(dict(target=title, located=any(lo <= t <= hi for t in times),
                            witnesses_us=times, outside_reference=sum(not lo <= t <= hi for t in times)))
    return results


def search_benchmark(archive, session):
    b = build_evidence_bundle(archive, "case_216")
    tasks = plan(archive.root, b).tasks
    facts, trials = [], []
    for task in tasks:
        if not task.source.sha256.startswith("54c9fbf06c62"):
            raise ValueError("Review the event references for the new video")
        # The sampler gets every eligible window, no title string or hint times.
        blind = replace(task, topics=("title",), expected_title=None)
        try:
            reading = session.read(archive.root, blind)
        except Failure as err:
            trials.append(dict(interval=task.interval, failure=err.category, reason=str(err),
                               usage=asdict(err.usage) if err.usage else None))
            continue
        facts.extend(reading.facts)
        trials.append(dict(interval=task.interval, cached=reading.cached,
                           sampled_us=[f.timestamp_us for f in reading.facts],
                           usage=asdict(reading.usage)))
        if not reading.cached and session.provider.remaining and task != tasks[-1]:
            time.sleep(12)
    return {"windows": trials, "events": event_score(facts)}
