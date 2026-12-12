"""Local retrieval, measurement and allocation diagnostics. No submission artifacts."""
import json
from collections import Counter
from time import perf_counter

from evaluation.pairs import changed_sources, request_pairs
from evaluation.metrics import benchmark_metrics
from evaluation.allocation import benchmark_allocations
from evaluation.reference import load_references
from retrieval import Archive, retrieve_with_trace


def main():
    start = perf_counter()
    with Archive() as archive:
        ready = perf_counter()
        results = {i: retrieve_with_trace(archive, i) for i in (*archive.scored, *archive.samples)}
        done = perf_counter()
        samples = {i: results[i][0] for i in archive.samples}
        plans = load_references(archive.root, samples)
        pairs = request_pairs(archive.root / "marketing_requests.csv")
        changes = [changed_sources(results[a][0], results[b][0]) for a, b in pairs]
        bundles = {i: b for i, (b, _) in results.items()}
        metrics = benchmark_metrics(bundles, plans, pairs)
        print(json.dumps(metrics, indent=2))
        print(json.dumps(benchmark_allocations(bundles, plans), indent=2))
        print(json.dumps({
            "scored": len(archive.scored), "samples": len(samples),
            "bundles": len(results), "setup_seconds": round(ready - start, 4),
            "retrieval_with_trace_seconds": round(done - ready, 4),
            "mean_ms": round((done - ready) * 1000 / len(results), 3),
            "worked_plans_validated": len(plans),
            "references": sum(len(p.references) for p in plans.values()),
            "allocations": sum(len(p.allocations) for p in plans.values()),
            "pairs": len(pairs), "pairs_with_visible_changes": sum(map(bool, changes)),
            "changed_sources": Counter(src for diff in changes for src in diff),
        }, indent=2))
        for name, cases in (("scored", archive.scored), ("samples", archive.samples)):
            traces = [results[i][1] for i in cases]
            excluded = [row for t in traces for row in t.excluded]
            print(json.dumps({
                "split": name, "cases_with_exclusions": sum(bool(t.excluded) for t in traces),
                "excluded_records": len(excluded),
                "by_tool": Counter(r["tool"] for r in excluded),
                "by_reason_combination": Counter("+".join(r["reasons"]) for r in excluded),
                "visible_client_rows": {k: sum(len(getattr(results[i][0].client, k)) for i in cases)
                                        for k in vars(results[next(iter(cases))][0].client)},
            }, indent=2))


if __name__ == "__main__":
    main()
