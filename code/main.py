"""Inspect a filtered evidence bundle, its diagnostic trace or its measurements."""
import argparse
import json
from dataclasses import asdict

from retrieval import Archive, build_evidence_bundle, retrieve_with_trace
from measurement import measure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_id")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--trace", action="store_true", help="Only emit audit metadata")
    mode.add_argument("--metrics", action="store_true", help="Exact per-delivery calculations")
    args = parser.parse_args()
    with Archive() as archive:
        if args.case_id not in archive.scored and args.case_id not in archive.samples:
            parser.error("Unknown case ID")
        if args.trace:
            data = asdict(retrieve_with_trace(archive, args.case_id)[1])
        elif args.metrics:
            data = [asdict(x) for x in measure(build_evidence_bundle(archive, args.case_id))]
        else:
            data = build_evidence_bundle(archive, args.case_id).as_dict()
    print(json.dumps(data, indent=2, default=str))


if __name__ == "__main__":
    main()
