# Campaign evidence, allocation, experiments and the visual pilot

Phases 1 through 4 use Python 3.11 and the standard library. Run these commands from the checkout root with the supplied `dataset/` beside `code/`. This repository intentionally excludes kickoff inputs and private logs. For a fresh checkout, put the official dataset there separately and use an existing Python 3.11 interpreter or create an environment with `py -3.11 -m venv .venv`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests -v
.\.venv\Scripts\python.exe -B code/pilot.py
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

## Experiment review

Inspect `--plan` for `comparisons`, `proposal` and the per-decision `scale_check`. The comparison engine answers three separate questions.

1. **Can the records be added?** The local reader in `experiments/semantics.py` looks for evidence of unique assignment across batches. A randomized split alone does not establish this. The engine also checks delivery IDs, scope, creative, dates, selected definitions, financial terms and review windows. An unsafe arm has no combined totals. Its measurements remain visible on individual candidates. A signed count correction replaces the earlier count through the measurement layer.
2. **Which arm clears the limit?** The engine sums spend and qualifying outcomes, then computes the objective. The pooled rate uses total events divided by total reviewed units. Deltas are the second arm minus the first in sorted arm ID order. Secondary differences use percentage points. A lower cost can still lose on the secondary requirement. Rollout caps and production approval apply separately.
3. **What can we attribute?** The engine compares the assignment record with cohort settings, catalog fields and recorded playback bounds. A matched randomized design can isolate one observed change. Multiple edits support a whole-ad comparison. Unknown randomization limits a usable comparison to descriptive results. Pending outcomes, conflicting controls and uninspected creative details limit conclusions. These labels describe the design and observed cohort. They provide no statistical significance or guarantee of future performance.

The local language reader recognizes limited wording and can miss paraphrases. Pass the same replacement `Interpreter` to `allocate` and `verify_plan` to supply an evidence-backed `Design`. The reader receives filtered assignment rows only. It cannot authorize spend or override conflicting scopes. `experiments/proposals.py` similarly separates trial intent and quotes from the arithmetic in `trials.py`. Unpriced ideas are drafts. Where price is the only supplied constraint, feasibility covers price alone. Timed quotes use full delivery days rounded up, followed by the reporting delay, with the start date as day zero. The estimated balance after a trial is hypothetical. Only current rollout reduces the actual balance.

`evaluation/experiments.py` checks membership, cited records, metric identities, contrasts, eligible leaders and quote feasibility without calling the comparison or trial calculators. The verifier shares interpretation inputs, so a mistaken interpretation can survive verification. The benchmark combines both dataset splits for experiment diagnostics and reports sample agreement separately.

For a buy above historical spend without a local dollar cap, the scale check reports the excess and the next eligible alternative. The break-even ratio is the alternative's historical yield divided by the selected placement's yield. If marginal yield falls below that fraction of the selected placement's historical yield, re-evaluate the next dollar. This assumes the alternative holds its own observed yield.

## Phase 5A visual pilot

The offline command above checks 13 manually inspected samples across six groups without sending data. PyAV supplies FFmpeg decoding and Pillow preserves original pixels when cropping. Neither library is needed for the Phase 1–4 decision engine. The pilot has no path into allocation.

- `vision/media.py` joins a filtered delivery to the ordered attachments in its catalog entry. A video requires segment evidence. Adjacent segments can be inspected continuously, gaps cannot. The frame at or after a requested time must start inside the same half-open window. Each citation keeps original PTS and time base, microseconds rounded only for display and protocol, segment IDs and source hash. A crop uses original pixel coordinates with exclusive right and bottom edges. Missing target text on one frame says nothing about the rest of the video.
- `vision/evidence.py` asks fixed visual questions. Only the selected pixels, controlled task instructions, sample indices and timestamps are sent. The model cannot call tools. Its transcription remains untrusted data. The parser rejects extra fields, reordered or missing samples, and invented timestamps. An observation can be uncertain. A matched timestamp alone cannot validate what is visible.
- `evaluation/visual_pilot.py` defines the inspection inputs. `evaluation/visual_reference.py` holds separate visual inspection notes for scoring only. The pilot checks title overlays in two served windows, guide editions, a bilingual sign, a postal code before and after a proposed crop, a price with its line requirement and three carousel cards. The crop is a hypothetical edit. The reference is a small review set without independent human adjudication.
- The factual score counts one target transcription or absence check and one main object per validated sample. Matching ignores case, whitespace and trailing periods or colons. A positive transcription or object that disagrees with the reference counts as unsupported for this diagnostic. This strict comparison can penalize valid variants. Grounding requires the reference text or absence at the correct original frame. Report valid live response groups over attempted groups separately from accuracy. Rejections, skipped groups and missing usage have no invented scores. Cached results contribute to factual checks only. Total tokens come from the provider and can include reasoning.

An exploratory Windows en-US OCR pass on the 13 original PNG inputs recovered four of the nine positive targets as exact case-insensitive substrings after whitespace normalization. It missed both video titles, the bilingual sign, the postal code and the price. Negative samples were excluded because untargeted OCR cannot establish absence. This local check is separate from the provider benchmark and requires no runtime OCR dependency.

### Optional free pilot

Use local environment variables or a private UTF-8 `code/.env` following `code/.env.example`. The loader looks up only the four pilot settings, first in the process environment, then in `code/.env`, then in the repository root `.env`. An explicitly empty setting overrides lower-priority files. Quoted values, full-line comments and whitespace-separated inline comments are supported. The loader never executes shell syntax, expands references or exports secrets. Keep the template empty of keys and exclude local files from any submission archive.

Confirm free access, remaining quota, provider data terms and disabled billing for the selected account before enabling requests. The program cannot inspect your billing settings. Leave the limit at zero if unsure. Do not paste keys into shell commands or traces.

1. For Google, provide `GEMINI_API_KEY`, set `VISION_FREE_PROVIDER=gemini` and start with `VISION_REQUEST_LIMIT=1`. Run `python code/pilot.py --provider gemini --probe`.
2. For NVIDIA, provide `NVIDIA_API_KEY`, set `VISION_FREE_PROVIDER=nvidia` and start with the same one-request limit. Run `python code/pilot.py --provider nvidia --probe`.
3. Recheck remaining quota before increasing the per-invocation cap. Six groups require at most six live attempts in a run. Successful groups are reused from `.vision-cache/`. The cap resets on a new invocation. Zero permits cached reads only. The CLI uses no retries, spaces live groups by ten seconds and stops live requests after a failure. The adapter allows at most two optional retries on selected gateway errors, each charged against the cap. Rate limits and ambiguous timeouts stop the run. No fallback model or paid route is configured.

Each probe uses one uncached guide crop, checks the full response contract, reports usage and discards its temporary cache. Omit `--probe` to benchmark the six groups. A local configuration rejection consumes no request. The CLI reports fixed error categories for authentication, quota, model access, request format, transport, response safety and validation. It never prints request headers, raw server errors or generated text. Failed groups produce a nonzero exit code. Skipped groups are excluded from accuracy and live usage. NVIDIA receives additional JSON wrapper instructions because the endpoint uses prompted JSON. Both providers must pass identical field and timestamp checks.

Use the same frames for both providers first. Optional `--native` also sends a silent MP4 of the relevant continuous served interval for context. The provider must still return observations for the exact local frames. This mode has a distinct cache key. Audio and independent event localization are outside this pilot.

The cache includes the model ID, prompt and schema, extraction version, file and pixel hashes, delivery, attachment, played segments, timestamps, region and optional clip hash. Only validated observations and usage are stored, never placement approval. Keep this local cache outside submission archives. Model aliases can change upstream, so invalidate the cache before comparing new provider revisions.

The [Gemini model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) and [pricing](https://ai.google.dev/gemini-api/docs/pricing) identify the Flash candidate. [NVIDIA's original 12B endpoint](https://build.nvidia.com/nvidia/nemotron-nano-12b-v2-vl/build) is deprecated. The separate [Nano Omni candidate](https://build.nvidia.com/nvidia/nemotron-3-nano-omni-30b-a3b-reasoning/build) uses prompted JSON with local validation. These catalog entries do not establish account access or measured model quality.

## Phase 5B creative inspection

Run these commands from the repository root with the project environment. All three are offline.

```powershell
python code/creative_review.py
python code/creative_review.py --case case_216
python code/creative_review.py --replay
```

The first command plans every scored request without making model calls. The second shows the catalog checks, evidence IDs and inspection tasks for one request. Replay reads local validation results only. A clean checkout will have no cached experiment results.

**Planning.** `vision/planning.py` uses the filtered delivery, eligible scope, selected limit IDs from measurement, request and experiment notes. It reads the catalog before scheduling media. Script, CTA, attachment count and documented playback span can answer some questions locally. A Latin script alone cannot identify English. A confirmed structural conflict such as a gallery in a single-image placement is marked contradicted. Text routing is heuristic. A missing task does not grant clearance.

The dry run counts requests with a catalog check as creative-dependent, including copy comparisons. Visual tasks are counted per delivery, attachment, crop, window and set of questions. The cold-cache estimate groups equivalent tasks across placements. It assumes one call each, 50 seconds per call and serial execution. The refinement estimate adds at most one targeted follow-up per distinct task. Neither estimate includes retry delays, local decoding, independent verification, service outages or quota waits.

**Observation.** `vision/inspection.py` sends only controlled questions and local pixels. A still or restricted crop travels alone. A video request contains frames from one continuous played interval. The first search samples three equal time bins. A second pass can inspect gaps or edges. Still refinement uses a native-pixel subregion, never expanding outside a restricted crop. The model indexes frames without seeing their timestamps. The decoder supplies the original PTS and time base. Unobserved moments remain unknown.

The local SQLite journal under `.vision-cache/` keeps validated visual facts and usage. The identity includes asset and pixel hashes, exact sample locations and window, crop, question set, method, extraction version, model and prompt. The case, business rule and expected title are omitted deliberately. A cache hit binds the same raw facts to the new task and reevaluates its interpretation. A model alias may change upstream. Invalidate old observations before comparing model revisions.

**Interpretation.** `vision/review.py` reports observed, insufficient or uncertain evidence. Observed means that a model supplied a claim with a location. It does not certify the claim or establish that separately reported features occurred simultaneously. Different claims about the same pixels remain uncertain. An optional, independently budgeted NVIDIA session can investigate unresolved evidence. It cannot override disagreement or substitute automatically for a failed Gemini service. No inspection changes a budget.

**Optional live inspection.** After confirming free access and available quota, set the Gemini selection and a small cap as described above. Run `python code/creative_review.py --case case_216 --job review-1`. The job name is a local accounting label. Reuse it on restart. A new name starts a new budget. A zero cap permits only cached work. The program records an attempt before contacting the provider. An interrupted request remains charged against the cap. Repeating the job reuses completed observations. The optional `--retry` permits one delayed retry on a gateway error, charged to that same cap. Throttling and ambiguous timeouts stop further live requests. Protect the journal like other local diagnostics and leave it out of submissions.

**Validation.** `evaluation/isolation.py` compares the cached grouped postal questions with separate requests for the restricted crop and the original. `evaluation/event_search.py` searches both served windows without expected titles or preselected witness timestamps. It scores returned claims against separately reviewed positive intervals. Finding a witness inside an interval cannot establish exact onset, offset or full-window absence. These small tests measure different tasks from the Phase 5A fixed-frame benchmark.

Use a separate checkout for upstream updates. The official repository and this private implementation have unrelated Git histories. Merging the official branch would import the supplied data into project history.
