# Campaign decision agent

## Reproduce the scored run

Extract code.zip into a directory named `code` beside the unmodified kickoff `dataset` directory. Open a terminal in their parent directory. The ZIP contains the solution files directly at its root. The private implementation repository omits the kickoff data and generated reports.

Use Python 3.11. The only third-party runtime dependencies are PyAV and Pillow, pinned in `requirements.txt`. An offline scored run needs neither network access nor keys after installation.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
```

The single reproduction command is

```powershell
.\.venv\Scripts\python.exe -B -X utf8 code/solution.py
```

On Unix use the environment's bin/python in place of the Windows executable. Optional flags are `--dataset`, `--output` and `--reports`. The defaults write output.csv in the current directory and evaluation/evaluation.md, evaluation/usage_report.md and evaluation/traces/scored.jsonl under the solution directory. Reruns replace the reports. Elapsed time varies. Replaying the same inputs should yield identical CSV bytes.

## Architecture

```text
CampaignAgent.answer(case_id)
  -> read-only SQLite + briefs -> cutoff-filtered records
     |-> report selection -> exact metrics -> assignment and pooling checks
     |-> served media + signed rules -> delivery-level creative clearance
  -> feasible candidates -> allocation -> separately priced trial
  -> evidence, comparisons and recommendations -> eight output fields
  -> independent checks and scored trace -> CSV and reports
```

The Python API in `solution.py` accepts an open Archive. The batch writer calls the API once per request. A failed check prevents replacement of the output. `main.py` is the earlier diagnostic CLI. Its `--plan` option shows the conservative baseline without visual clearance. Use the scored API for integrated decisions.

## How visual and language evidence affect decisions

The initial offline plan identified 71 distinct approval tasks. We inspected the actual stills and original video frames locally with Pillow and PyAV. The reviewed observation index in `vision/observations.py` stores descriptions keyed by full content digest, inspected interval and crop, with timestamps measured from the linked original. One visual observation can serve several questions. Facts include details from prior Gemini and NVIDIA calls rechecked against local pixels. Other entries were annotated during development from contact sheets, enlarged details or a denser timeline. For the unpriced phone window we reviewed all 111 frames. For the near-silent graphic we also checked decoded audio. This index contains factual features, never funding amounts or placement decisions. Scoring rehashes assets. It does not rerun the visual models.

`vision/eligibility.py` joins these facts to each delivered attachment. Current instructions determine the required features, caption, action, ordering and crop. Unknown footage cannot clear a required scene. A sparse miss stays unverified. An approved unit can still fail the financial checks. The same footage supplies the cast introduction at 0.875876 seconds and the sharing screen at 9.926593 seconds in different windows. Only a matching placement can use each fact. The Amul crop removes the conflicting address. The full storefront remains a distinct observation.

`semantic.py` provides a hybrid semantic business-rule interpreter (`interpret_business`) that runs deterministic extraction (`business.py`) first and selectively invokes the configured Gemini or NVIDIA provider only when deterministic parsing leaves unresolved ambiguity or unfamiliar restriction phrasing. Every AI-extracted excerpt, member ad ID, effective date, and dollar amount is deterministically validated against the original request and `AdLimit` records, distinguishing `confirmed`, `absent`, `contradictory`, and `unresolved` restrictions. Unresolved mandatory restrictions hold spend rather than silently clearing. `CampaignAgent` passes validated semantic rules into `vision/eligibility.py`, `measurement/terms.py`, `allocation/contracts.py`, `allocation/engine.py`, and `experiments/proposals.py`.

The optional `reason.py` uses the existing provider interface to interpret short signed clauses and disputed assignment descriptions. It accepts only complete enums tied to local source identifiers. Both providers returned usable audit suggestions for seven ambiguous experiments. They agreed on four risk labels. Disagreement triggers a request to reconcile rosters or match audiences. No model can declare an assignment safe, supply a price or approve spending. Both larger creative batches failed validation and were discarded. The current default offline run uses reviewed clause vocabulary, deterministic semantic extraction, and verified local facts (`0` fresh API calls, USD `0` incremental cost). Novel language and previously unseen media require authorized live review.

The offline path has no paid fallback. Optional research only uses local `GEMINI_API_KEY` or `NVIDIA_API_KEY`, `VISION_FREE_PROVIDER` set to gemini or nvidia and `VISION_REQUEST_LIMIT` set to a confirmed allowance. Default limit is zero. No .env is required. The semantic reviewer reserves at most two attempts per provider in a local journal before transmission. Never send records or images without permission. Earlier visual pilot and inspection commands are for diagnostics and may need local development caches for replay. External models are nondeterministic. The usage report separates historical calls, rejected attempts, reuse and fresh calls. Free access was confirmed for the original experiments only.

## Verification and observed results

- 134 automated tests passed. Tests exercise altered allocations, late reports, zero denominators, contradictory assignments, revoked clearance, changed attachment order, missing windows, invalid model references, bad timestamps, tampered CSV fields, pre-serialization claim fabrications, unfamiliar paraphrases, negated vs. mandatory prohibitions, misleading revenue/per-unit excerpts, mocked/live-path hybrid AI semantic and multimodal integration, and interactive/non-interactive CLI behavior.
- The API matched 37 of 37 worked allocations and balances and all 59 funded amounts. Primary numbers and both statuses matched 270 of 270. All 206 numeric secondary values and 64 secondary nulls matched. Primary citation agreement was 269 of 270. In case_01 we retained outcome-report_08 because it supports the measured result even though the worked citation list omits it.
- All 171 paired requests changed visible evidence. Primary measurements changed in 162 pairs. Funded ad, region or amount changed in 161 pairs. A different report can leave a binding cap unchanged.
- The earlier baseline funded USD 54,294. Adding clearance changed 57 requests and funded USD 62,074 of USD 70,136 (USD 8,062 unallocated across 577 funded placements). There were 344 fully funded, 145 partial and 11 held requests. Across 135 deliveries requiring creative review (1,584 total deliveries), 63 were approved, 41 rejected and 31 unverified.
- The full scored run took ~8-12 seconds including evaluation on the development machine. There were 96 completed comparisons and 145 proposals. Of 500 verdicts, 466 passed and 34 retain unresolved alternatives or evidence (7 with zero rollout spend). No implemented constraint or citation check failed. This is a consistency result; hidden accuracy is unknown.
- In a bounded 6-call free live pilot (4 Gemini + 2 NVIDIA, USD 0), NVIDIA `nemotron-3-nano-omni-30b-a3b-reasoning` resolved an unfamiliar USD 95 spending ceiling (`"cannot go past $95 starting 2026-10-05"`) and changed the allocation from USD 125.0 to USD 95.0 (USD 72.0 + USD 23.0), while Gemini `gemini-3.8-flash` inspected uncached `case_78` media via `CampaignAgent` and preserved unverified hold (USD 0 funded).

`evaluation/scored.py` and `evaluation/claims.py` check the serialized values and pre-serialization plan/proposal/comparison structures against source-backed measurements, independent date/amount ceiling scans, mandatory creative rules, and fabricated-claim patterns. They also test for a better one-cent exchange on simple divisible buys. No causal effect is inferred from clicks. New footage without served times remains unverified. Missing proofs of distinct participants prevent pooling.

## Interactive & Command-Line Interface (`cli.py`)

`code/cli.py` provides a pure-stdlib interactive and non-interactive interface over `CampaignAgent` without modifying the official batch solver or output schema:

```powershell
# Interactive menu (analyze, explore campaigns, custom questions, generate, benchmark, status)
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py

# Non-interactive commands
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py analyze case_216
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py analyze case_82 --json --export tmp/case_82.json
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py search CHAGEE
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py campaigns
.\.venv\Scripts\python.exe -B -X utf8 code/cli.py status --no-color
```

Custom questions in interactive mode use an existing case's SQLite scope/delivery records as an in-memory template while evaluating the custom question, budget, objective, and `as_of` date without modifying `output.csv` or `dataset/`.

## Diagnostic commands

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests
.\.venv\Scripts\python.exe -B code/benchmark.py
.\.venv\Scripts\python.exe -B code/main.py case_164 --trace
.\.venv\Scripts\python.exe -B code/main.py case_323 --metrics
.\.venv\Scripts\python.exe -B code/main.py case_293 --plan
.\.venv\Scripts\python.exe -B code/creative_review.py --case case_216
.\.venv\Scripts\python.exe -B code/pilot.py
```

The benchmark measures the earlier deterministic solver. The release tests also compare the integrated API to all worked plans. Worked answers and pilot reference labels are isolated in evaluation modules.

## Data flow

- `models.py` defines immutable request, brief, source and bundle records. Missing rows appear as empty collections. A zero is a measured value. A null count with an expected settlement remains pending even after that date until a separate published result supplies a value. A missing count without a settlement date is unavailable. Snapshot status describes the reported field only. The measurement engine checks measurement definitions and full observation windows.
- `retrieval/archive.py` opens eight read-only SQLite files and reads requests and briefs. Its raw getters can return future records. Keep the raw archive inside retrieval. The shared catalog and briefs are cached by ID.
- `retrieval/evidence.py` builds a decision bundle with `build_evidence_bundle(archive, case_id)`. Use `retrieve_with_trace` for evaluation. Only the bundle should reach decision logic. The trace records tool inputs, considered IDs, missing information and exclusions. Comparison assignments use the composite comparison, arm and delivery key.
- The cutoff includes the request date. A limit must be both published and effective by then. The decision deadline does not extend the evidence window. All visible snapshots remain separate. A published earlier record can later be superseded. Ineligible scopes remain available for explaining rejected options. The scope reason describes the supplied flag or zero cap without inferring the client's motivation.
- Peer records require a matching campaign and a scope without a client case. Explicit delivery references narrow the lookup. Otherwise a named brand in the request selects candidate peer records. A matching brand alone does not establish comparability.
- `evaluation/reference.py` reads worked plans only for offline checks. It validates cited IDs against visible sources, observed client placements, scope budgets and single applicable ad caps. It does not verify prose, select competing limit versions or score predictions. `PlanFacts` exposes order-independent decision fields and numeric values.
- `evaluation/pairs.py` groups scored rows by every input field except the case ID. It compares multisets of visible records with local IDs removed, preserving ad IDs and placement relationships. Different evidence does not imply different allocations.
- `benchmark.py` times opening the archive and retrieving all bundles with traces separately. Sample validation and pair comparison run outside the retrieval timer.

## Measurement and verification

`measurement.measure(bundle)` evaluates each client delivery separately, including ineligible deliveries for audit. Never sum competing snapshots. A scope can have several deliveries of one ad, and pooling those deliveries requires an assignment review. The CLI prints exact ratios as strings such as `11183/1300`. Monetary inputs use Decimal. The only intentional rounding in decision logic is the required floor for fixed bookings.

- `measurement/selection.py` checks event, stage, definition and report authority before ordering compatible versions. A pending review can supersede a previously measured rate. If two definitions cannot be reconciled the observation is unavailable and the conflict is recorded.
- `measurement/terms.py` interprets a limited set of explicit terms. A future interpreter can be passed as the second argument to `measure`. It receives the filtered bundle, one delivery and its selected limit and returns a Terms record. Ambiguous terms belong in its flags. The default interpreter does not read arbitrary contract language reliably.
- `measurement/engine.py` records the inputs, source IDs, explanations and rejections for each metric. A reported count of zero yields zero volume and undefined cost per outcome. A partial rate cannot prove compliance. A monetary ceiling applies before other placements use shared funds. Fulfillment capacity stays in its original unit. Neither a ceiling nor a confirmed measurement authorizes spend.
- `evaluation/verify.py` checks source relationships and arithmetic identities using the underlying counts and spend. For a projected count it checks both inequalities around the floor. It accepts the interpreted business terms as inputs, so arithmetic verification alone cannot validate an interpretation.
- `evaluation/metrics.py` compares the placements actually covered by worked examples. Numerical tolerance is 0.005 in the reported unit. Nulls, statuses, inclusive limit checks and exact report IDs in the cited source set are measured separately. Pair diagnostics compare unordered values and states across all deliveries. A change in an ineligible delivery may affect this diagnostic without affecting a future plan.

## Allocation diagnostics

`allocation.allocate(bundle)` returns one internal plan with the funding or rejection reasons for every placement. The evidence on each candidate includes the delivery measurements, approval IDs and applicable ceilings. The CLI prints the complete plan in JSON. The release evaluator runs alongside the agent.

- `contracts.py` reads the supported signed quote formats. A combined option names every indivisible line and its projected qualifying and review counts. Two options sharing a placement cannot be bought together. A change in the local or account-wide limit changes the feasible options without changing the solver.
- `candidates.py` separates historical merit from eligibility. Split deliveries can be pooled only on a supported common assignment with matching review windows. The rate uses sums of underlying counts. Missing evidence or unresolved production clearance can block a placement even when the historical cost is low.
- `engine.py` ranks divisible spend by qualifying outcomes or net contribution per dollar inside the current budget and caps. It treats historical rates as a ranking signal for this decision. It flags buys above observed spend when no local or shared dollar cap is supplied. A positive unit capacity is converted to a whole-cent ceiling using the observed yield. Actual future volume can differ.
- When the caps form nested groups, moving a dollar to a better available placement improves the objective. Crossing groups can break this argument. Suppose A and B share a one-dollar scope, and A and C share a one-dollar group. A earns 10 per dollar, B and C earn 9 each. With two dollars available, greedy takes A and earns 10. B plus C earns 18. For crossing groups the solver enumerates fill orders. This is intended for the small supplied cases, with at most six client deliveries and one shared group. It is not a general-purpose large linear solver.
- Fixed blocks are compared by total projected return. A 71-dollar block for seven outcomes has a better rate than a 150-dollar block for eleven, but an exclusive volume purchase favors eleven. For signed combined options the solver enumerates subsets and checks both combined and market-specific rates using the supplied forecasts. Unsupported quote formats require review.
- `evaluation/allocation.py` independently recomputes feasibility from the filtered bundle and fresh measurements. It shares the terms interpreter and checks arithmetic and constraints independently of ranking. The benchmark reports exact funded placement sets, amount matches across the union of funded keys, remaining balances and detected violations. The scored run has no reference decisions. These checks cannot prove optimality or validate every natural-language interpretation.

## Experiment review

Inspect `--plan` for `comparisons`, `proposal` and the per-decision `scale_check`. The comparison engine answers three separate questions.

1. **Can the records be added?** The local reader in `experiments/semantics.py` looks for evidence of unique assignment across batches. A randomized split alone does not establish this. The engine also checks delivery IDs, scope, creative, dates, selected definitions, financial terms and review windows. An unsafe arm has no combined totals. Its measurements remain visible on individual candidates. A signed count correction replaces the earlier count through the measurement layer.
2. **Which arm clears the limit?** The engine sums spend and qualifying outcomes, then computes the objective. The pooled rate uses total events divided by total reviewed units. Deltas are the second arm minus the first in sorted arm ID order. Secondary differences use percentage points. A lower cost can still lose on the secondary requirement. Rollout caps and production approval apply separately.
3. **What can we attribute?** The engine compares the assignment record with cohort settings, catalog fields and recorded playback bounds. A matched randomized design can isolate one observed change. Multiple edits support a whole-ad comparison. Unknown randomization limits a usable comparison to descriptive results. Pending outcomes, conflicting controls and uninspected creative details limit conclusions. These labels describe the design and observed cohort. They provide no statistical significance or guarantee of future performance.

The local language reader recognizes limited wording and can miss paraphrases. Pass the same replacement `Interpreter` to `allocate` and `verify_plan` to supply an evidence-backed `Design`. The reader receives filtered assignment rows only. It cannot authorize spend or override conflicting scopes. `experiments/proposals.py` similarly separates trial intent and quotes from the arithmetic in `trials.py`. Unpriced ideas are drafts. Where price is the only supplied constraint, feasibility covers price alone. Timed quotes use full delivery days rounded up, followed by the reporting delay, with the start date as day zero. The estimated balance after a trial is hypothetical. Only current rollout reduces the actual balance.

`evaluation/experiments.py` checks membership, cited records, metric identities, contrasts, eligible leaders and quote feasibility without calling the comparison or trial calculators. The verifier shares interpretation inputs, so a mistaken interpretation can survive verification. The benchmark combines both dataset splits for experiment diagnostics and reports sample agreement separately.

For a buy above historical spend without a local dollar cap, the scale check reports the excess and the next eligible alternative. The break-even ratio is the alternative's historical yield divided by the selected placement's yield. If marginal yield falls below that fraction of the selected placement's historical yield, re-evaluate the next dollar. This assumes the alternative holds its own observed yield.
