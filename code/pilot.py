"""Offline by default. Restrict any external inspection to the fixed visual pilot."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from evaluation.visual_pilot import pilot
from evaluation.visual_reference import check_inputs, score
from retrieval import Archive
from vision.evidence import inspect
from vision.config import ConfigurationError, credential, request_limit
from vision.providers import Failure, MODELS, Provider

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


def run(archive, provider=None, *, native=False, cache=CACHE, probe=False):
    groups = list(pilot(archive))
    for name, targets in groups:
        check_inputs(name, targets)
    if probe:
        # One small real pilot crop through the same media, schema and validation path.
        groups = [("probe", dict(groups)["guides"][:1])]
    results = {}
    for name, targets in groups:
        if provider is None:
            results[name] = {"samples": len(targets), "input_bytes": sum(len(t.sample.png) for t in targets)}
            continue
        try:
            result = inspect(archive.root, provider, targets, cache,
                             native=native and targets[0].sample.pts is not None)
        except Failure as exc:
            results[name] = {"category": exc.category, "error": str(exc),
                             "usage": asdict(exc.usage) if exc.usage else None}
            if exc.usage:
                provider.stopped = True
            continue
        results[name] = dict(cached=result.cached, cache_id=result.cache_key,
                             usage=None if result.cached else asdict(result.usage))
        if not probe:
            results[name]["score"] = score(name, result.observations)
        if not result.cached and provider.remaining and name != groups[-1][0]:
            time.sleep(10)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=list(MODELS))
    parser.add_argument("--probe", action="store_true", help="Send one small uncached pilot crop")
    parser.add_argument("--native", action="store_true", help="Include silent context for timed samples")
    args = parser.parse_args()
    if args.probe and (not args.provider or args.native):
        parser.error("Use --probe with one --provider and no --native")
    provider = None
    if args.provider:
        try:
            limit = request_limit()
            if limit:
                credential(args.provider)
            elif args.probe:
                raise ConfigurationError("Probe disabled by VISION_REQUEST_LIMIT=0")
        except ConfigurationError as exc:
            parser.error("configuration failure - " + str(exc))
        provider = Provider(args.provider, limit=1 if args.probe else limit, timeout=90)
    with Archive() as archive:
        if args.probe:
            with TemporaryDirectory() as tmp:
                results = run(archive, provider, cache=Path(tmp), probe=True)
        else:
            results = run(archive, provider, native=args.native)
    # No provider response text, secrets, headers or original media go to stdout.
    print(json.dumps({"model": provider.model if provider else None, "groups": results,
                      "summary": None if args.probe else summarize(results)}, indent=2))
    if any(g.get("category") not in (None, "skipped") for g in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
