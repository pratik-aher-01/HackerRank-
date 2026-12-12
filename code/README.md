# Evidence retrieval, measurement and allocation

Phases 1 through 3 use Python 3.11 and the standard library. Run these commands from the checkout root with the supplied `dataset/` beside `code/`. This repository intentionally excludes kickoff inputs and private logs. For a fresh checkout, put the official dataset there separately and use an existing Python 3.11 interpreter or create an environment with `py -3.11 -m venv .venv`.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests -v
.\.venv\Scripts\python.exe -B code/benchmark.py
.\.venv\Scripts\python.exe -B code/main.py case_164
.\.venv\Scripts\python.exe -B code/main.py case_164 --trace
.\.venv\Scripts\python.exe -B code/main.py case_323 --metrics
.\.venv\Scripts\python.exe -B code/main.py case_293 --plan
```

Use `python3` in place of the Windows executable on Linux or macOS. The inspection CLI writes JSON to stdout. Dates use ISO format and decimals are strings to retain their precision. No command generates a submission.

## Data flow

- `models.py` defines immutable request, brief, source and bundle records. Missing rows appear as empty collections. A zero is a measured value. A null count with an expected settlement remains pending even after that date until a separate published result supplies a value. A missing count without a settlement date is unavailable. Snapshot status describes the reported field only. Phase 2 must still check measurement definitions and full observation windows.
- `retrieval/archive.py` opens eight read-only SQLite files and reads requests and briefs. Its raw getters can return future records. Keep the raw archive inside retrieval. The shared catalog and briefs are cached by ID.
- `retrieval/evidence.py` builds a decision bundle with `build_evidence_bundle(archive, case_id)`. Use `retrieve_with_trace` for evaluation. Only the bundle should reach decision logic. The trace records tool inputs, considered IDs, missing information and exclusions. Comparison assignments use the composite comparison, arm and delivery key.
- The cutoff includes the request date. A limit must be both published and effective by then. The decision deadline does not extend the evidence window. All visible snapshots remain separate. A published earlier record can later be superseded. Ineligible scopes remain available for explaining rejected options. The scope reason describes the supplied flag or zero cap without inferring the client's motivation.
- Peer records require a matching campaign and a scope without a client case. Explicit delivery references narrow the lookup. Otherwise a named brand in the request selects candidate peer records. A matching brand alone does not establish comparability.
- `evaluation/reference.py` reads worked plans only for offline checks. It validates cited IDs against visible sources, observed client placements, scope budgets and single applicable ad caps. It does not verify prose, select competing limit versions or score predictions. `PlanFacts` exposes order-independent decision fields and numeric values.
- `evaluation/pairs.py` groups scored rows by every input field except the case ID. It compares multisets of visible records with local IDs removed, preserving ad IDs and placement relationships. Different evidence does not imply different allocations.
- `benchmark.py` times opening the archive and retrieving all bundles with traces separately. Sample validation and pair comparison run outside the retrieval timer. The scored evaluator and usage reports remain for later phases.

## Measurement and verification

`measurement.measure(bundle)` evaluates each client delivery separately, including ineligible deliveries for audit. Never sum competing snapshots. A scope can have several deliveries of one ad, and pooling those deliveries requires an assignment review. The CLI prints exact ratios as strings such as `11183/1300`. Monetary inputs use Decimal. The only intentional rounding in decision logic is the required floor for fixed bookings.

- `measurement/selection.py` checks event, stage, definition and report authority before ordering compatible versions. A pending review can supersede a previously measured rate. If two definitions cannot be reconciled the observation is unavailable and the conflict is recorded.
- `measurement/terms.py` interprets a limited set of explicit terms. A future interpreter can be passed as the second argument to `measure`. It receives the filtered bundle, one delivery and its selected limit and returns a Terms record. Ambiguous terms belong in its flags. The default interpreter does not read arbitrary contract language reliably.
- `measurement/engine.py` records the inputs, source IDs, explanations and rejections for each metric. A reported count of zero yields zero volume and undefined cost per outcome. A partial rate cannot prove compliance. A monetary ceiling applies before other placements use shared funds. Fulfillment capacity stays in its original unit. Neither a ceiling nor a confirmed measurement authorizes spend.
- `evaluation/verify.py` checks source relationships and arithmetic identities using the underlying counts and spend. For a projected count it checks both inequalities around the floor. It accepts the interpreted business terms as inputs, so arithmetic verification alone cannot validate an interpretation.
- `evaluation/metrics.py` compares the placements actually covered by worked examples. Numerical tolerance is 0.005 in the reported unit. Nulls, statuses, inclusive limit checks and exact report IDs in the cited source set are measured separately. Pair diagnostics compare unordered values and states across all deliveries. A change in an ineligible delivery may affect this diagnostic without affecting a future plan.

## Allocation diagnostics

`allocation.allocate(bundle)` returns one internal plan with the funding or rejection reasons for every placement. The evidence on each candidate includes the delivery measurements, approval IDs and applicable ceilings. The CLI prints the complete plan in JSON. Only use the evaluation modules for offline checks.

- `contracts.py` reads the supported signed quote formats. A combined option names every indivisible line and its projected qualifying and review counts. Two options sharing a placement cannot be bought together. A change in the local or account-wide limit changes the feasible options without changing the solver.
- `candidates.py` separates historical merit from eligibility. Split deliveries can be pooled only on a supported common assignment with matching review windows. The rate uses sums of underlying counts. Missing evidence or unresolved production clearance can block a placement even when the historical cost is low.
- `engine.py` ranks divisible spend by qualifying outcomes or net contribution per dollar inside the current budget and caps. It treats historical rates as a ranking signal for this decision. It flags buys above observed spend when no local or shared dollar cap is supplied. A positive unit capacity is converted to a whole-cent ceiling using the observed yield. Actual future volume can differ.
- When the caps form nested groups, moving a dollar to a better available placement improves the objective. Crossing groups can break this argument. Suppose A and B share a one-dollar scope, and A and C share a one-dollar group. A earns 10 per dollar, B and C earn 9 each. With two dollars available, greedy takes A and earns 10. B plus C earns 18. For crossing groups the solver enumerates fill orders. This is intended for the small supplied cases, with at most six client deliveries and one shared group. It is not a general-purpose large linear solver.
- Fixed blocks are compared by total projected return. A 71-dollar block for seven outcomes has a better rate than a 150-dollar block for eleven, but an exclusive volume purchase favors eleven. For signed combined options the solver enumerates subsets and checks both combined and market-specific rates using the supplied forecasts. Unsupported quote formats require review.
- `evaluation/allocation.py` independently recomputes feasibility from the filtered bundle and fresh measurements. It shares the terms interpreter and checks arithmetic and constraints independently of ranking. The benchmark reports exact funded placement sets, amount matches across the union of funded keys, remaining balances and detected violations. The scored run has no reference decisions. These checks cannot prove optimality or validate every natural-language interpretation.

Use a separate checkout for upstream updates. The official repository and this private implementation have unrelated Git histories. Merging the official branch would import the supplied data into project history.
