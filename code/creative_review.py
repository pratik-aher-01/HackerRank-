"""Offline planning across scored requests, or bounded inspection of one case."""
import argparse
from collections import Counter
from contextlib import closing
from dataclasses import asdict
import json
import sqlite3

from pilot import CACHE
from evaluation.event_search import search_benchmark
from evaluation.isolation import compare_shop
from evaluation.visual_pilot import pilot
from evaluation.visual_reference import score
from retrieval import Archive, build_evidence_bundle
from vision.config import ConfigurationError, request_limit, credential
from vision.inspection import Session
from vision.planning import plan
from vision.providers import Provider, Failure
from vision.evidence import inspect
from vision.review import investigate


def estimate(plans, seconds=50):
    tasks = [t for p in plans for t in p.tasks]
    distinct = {t.identity() for t in tasks}
    refinable = {t.identity() for t in tasks if t.interval or
                 {"title", "disclaimer", "address"}.intersection(t.topics)}
    def hours(n):
        return round(n * seconds / 3600, 2)

    return dict(requests=len(plans), placement_reviews=sum(p.review for p in plans),
                creative_dependent=sum(bool(p.catalog) for p in plans),
                with_visual_tasks=sum(bool(p.tasks) for p in plans),
                with_unresolved=sum(bool(p.unresolved) for p in plans),
                with_unserved_video=sum(any("no served" in issue for issue in p.unresolved) for p in plans),
                unique_assets=len({t.source.sha256 for t in tasks}), tasks=len(tasks),
                media=Counter("video" if t.interval else "image" for t in tasks),
                questions=Counter(topic for t in tasks for topic in t.topics),
                first_pass_calls=len(distinct), reusable_tasks=len(tasks) - len(distinct),
                seconds_per_call=seconds, serial_hours=hours(len(distinct)),
                maximum_with_refinement=len(distinct) + len(refinable),
                serial_hours_with_refinement=hours(len(distinct) + len(refinable)))


def replay(archive):
    """Compare experiments strictly from saved observations, even with live settings."""
    gemini = Provider("gemini")
    result = {}
    try:
        result["isolation"] = compare_shop(archive, Provider("nvidia"), CACHE)
    except Failure:
        result["isolation"] = "Grouped control unavailable"
    fixed = {}
    for name, targets in pilot(archive):
        if name not in ("opening", "demo"):
            continue
        try:
            fixed[name] = score(name, inspect(archive.root, gemini, targets, CACHE).observations)
        except Failure:
            fixed[name] = "No validated cache entry"
    result["fixed_frames"] = fixed
    path = CACHE / "inspection.sqlite"
    if path.is_file():
        with closing(sqlite3.connect(path)) as db:
            result["window_search"] = search_benchmark(archive, Session(db, "replay", gemini))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Show the plan for one request")
    parser.add_argument("--replay", action="store_true", help="Read local validation results only")
    parser.add_argument("--job", help="Run one planned case with a named, resumable budget")
    parser.add_argument("--retry", action="store_true", help="Allow one gateway retry inside the cap")
    args = parser.parse_args()
    if args.replay and (args.case or args.job):
        parser.error("Replay cannot be combined with an inspection")
    if args.job and not args.case:
        parser.error("Live inspections require one case")
    with Archive() as archive:
        if args.replay:
            result = replay(archive)
        elif not args.case:
            result = estimate([plan(archive.root, build_evidence_bundle(archive, i)) for i in archive.scored])
        else:
            b = build_evidence_bundle(archive, args.case)
            work = plan(archive.root, b)
            result = {"plan": asdict(work)}
            if args.job:
                try:
                    limit = request_limit()
                    if limit:
                        credential("gemini")
                except ConfigurationError as error:
                    parser.error(str(error))
                CACHE.mkdir(exist_ok=True)
                with closing(sqlite3.connect(CACHE / "inspection.sqlite")) as db:
                    provider = Provider("gemini", limit, timeout=90, retries=int(args.retry))
                    session = Session(db, args.job, provider)
                    assessments = [investigate(archive.root, task, session) for task in work.tasks]
                    # Generated strings stay in the local observation database.
                    result["inspection"] = [
                        dict(state=a.state, reason=a.reason, delivery=a.task.source.delivery_id,
                             keys=[r.facts[0].key for r in a.readings]) for a in assessments]
                    result["attempts"] = db.execute(
                        "SELECT status,usage FROM attempts WHERE job=? AND provider=?",
                        (args.job, provider.name)).fetchall()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
