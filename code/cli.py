"""Interactive and command-line marketing intelligence interface for CampaignAgent."""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from allocation import allocate
from business import plain
from evaluation.report import Reports
from evaluation.scored import audit
from presentation import HEADER, render
from retrieval import Archive, retrieve_with_trace
from retrieval.archive import DATASET
from semantic import interpret_business
from solution import CampaignAgent, generate
from vision.config import request_limit, setting
from vision.eligibility import inspect


class Theme:
    """Restrained terminal styling with automatic plain-text and encoding fallback."""

    def __init__(self, use_color: bool = True):
        self.use_color = use_color and not os.environ.get("NO_COLOR")
        enc = (getattr(sys.stdout, "encoding", None) or "utf-8").lower()
        self.utf8 = "utf" in enc

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.use_color else text

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def badge(self, status: str) -> str:
        up = status.upper()
        if up in ("PASS", "APPROVED", "CONFIRMED", "FULL"):
            return self.green(f"[{up}]")
        if up in ("REVIEW", "PENDING", "PARTIAL", "UNVERIFIED", "PARTIAL_WINDOW"):
            return self.yellow(f"[{up}]")
        if up in ("FAIL", "REJECTED", "HOLD", "UNAVAILABLE"):
            return self.red(f"[{up}]")
        return self.dim(f"[{up}]")

    @property
    def width(self) -> int:
        return max(60, min(112, shutil.get_terminal_size((100, 30)).columns))

    def rule(self, char: str = "-") -> str:
        ch = "─" if self.utf8 and char == "-" else char
        return ch * self.width

    def bar(self, ratio: float, width: int = 28) -> str:
        clamped = max(0.0, min(1.0, ratio))
        filled = round(clamped * width)
        full_ch = "█" if self.utf8 else "#"
        empty_ch = "░" if self.utf8 else "-"
        return f"[{full_ch * filled}{empty_ch * (width - filled)}] {clamped * 100:5.1f}%"


def _safe_dataset(path: Path) -> Archive:
    if not path.exists() or not (path / "marketing_requests.csv").exists():
        raise FileNotFoundError(f"Dataset directory missing required files: {path}")
    return Archive(path)


def _briefs_map(archive: Archive) -> dict:
    cids = sorted({r.campaign_id for r in (*archive.scored.values(), *archive.samples.values())})
    return {cid: archive.get_campaign_brief(cid) for cid in cids}


def _archive_stats(archive: Archive) -> dict:
    briefs = _briefs_map(archive)
    brands = sorted({b.title.split("—")[0].strip() for b in briefs.values()})
    return {
        "scored_count": len(archive.scored),
        "sample_count": len(archive.samples),
        "campaign_count": len(briefs),
        "brands_preview": brands[:6],
    }


def _search_requests(archive: Archive, query: str, limit: int = 20) -> list[tuple[str, object]]:
    q = query.strip().casefold()
    pool = [("scored", r) for r in archive.scored.values()] + [("sample", r) for r in archive.samples.values()]
    if not q:
        return pool[:limit]
    matches = []
    for split, req in pool:
        brief = archive.get_campaign_brief(req.campaign_id)
        haystack = " ".join([
            req.case_id,
            req.campaign_id,
            req.question,
            brief.title if brief else "",
            plain(req.objective),
            plain(req.success_event),
        ]).casefold()
        if q in haystack:
            matches.append((split, req))
    return matches[:limit]


def _format_table(headers: list[str], rows: list[list[str]], max_width: int) -> str:
    if not rows:
        return "(none)"
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    total = sum(widths) + 3 * (len(headers) - 1)
    if total > max_width and widths:
        excess = total - max_width
        widest = max(range(len(widths)), key=lambda i: widths[i])
        widths[widest] = max(16, widths[widest] - excess)

    def fmt_row(vals):
        clipped = []
        for val, w in zip(vals, widths):
            s = str(val)
            if len(s) > w:
                s = s[: max(1, w - 1)] + "…"
            clipped.append(s.ljust(w))
        return " | ".join(clipped)

    sep = "-+-".join("-" * w for w in widths)
    return "\n".join([fmt_row(headers), sep, *(fmt_row(r) for r in rows)])


def _run_case_with_stages(archive: Archive, case_id: str, *, silent: bool = False, theme: Theme | None = None):
    t0 = perf_counter()
    captured = {}

    def observer(b, trace, plan, gates, row, calls):
        captured["bundle"] = b
        captured["trace"] = trace
        captured["plan"] = plan
        captured["gates"] = gates
        captured["row"] = row
        captured["calls"] = calls

    agent = CampaignAgent(archive)
    if not silent and theme:
        print(theme.dim("Running CampaignAgent pipeline (offline reproducible mode):"))
    row = agent.answer(case_id, observer=observer)
    elapsed_ms = (perf_counter() - t0) * 1000.0
    b = captured["bundle"]
    trace = captured["trace"]
    plan = captured["plan"]
    gates = captured["gates"]
    calls = captured["calls"]
    sem = agent.last_semantic.get(case_id)
    errors = audit(archive.root, b, plan, gates, row)
    verdict = "FAIL" if errors else ("REVIEW" if plan.review else "PASS")

    if not silent and theme:
        stages = [
            ("1. Retrieve evidence", f"{len(b.client.deliveries)} client deliveries, {len(trace.excluded)} cutoff-excluded"),
            ("2. Resolve restrictions", f"status={sem.status if sem else 'confirmed'}, creative_gates={len(sem.rules.creative) if sem else 0}"),
            ("3. Reconcile metrics", f"{sum(len(d.candidate.evidence) for d in plan.decisions)} delivery measurements"),
            ("4. Inspect creatives", f"{sum(1 for g in gates.values() if g.state != 'not-required')} gated deliveries"),
            ("5. Optimize allocation", f"{len(plan.amounts)} funded placements, method={plan.method}"),
            ("6. Analyze experiments", f"{len(plan.comparisons)} completed, {int(bool(plan.proposal))} proposed"),
            ("7. Validate output", f"verdict={verdict}, audit_issues={len(errors)}, elapsed={elapsed_ms:.1f}ms"),
        ]
        for label, detail in stages:
            print(f"  {theme.green('✓' if theme.utf8 else '+')} {label:<24} {theme.dim(detail)}")

    return {
        "bundle": b,
        "trace": trace,
        "plan": plan,
        "gates": gates,
        "row": row,
        "calls": calls,
        "semantic": sem,
        "errors": errors,
        "verdict": verdict,
        "elapsed_ms": elapsed_ms,
    }


def _render_report(result: dict, theme: Theme) -> str:
    b = result["bundle"]
    plan = result["plan"]
    gates = result["gates"]
    row = result["row"]
    sem = result["semantic"]
    r = b.request
    total_budget = r.budget_usd
    allocated = sum(plan.amounts.values(), Decimal(0))
    unallocated = plan.unallocated
    ratio = float(allocated / total_budget) if total_budget else 0.0
    scopes = {s.scope_id: s for s in b.client.scopes}
    metrics = json.loads(row["decision_metrics_json"])
    creative_recs = json.loads(row["creative_recommendations_json"])
    comparisons = json.loads(row["comparisons_json"])
    refs = json.loads(row["evidence_refs_json"])

    lines = [
        theme.rule("="),
        f"{theme.bold('MARKETING INTELLIGENCE REPORT')}  {theme.cyan(r.case_id)}  {theme.badge(result['verdict'])}",
        theme.rule("-"),
        f"Campaign     : {b.brief.title} ({r.campaign_id})",
        f"Decision Date: {r.as_of}  |  Deadline: {r.decision_deadline}",
        f"Objective    : {plain(r.objective)} ({plain(r.success_event)})",
        f"Guardrail    : {plain(r.secondary_metric)} {r.secondary_operator} {r.secondary_limit_pct}%",
        f"Question     : {r.question}",
        "",
        theme.bold("1. Executive Recommendation & Budget"),
        f"  Total Budget: ${total_budget}   Allocated: ${allocated}   Unallocated: ${unallocated}",
        f"  Utilization : {theme.bar(ratio)}",
        f"  Rationale   : {row['rationale']}",
        "",
        theme.bold("2. Placement & Budget Allocation"),
    ]

    alloc_rows = []
    for d in plan.decisions:
        sid, ad_id = d.candidate.key
        sc = scopes[sid]
        market = f"{sc.region or sc.country} / {plain(sc.channel)}"
        gate = gates[d.candidate.evidence[0].delivery_id]
        status = "FUNDED" if d.amount else "HELD"
        note = "; ".join(d.reasons)
        if d.extrapolation:
            note += " [Scale-up beyond observed spend]"
        alloc_rows.append([ad_id, sid, market, f"${d.amount}", status, gate.state, note])
    lines.append(_format_table(["Ad", "Scope", "Market / Channel", "Spend", "Status", "Creative", "Decision Basis"], alloc_rows, theme.width))

    lines.extend(["", theme.bold("3. Historical vs. Projected Metrics")])
    metric_rows = []
    for m in metrics:
        p = m["primary"]
        s = m["secondary"]
        p_val = f"${p['value']}" if p["unit"] == "USD" and p["value"] is not None else str(p["value"])
        s_val = f"{s['value']}%" if s["value"] is not None else "null"
        limit_str = "PASS" if s["meets_limit"] is True else ("FAIL" if s["meets_limit"] is False else "UNSETTLED")
        metric_rows.append([
            m["ad_variant_id"],
            m["scope"]["scope_id"],
            f"${m['spend_usd']}",
            str(m["qualifying_outcomes"]),
            f"{p_val} ({p['status']})",
            f"{s_val} ({s['status']}, {limit_str})",
        ])
    lines.append(_format_table(["Ad", "Scope", "Observed Spend", "Outcomes", "Primary", "Secondary"], metric_rows, theme.width))

    lines.extend(["", theme.bold("4. Creative Eligibility & Recommendations")])
    for did, gate in gates.items():
        if gate.state != "not-required" or gate.facts:
            prov = sorted({f.provenance for f in gate.facts}) or ["rule_check"]
            cite = "; ".join(f.cite() for f in gate.facts) or "No visual witness attached"
            lines.append(f"  - {did}: {theme.badge(gate.state)} {gate.reason} | Evidence: {cite} ({', '.join(prov)})")
    if creative_recs:
        for cr in creative_recs:
            lines.append(f"  * [{cr.get('ad_variant_id') or 'new'}] {cr['element']}: {cr['proposed_change']} (Ref: {cr['reference']})")
    else:
        lines.append("  (No creative recommendations)")

    lines.extend(["", theme.bold("5. Experiment Findings & Follow-up Tests")])
    if comparisons:
        for c in comparisons:
            if c["status"] == "analyzed":
                lines.append(f"  - Completed {c['comparison_id']} ({', '.join(c['arms'])}): {c['finding']}")
            else:
                lines.append(f"  - Proposed Test: {' vs '.join(c['arms'])} | Vary: {', '.join(c['varied'])} | Rule: {c['decision_rule']}")
    else:
        lines.append("  (No completed or proposed comparisons)")

    lines.extend([
        "",
        theme.bold("6. Validation & AI Provenance"),
        f"  Audit Verdict : {theme.badge(result['verdict'])}  Issues: {result['errors'] or 'None'}",
        f"  Citations     : {len(refs)} source records cited  |  Runtime: {result['elapsed_ms']:.1f} ms",
        f"  AI Provenance : Fresh live calls=0; historical replayed visual calls={len(result['calls'])}; deterministic rules={sem.status if sem else 'confirmed'}",
        theme.rule("="),
    ])
    return "\n".join(lines)


def _export_result(result: dict, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "case_id": result["row"]["case_id"],
        "verdict": result["verdict"],
        "errors": result["errors"],
        "elapsed_ms": round(result["elapsed_ms"], 2),
        "replayed_calls": result["calls"],
        "output_row": {k: (json.loads(v) if k.endswith("_json") else v) for k, v in result["row"].items()},
    }
    out_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def _interactive_post_report(result: dict, theme: Theme) -> None:
    while True:
        print(theme.dim("\nActions: [e] Expand evidence  [t] Decision trace  [j] Raw JSON  [x] Export JSON  [b] Back"))
        choice = input("Select action> ").strip().lower()
        if choice in ("b", "back", ""):
            return
        if choice == "e":
            refs = json.loads(result["row"]["evidence_refs_json"])
            for ref in refs:
                print(f"  - {theme.cyan(ref['source_id'])}: {ref['detail']}")
        elif choice == "t":
            tr = result["trace"]
            print(f"Cutoff: {tr.as_of} | Tool calls: {len(tr.calls)} | Excluded: {len(tr.excluded)} | Missing: {len(tr.missing)}")
            for item in tr.excluded[:10]:
                print(f"  excluded {item['source_id']}: {item['reasons']}")
        elif choice == "j":
            print(json.dumps({k: (json.loads(v) if k.endswith("_json") else v) for k, v in result["row"].items()}, indent=2))
        elif choice == "x":
            default_path = Path("tmp") / f"{result['row']['case_id']}_report.json"
            raw = input(f"Export path [{default_path}]: ").strip()
            target = Path(raw) if raw else default_path
            _export_result(result, target)
            print(theme.green(f"Exported report to {target}"))


def _custom_question_flow(archive: Archive, theme: Theme) -> None:
    print(theme.bold("\nCustom Marketing Question (Isolated In-Memory Execution)"))
    print(theme.dim("Note: Client scopes, deliveries, and reports are bound to an existing case template;"))
    print(theme.dim("custom question, budget, objective, cutoff, and secondary guardrail are evaluated in-memory without touching output.csv."))
    base_id = input("Template case ID (e.g. case_82, case_216): ").strip()
    if base_id not in archive.scored and base_id not in archive.samples:
        print(theme.red(f"Unknown template case ID: {base_id}"))
        return
    base_bundle, _ = retrieve_with_trace(archive, base_id)
    base_req = base_bundle.request
    print(f"Template campaign: {base_bundle.brief.title} | Default budget: ${base_req.budget_usd} | Default as_of: {base_req.as_of}")

    question = input("Enter marketing question: ").strip()
    if not question:
        print(theme.red("Question is required."))
        return
    raw_budget = input(f"Budget USD [{base_req.budget_usd}]: ").strip()
    try:
        budget = Decimal(raw_budget) if raw_budget else base_req.budget_usd
        if budget <= 0:
            raise InvalidOperation
    except InvalidOperation:
        print(theme.red("Budget must be a positive number."))
        return

    raw_date = input(f"Decision date YYYY-MM-DD [{base_req.as_of}]: ").strip()
    try:
        as_of = date.fromisoformat(raw_date) if raw_date else base_req.as_of
    except ValueError:
        print(theme.red("Invalid ISO date."))
        return

    obj = input(f"Objective (cost_per_outcome / net_value / max_confirmed_outcomes) [{base_req.objective}]: ").strip() or base_req.objective
    if obj not in ("cost_per_outcome", "net_value", "max_confirmed_outcomes"):
        print(theme.red("Unsupported objective."))
        return

    custom_req = replace(base_req, question=question, budget_usd=budget, as_of=as_of, objective=obj)
    custom_bundle = replace(base_bundle, request=custom_req)
    t0 = perf_counter()
    sem = interpret_business(custom_bundle, {x.limit_id for x in custom_bundle.client.limits})
    gates = inspect(archive.root, custom_bundle, semantic=sem)
    plan = allocate(custom_bundle, clearances=gates, semantic=sem)
    row, calls = render(custom_bundle, plan, gates)
    errors = audit(archive.root, custom_bundle, plan, gates, row)
    elapsed_ms = (perf_counter() - t0) * 1000.0
    result = {
        "bundle": custom_bundle,
        "trace": retrieve_with_trace(archive, base_id)[1],
        "plan": plan,
        "gates": gates,
        "row": row,
        "calls": calls,
        "semantic": sem,
        "errors": errors,
        "verdict": "FAIL" if errors else ("REVIEW" if plan.review else "PASS"),
        "elapsed_ms": elapsed_ms,
    }
    print(_render_report(result, theme))
    _interactive_post_report(result, theme)


def _interactive_menu(archive: Archive, dataset_path: Path, theme: Theme) -> int:
    stats = _archive_stats(archive)
    while True:
        print("\n" + theme.rule("="))
        print(theme.bold("HACKERANK ORCHESTRATE · MARKETING INTELLIGENCE CLI"))
        print(theme.dim(f"Dataset: {dataset_path} | Scored: {stats['scored_count']} | Samples: {stats['sample_count']} | Campaigns: {stats['campaign_count']}"))
        print(theme.rule("-"))
        print("  1. Analyze a marketing request")
        print("  2. Explore campaigns and available requests")
        print("  3. Ask a custom marketing question")
        print("  4. Generate all scored predictions")
        print("  5. Run diagnostics and benchmarks")
        print("  6. View system configuration and capabilities")
        print("  0. Exit")
        choice = input("\nChoose an option [0-6]: ").strip()
        if choice == "0":
            return 0
        if choice == "1":
            query = input("Enter case ID or search keyword (campaign, brand, text): ").strip()
            if query in archive.scored or query in archive.samples:
                res = _run_case_with_stages(archive, query, theme=theme)
                print(_render_report(res, theme))
                _interactive_post_report(res, theme)
                continue
            hits = _search_requests(archive, query)
            if not hits:
                print(theme.yellow("No matching requests found."))
                continue
            rows = [[str(i + 1), r.case_id, sp, r.campaign_id, f"${r.budget_usd}", plain(r.objective), r.question[:48]]
                    for i, (sp, r) in enumerate(hits)]
            print(_format_table(["#", "Case", "Split", "Campaign", "Budget", "Objective", "Question"], rows, theme.width))
            sel = input("Enter row # or case ID (Enter to cancel): ").strip()
            if not sel:
                continue
            cid = hits[int(sel) - 1][1].case_id if sel.isdigit() and 1 <= int(sel) <= len(hits) else sel
            if cid not in archive.scored and cid not in archive.samples:
                print(theme.red(f"Invalid selection: {cid}"))
                continue
            res = _run_case_with_stages(archive, cid, theme=theme)
            print(_render_report(res, theme))
            _interactive_post_report(res, theme)
        elif choice == "2":
            c_rows = []
            for cid, brief in sorted(_briefs_map(archive).items()):
                n_scored = sum(1 for r in archive.scored.values() if r.campaign_id == cid)
                n_sample = sum(1 for r in archive.samples.values() if r.campaign_id == cid)
                c_rows.append([cid, brief.title, str(n_scored), str(n_sample), f"${brief.total_budget_usd}"])
            print(_format_table(["Campaign", "Title", "Scored", "Sample", "Brief Budget"], c_rows, theme.width))
        elif choice == "3":
            _custom_question_flow(archive, theme)
        elif choice == "4":
            out_raw = input("Output CSV path [tmp/cli_output.csv]: ").strip()
            out_path = Path(out_raw) if out_raw else Path("tmp/cli_output.csv")
            rep_path = CODE_DIR / "evaluation"
            t0 = perf_counter()
            reports = Reports(archive)
            generate(archive, out_path, reports)
            if out_path == Path("output.csv"):
                reports.save(rep_path, out_path)
            print(theme.green(f"Generated {len(archive.scored)} scored rows at {out_path} in {perf_counter() - t0:.2f}s"))
        elif choice == "5":
            print(theme.dim("Running benchmark.py..."))
            proc = subprocess.run([sys.executable, "-B", str(CODE_DIR / "benchmark.py")], check=False)
            print(theme.green("Benchmark completed.") if proc.returncode == 0 else theme.red("Benchmark failed."))
        elif choice == "6":
            _print_status(archive, dataset_path, theme)
        else:
            print(theme.yellow("Please choose a valid option from 0 to 6."))


def _print_status(archive: Archive, dataset_path: Path, theme: Theme) -> None:
    stats = _archive_stats(archive)
    provider = setting("VISION_FREE_PROVIDER") or "(none - offline mode)"
    limit = request_limit()
    gemini_ok = bool(setting("GEMINI_API_KEY"))
    nvidia_ok = bool(setting("NVIDIA_API_KEY"))
    print(theme.rule("-"))
    print(theme.bold("SYSTEM CONFIGURATION & CAPABILITIES"))
    print(f"  Python            : {sys.version.split()[0]}")
    print(f"  Dataset           : {dataset_path} ({stats['scored_count']} scored, {stats['sample_count']} sample, {stats['campaign_count']} campaigns)")
    print(f"  Execution Mode    : {'Offline Reproducible (Default)' if limit == 0 else 'Live Authorized Pilot'}")
    print(f"  Configured Provider: {provider} (VISION_REQUEST_LIMIT={limit})")
    print(f"  Credentials Set   : GEMINI_API_KEY={gemini_ok}, NVIDIA_API_KEY={nvidia_ok} (values redacted)")
    print(theme.rule("-"))


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dataset", type=Path, default=argparse.SUPPRESS, help="Path to dataset directory")
    common.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS, help="Disable ANSI terminal colors")

    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Interactive and command-line marketing intelligence interface for CampaignAgent.",
    )
    parser.add_argument("--dataset", type=Path, default=DATASET, help="Path to dataset directory")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI terminal colors")
    sub = parser.add_subparsers(dest="command")

    p_an = sub.add_parser("analyze", parents=[common], help="Analyze a specific case_id through CampaignAgent")
    p_an.add_argument("case_id", help="Case ID (e.g. case_216, case_82)")
    p_an.add_argument("--json", action="store_true", help="Emit structured JSON output")
    p_an.add_argument("--trace", action="store_true", help="Include retrieval trace in output")
    p_an.add_argument("--export", type=Path, help="Export full JSON report to file")

    p_search = sub.add_parser("search", parents=[common], help="Search cases by keyword, campaign, or brand")
    p_search.add_argument("query", nargs="?", default="", help="Search text")

    sub.add_parser("campaigns", parents=[common], help="List all campaigns and request counts")
    sub.add_parser("status", parents=[common], help="Show system configuration and dataset statistics")

    p_gen = sub.add_parser("generate", parents=[common], help="Generate scored predictions CSV via CampaignAgent")
    p_gen.add_argument("--output", type=Path, default=Path("tmp/cli_output.csv"), help="Output CSV path")
    p_gen.add_argument("--save-reports", action="store_true", help="Also write evaluation reports")

    sub.add_parser("benchmark", parents=[common], help="Run benchmark.py diagnostics")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    use_color = not args.no_color and sys.stdout.isatty()
    theme = Theme(use_color=use_color)

    try:
        with _safe_dataset(args.dataset) as archive:
            if args.command is None:
                return _interactive_menu(archive, args.dataset, theme)
            if args.command == "analyze":
                if args.case_id not in archive.scored and args.case_id not in archive.samples:
                    print(f"Error: Unknown case ID '{args.case_id}'", file=sys.stderr)
                    return 2
                res = _run_case_with_stages(archive, args.case_id, silent=args.json, theme=theme)
                if args.export:
                    _export_result(res, args.export)
                if args.json:
                    out = {k: (json.loads(v) if k.endswith("_json") else v) for k, v in res["row"].items()}
                    if args.trace:
                        out["trace"] = asdict(res["trace"])
                    print(json.dumps(out, indent=2, default=str))
                else:
                    print(_render_report(res, theme))
                    if args.trace:
                        print(f"\nRetrieval Trace: {len(res['trace'].calls)} calls, {len(res['trace'].excluded)} excluded")
                return 0
            if args.command == "search":
                hits = _search_requests(archive, args.query)
                rows = [[r.case_id, sp, r.campaign_id, f"${r.budget_usd}", plain(r.objective), r.question[:54]]
                        for sp, r in hits]
                print(_format_table(["Case", "Split", "Campaign", "Budget", "Objective", "Question"], rows, theme.width))
                return 0
            if args.command == "campaigns":
                rows = []
                for cid, brief in sorted(_briefs_map(archive).items()):
                    n_s = sum(1 for r in archive.scored.values() if r.campaign_id == cid)
                    n_ex = sum(1 for r in archive.samples.values() if r.campaign_id == cid)
                    rows.append([cid, brief.title, str(n_s), str(n_ex), f"${brief.total_budget_usd}"])
                print(_format_table(["Campaign", "Title", "Scored", "Sample", "Brief Budget"], rows, theme.width))
                return 0
            if args.command == "status":
                _print_status(archive, args.dataset, theme)
                return 0
            if args.command == "generate":
                reports = Reports(archive)
                generate(archive, args.output, reports)
                if args.save_reports:
                    reports.save(CODE_DIR / "evaluation", args.output)
                print(f"Generated {len(archive.scored)} rows -> {args.output}")
                return 0
            if args.command == "benchmark":
                return subprocess.run([sys.executable, "-B", str(CODE_DIR / "benchmark.py")], check=False).returncode
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
