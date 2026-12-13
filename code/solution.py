"""Scored API and transactional CSV writer."""
import argparse
import csv
from dataclasses import replace
from pathlib import Path

from allocation import allocate
from evaluation.report import Reports
from presentation import HEADER, render
from retrieval import Archive, retrieve_with_trace
from retrieval.archive import DATASET
from semantic import interpret_business
from vision.eligibility import inspect


class CampaignAgent:
    def __init__(self, archive, *, sessions=None, semantic_provider=None):
        self.sessions = sessions
        self.semantic_provider = semantic_provider
        self.last_semantic = {}
        self.archive = archive

    def answer(self, case_id, observer=None):
        b, trace = retrieve_with_trace(self.archive, case_id)
        if "peer creative" in b.request.question.lower() and not b.peers.ads:
            creative = self.archive.peer_creatives(b.request)
            trace.log("peer_creatives", case_id, [x.ad_id for x in creative])
            b = replace(b, peers=replace(b.peers, ads=creative))
        semantic_result = interpret_business(
            b, {x.limit_id for x in b.client.limits}, provider=self.semantic_provider
        )
        self.last_semantic[case_id] = semantic_result
        gates = inspect(self.archive.root, b, self.sessions, semantic=semantic_result)
        plan = allocate(b, clearances=gates, semantic=semantic_result)
        row, calls = render(b, plan, gates)
        if observer:
            observer(b, trace, plan, gates, row, calls)
        return row


def generate(archive, output, observer=None):
    agent = CampaignAgent(archive)
    temporary = output.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADER, lineterminator="\n")
        writer.writeheader()
        for key in archive.scored:
            writer.writerow(agent.answer(key, observer))
    if isinstance(observer, Reports):
        observer.validate()
    temporary.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=Path("output.csv"))
    parser.add_argument("--reports", type=Path, default=Path(__file__).parent / "evaluation")
    args = parser.parse_args()
    with Archive(args.dataset) as db:
        reports = Reports(db)
        generate(db, args.output, reports)
        reports.save(args.reports, args.output)
