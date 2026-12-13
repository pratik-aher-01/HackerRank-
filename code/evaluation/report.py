"""Scored run observer. Retain the actual trace and fail closed on invalid records."""
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from time import perf_counter

from allocation import allocate
from evaluation.scored import audit
from business import rules
from evaluation.claims import claims
from presentation import encode
from vision.observations import USAGE
from vision.providers import MODELS


def usage(count, hits, digest):
    lines = ["# Final run usage", "", f"{count} requests. CSV SHA-256 {digest}.", "",
             "The scored process is offline. Fresh external calls, input tokens, output tokens, "
             "total tokens and tokens per request were each 0 for each model and overall. "
             "Estimated incremental API cost was USD 0 total and USD 0 per request. "
             "Local compute and developer assistant usage are outside API accounting.", "",
             "## Replayed evidence and its original acquisition cost", "",
             "Each distinct call is counted once below, even if several requests reuse it. "
             "Hits count distinct case and call pairs. Historical totals do not represent fresh inference.", "",
             "| Provider and model | Calls | Hits | Input | Output | Provider total | Total / request |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for name in (*MODELS, "Overall"):
        keys = [k for k in hits if name=="Overall" or USAGE[k][0]==name]
        sums = [sum(USAGE[k][j] for k in keys) for j in (1,2,3)]
        label = name + " " + MODELS.get(name,"")
        lines.append(f"| {label} | {len(keys)} | {sum(hits[k] for k in keys)} | "
                     f"{sums[0]} | {sums[1]} | {sums[2]} | {sums[2]/count:.3f} |")
    lines.extend(["", "Original acquisition used confirmed free access, estimated USD 0. "
                  "No account invoice was retrieved. Gemini totals include tokens beyond visible completions. "
                  "Provider-side cache discounts and exact internal token breakdowns are unavailable.", "",
                  "## Provenance", "",
                  "Prior visual pilot and isolated inspection records supplied reviewed guide covers, "
                  "postal detail, crop non-detection and Fold8 titles. Local inspection of original pixels "
                  "was required for interpretation. Other annotations come from local source review. "
                  "The two assignment batches inform audit recommendations only. Two invalid creative "
                  "batches are excluded from replay totals. No raw development cache is required.", "",
                  "| Call prefix | Provider | Input | Output | Total | Reuses |",
                  "|---|---|---:|---:|---:|---:|"])
    for key,(name,i,o,t) in USAGE.items():
        lines.append(f"| {key} | {name} | {i} | {o} | {t} | {hits[key]} |")
    return "\n".join(lines) + "\n"


class Reports:
    def __init__(self, archive):
        self.archive = archive
        self.hits = Counter()
        self.stats = Counter()
        self.states = Counter()
        self.rows = []
        self.traces = []
        self.ids = []
        self.start = perf_counter()

    def __call__(self, b, trace, plan, gates, row, calls):
        key = plan.case_id
        errors = audit(self.archive.root,b,plan,gates,row)
        if any(g.investigations for g in gates.values()):
            raise ValueError("Live research requires separate usage review before offline reporting")
        prior = allocate(b)
        changed = prior.amounts != plan.amounts
        status = "FAIL" if errors else "REVIEW" if plan.review else "PASS"
        self.stats.update([status, "hold" if not plan.amounts else "partial" if plan.unallocated else "full"])
        self.stats["changed"] += int(changed)
        self.stats["funded"] += sum(plan.amounts.values())
        self.stats["placements"] += len(plan.amounts)
        self.stats["unallocated"] += plan.unallocated
        self.stats["comparisons"] += len(plan.comparisons)
        self.stats["proposals"] += int(bool(plan.proposal))
        self.stats["review_no_spend"] += bool(plan.review and not plan.amounts)
        self.states.update(g.state for g in gates.values())
        self.hits.update(calls)
        self.ids.append(key)
        notes = []
        for decision in plan.decisions:
            c = decision.candidate
            if not any(s.scope_id==c.key[0] and s.eligible for s in b.client.scopes):
                continue
            m = c.evidence[0]
            notes.append(f"{c.key[1]}/{c.key[0]} USD {decision.amount} ({gates[m.delivery_id].state}, "
                         f"{m.primary.status}/{m.secondary.status}). {decision.reasons[0]}")
        text = ". ".join([*errors, *notes, *(f.support for f in plan.comparisons), *plan.review])
        self.rows.append(f"| {key} | {status} | {b.request.as_of}, {len(trace.excluded)} excluded, "
                         f"{len(gates)} deliveries | {text.replace('|','/')} | {plan.unallocated} |")
        self.traces.append(encode(dict(case_id=key, retrieval=asdict(trace),
            policy=asdict(rules(b, {k for d in plan.decisions for k in d.candidate.sources})),
            claims=list(claims(b, plan, gates)),
            provenance={did:[x.provenance for x in g.facts] for did,g in gates.items() if g.facts},
            visible=sorted(b.source_ids()), creative={k:asdict(v) for k,v in gates.items()},
            plan=asdict(plan), baseline_changed=changed, replayed_calls=calls,
            verdict=status, issues=errors, record_sha256=sha256(encode(row).encode()).hexdigest())))

    def validate(self):
        if self.ids != list(self.archive.scored) or self.stats["FAIL"]:
            bad = [s for s in self.rows if " FAIL " in s]
            raise ValueError(f"Invalid coverage or {len(bad)} failed checks. {bad[:2]}")

    def save(self, folder, output):
        self.validate()
        elapsed = round(perf_counter()-self.start, 3)
        digest = sha256(output.read_bytes()).hexdigest()
        folder.mkdir(exist_ok=True, parents=True)
        (folder/"traces").mkdir(exist_ok=True)
        text = ["# Scored case review", "", f"CSV SHA-256 {digest}. Elapsed {elapsed} s including evaluation.",
                "", "PASS means the implemented evidence and constraint checks passed. REVIEW means "
                "the same checks passed with withheld or unresolved alternatives. Neither predicts hidden scores. "
                "A creative approval only describes the unit. It cannot override financial restrictions. "
                "The verifier checks sources, dates, metric identities, pooling, test costs, approval evidence, "
                "serialized fields and balances. It shares the underlying interpretation and annotations, "
                "so semantic correctness and optimality are not independently proved.", "",
                encode(self.stats), "", "Delivery-level creative states", "", encode(self.states), "",
                "| Case | Verdict | Cutoff and retrieval | Decision checks and remaining issues | Held USD |",
                "|---|---|---|---|---:|", *self.rows]
        for path, contents in (("evaluation.md","\n".join(text)+"\n"),
                               ("traces/scored.jsonl","\n".join(self.traces)+"\n"),
                               ("usage_report.md",usage(len(self.ids),self.hits,digest))):
            (folder/path).write_text(contents,encoding="utf8",newline="\n")
        print(encode(self.stats), encode(self.states), elapsed, "seconds", digest)
