"""Offline by default. Restrict any external inspection to the fixed visual pilot."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import time

from evaluation.visual_pilot import pilot
from evaluation.visual_reference import check_inputs, score
from retrieval import Archive
from vision.evidence import inspect
from vision.providers import Failure, KEYS, MODELS, Provider

CACHE = Path(__file__).resolve().parents[1] / ".vision-cache"


def summarize(groups):
    measured = [g["score"] for g in groups.values() if "score" in g]
    calls = [g["usage"] for g in groups.values() if g.get("usage")]
    valid = sum("score" in g and not g["cached"] for g in groups.values())
    result = {"live_requests": sum(x["attempts"] for x in calls), "live_groups": len(calls),
              "valid_live_groups": valid, "cache_hits": len(measured) - valid,
              "elapsed_ms": sum(x["elapsed_ms"] for x in calls) if calls else None}
    for name in ("input_tokens", "output_tokens", "total_tokens"):
        values = [x[name] for x in calls]
        result[name] = sum(values) if values and None not in values else None
    for name in ("facts", "checked", "unsupported", "uncertain", "grounded", "frames"):
        result[name] = sum(s[name] for s in measured) if measured else None
    return result


def run(archive, provider=None, *, native=False, cache=CACHE):
    groups = list(pilot(archive))
    for name, targets in groups:
        check_inputs(name, targets)
    results = {}
    for name, targets in groups:
        if provider is None:
            results[name] = {"samples": len(targets), "input_bytes": sum(len(t.sample.png) for t in targets)}
            continue
        try:
            result = inspect(archive.root, provider, targets, cache,
                             native=native and targets[0].sample.pts is not None)
        except Failure as exc:
            results[name] = {"error": str(exc), "usage": asdict(exc.usage) if exc.usage else None}
            if exc.usage:
                provider.stopped = True
            continue
        results[name] = dict(score=score(name, result.observations), cached=result.cached,
                             key=result.cache_key, usage=None if result.cached else asdict(result.usage))
        if not result.cached and provider.remaining and name != groups[-1][0]:
            time.sleep(10)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=list(MODELS))
    parser.add_argument("--native", action="store_true", help="Include silent context for timed samples")
    args = parser.parse_args()
    provider = None
    if args.provider:
        value = os.environ.get("VISION_REQUEST_LIMIT") or "0"
        if value not in ("0", "1", "2", "3", "4", "5", "6"):
            parser.error("The request cap must be an integer between 0 and 6.")
        limit = int(value)
        if limit and (os.environ.get("VISION_FREE_PROVIDER") != args.provider or
                      not os.environ.get(KEYS[args.provider])):
            parser.error("Confirm free access and configure the matching provider key first.")
        provider = Provider(args.provider, limit=limit)
    with Archive() as archive:
        results = run(archive, provider, native=args.native)
    # No provider response text, secrets, headers or original media go to stdout.
    print(json.dumps({"model": provider.model if provider else None, "groups": results,
                      "summary": summarize(results)}, indent=2))


if __name__ == "__main__":
    main()
