# Campaign decision agent

**HackerRank Orchestrate · December 2026**  
Python 3.11 · SQLite · PyAV · Pillow

Which ad should get the next dollar? In the Los Angeles pickup campaign, the approved ad had an 8.91% cancellation rate against an 8% limit. The other local ad passed the limit but showed the wrong product. The agent left all $135 unallocated.

This project makes that decision for 500 requests across 30 campaigns. Each answer includes the placements to fund, money to hold back, the evidence behind both choices and a follow-up test when the client asks for one.

[Run the agent](#quick-start) · [Follow one decision](#follow-one-decision) · [Architecture](#architecture) · [Evaluation](#evaluation) · [Reproduce the checks](#reproduce-the-checks)

## Quick start

Extract `code.zip` into **code/** beside the original **dataset/** folder. The archive contains `solution.py` at its root. From a source checkout, supply the same unmodified kickoff dataset. The request CSV alone is insufficient because the agent also reads briefs, eight SQLite databases and local media.

Run all commands from the parent of `code/` and `dataset/`. Install the two pinned dependencies once. The scored run works offline without API keys.

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 code/solution.py
```

**macOS or Linux**

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r code/requirements.txt
.venv/bin/python -B -X utf8 code/solution.py
```

**One-command reproduction** with the environment active

```bash
python -B -X utf8 code/solution.py
```

This replaces `output.csv` in the current directory and writes the reports below. To keep the original files untouched, run `python -B -X utf8 code/solution.py --dataset dataset --output replay.csv --reports replay_reports` instead.

| Output | What to inspect |
| --- | --- |
| `output.csv` | One row per scored request, eight columns, UTF-8 and LF line endings |
| `code/evaluation/evaluation.md` | One verdict per case, the checks behind it and any unresolved decisions |
| `code/evaluation/traces/scored.jsonl` | Retrieved and excluded records, constraints, creative evidence, claims and a digest of each row |
| `code/evaluation/usage_report.md` | CSV hash, fresh model usage and the cost of acquiring reused observations |

## Follow one decision

With the environment active, run this command to inspect Samsung's California renewal.

```bash
python -B -X utf8 code/cli.py analyze case_216 --trace
```

The client wants the cheapest retained Fold8 order, a return rate of at most 10% and a visible “Samsung presents” opening. Two California ads point to the same video file. The placement determines which part a viewer saw.

![Two edits from one video. The approved opening appears at 0.876 seconds in the first edit. The other edit starts at 7.8 seconds.](docs/playback.svg)

| Placement | Historical cost per order | Return rate | Decision |
| --- | ---: | ---: | --- |
| `ad_195` · California | $775.44 / 93 = $8.34 | 28 / 427 = 6.56% | Fund $160. The opening is visible inside the served window. |
| `ad_194` · California | $775.44 / 69 = $11.24 | 40 / 536 = 7.46% | Hold. The required opening remains unverified. |
| `ad_45` · Texas | $898.47 / 162 = $5.55 | 72 / 927 = 7.77% | Exclude. Texas falls outside the eligible market. |

To check the answer, start with `ad-limit_783` and `ad-limit_784`, then compare `delivery_2083` with `delivery_2084`. The first edit cost $2.90 less per retained order in this cohort. The two playback windows show different material, so this result cannot isolate the effect of a single scene.

A reviewer can still flag an unresolved alternative while funding a verified placement. This is why a case can show both **$160 funded** and **REVIEW**.

## Architecture

![Request and evidence feed business rules, creative review and measurement. Allocation and rendering precede the audit and release of results.](docs/architecture.svg)

The diagram groups responsibilities. In the implementation, [CampaignAgent.answer](solution.py) accepts a case ID and returns one CSV-ready record. The batch runner supplies a [report observer](evaluation/report.py) that audits each answer before the temporary CSV replaces the destination. Calling `answer()` alone returns a row without running the batch observer.

| Stage | Decision and implementation |
| --- | --- |
| Retrieve | [Retrieval](retrieval/evidence.py) builds a case-specific bundle. Reports must be published by `as_of`. Limits must also be effective. A later decision deadline never extends the cutoff. |
| Interpret | [Business rules](business.py) and [semantic interpretation](semantic.py) resolve shared limits, creative requirements and experiment targets. A new ceiling needs supporting text, amount, date and applicable ads. |
| Check the creative | [Eligibility](vision/eligibility.py) matches the delivered attachment, crop, caption and playback window to the applicable approval. Missing a cue in sparse frames leaves it unverified. |
| Measure | [Report selection](measurement/selection.py) reconciles definitions, corrections and reporting windows. [Measurements](measurement/engine.py) retain the counts behind each rate. A confirmed zero differs from a pending or unavailable result. |
| Allocate | [Allocation](allocation/engine.py) compares feasible placements, applies shared caps and capacity, and records why money was withheld. Creative approval cannot override a financial limit. |
| Explain and check | [Presentation](presentation.py) renders claims and citations. [Audit](evaluation/scored.py) checks the row against the plan and its sources. |

### Why the optimizer sometimes enumerates options

For divisible spend with nested caps, the engine ranks eligible placements by outcome yield or net contribution per dollar. Overlapping caps can make a locally attractive choice block two better purchases. The solver tries alternative fill orders for these small cases and enumerates compatible fixed packages.

In `case_54`, $71 buys seven projected outcomes and $150 buys eleven. Only one booking can be purchased. The cheaper option wins on efficiency. The larger one wins on the client's objective of total volume. Historical yields are estimates, and returns can decline as spend increases.

### How comparisons influence a plan

[Experiment analysis](experiments/comparison.py) checks assignment, audience overlap and reporting windows before combining deliveries. When pooling is supported, it sums counts and spend before calculating rates. An overlapping or unverified roster can block pooling.

A randomized comparison with one isolated change can support a claim about that element. Several simultaneous edits support at most a comparison of the delivered ads. Observational or pending results limit what we can conclude. [Proposals](experiments/proposals.py) identify the requested variant, the single change and the conditions for switching. Future test costs stay separate from today's rollout.

### Where AI contributes

**Scored mode.** The batch entry point constructs the agent without live providers. It reuses [reviewed visual facts](vision/observations.py) from local inspection and prior model calls. Media identity, crop and playback bounds determine which facts apply. The agent evaluates eligibility again for each placement. The reviewed index is specific to the supplied media.

**Research mode.** The Python API accepts optional `semantic_provider` and `sessions` arguments. These enable targeted language and visual inspection. Setting environment variables alone does not inject them into the batch writer. The provider controls are `VISION_FREE_PROVIDER` and `VISION_REQUEST_LIMIT` (default zero). Keep credentials local. External responses may vary, time out or fail validation.

In a separate NVIDIA pilot, a modified request expressed a $95 shared limit in unfamiliar language. Validating the extracted rule changed the proposed spend from $125 to $95. This was a controlled test on a modified input. The original `case_82` has a $110 limit. A missed rule remains a risk in offline mode.

## Evaluation

Start with the evidence behind a decision. An existing citation ID alone cannot establish that a claim is true.

```mermaid
flowchart TD
    A[Rendered row and case evidence] --> B{Source, arithmetic and policy checks pass?}
    B -->|No| C[FAIL]
    C --> D[Stop CSV replacement]
    B -->|Yes| E{Unresolved alternatives?}
    E -->|Yes| F[REVIEW]
    E -->|No| G[PASS]
    F --> H{All expected IDs in order and no failures?}
    G --> H
    H -->|Yes| I[Publish CSV and save reports]
    H -->|No| D
```

[Financial verification](evaluation/allocation.py) recomputes feasibility. [Experiment checks](evaluation/experiments.py) inspect arm membership, pooling and trial costs. [Claim checks](evaluation/claims.py) look for unsupported approvals, guarantees and other inconsistencies. A **REVIEW** row passes the implemented checks but has unresolved evidence. **FAIL** or incorrect case coverage prevents the batch writer from replacing the CSV.

The verifier shares some evidence interpretation and visual annotations with the agent. Both can miss the same misunderstanding. These checks establish consistency within the implemented rules. Hidden decision accuracy and global optimality remain unknown.

### Recorded results on the supplied release

| Check | Result | Interpretation |
| --- | ---: | --- |
| Worked allocations and unallocated balances | 37/37 | All worked plans matched, including 59/59 funded amounts. |
| Worked measurements | 270/270 primary, 206/206 numeric secondary | The remaining 64 secondary values were correctly null. Numeric tolerance was 0.005 in the reported unit. |
| Primary citation sets | 269/270 | In `case_01`, the agent also cites `outcome-report_08` for the measured outcome. |
| Paired requests | 171/171 with different visible evidence | Identical question text can lead to different measurements. A cap can still keep the allocation unchanged. |
| Scored decisions | 466 PASS, 34 REVIEW, 0 FAIL | 500 cases. Seven reviews withheld the entire budget. |
| Spend | $62,074 funded, $8,062 held | 344 full allocations, 145 partial allocations and 11 full holds. |
| Creative clearance | 63 approved, 41 rejected, 31 unverified | 135 deliveries needed clearance. The integrated plan changed 57 cases versus the baseline. |
| Model usage | 0 fresh calls, $0 incremental API cost | Reviewed evidence reused seven historical calls totaling 17,354 provider-reported tokens. |

## Reproduce the checks

Run these commands with the virtual environment active. The release run passed 134 tests.

```bash
python -B -m unittest discover -s code/tests
python -B code/benchmark.py
python -B -X utf8 code/solution.py --output replay.csv --reports replay_reports
python -c "from pathlib import Path; import hashlib; print(hashlib.sha256(Path('replay.csv').read_bytes()).hexdigest())"
```

Expected CSV SHA-256 for the supplied dataset and this offline release

```text
721e3ad4da8cc61f646040e897413f34845364e74a227c344e02f99395f238cc
```

The benchmark and `main.py --plan` expose the conservative allocation baseline ($54,294 funded). Use `solution.py` for the integrated result ($62,074). The $7,780 difference measures a change in spending, not a demonstrated increase in returns. Runtime and report timestamps can vary.

### Explore the archive

```bash
python code/cli.py
python code/cli.py campaigns
python code/cli.py search Cursor
python code/cli.py analyze case_82 --json
python code/cli.py analyze case_513 --trace
```

In the interactive report, use **e** for citations, **t** for the trace and **j** for JSON. Try `case_82` to see a shared cap, or `case_513` for the pickup decision at the top of this guide.

**Scope of the demo.** Custom questions reuse a template's existing evidence. Keep its original cutoff because editing the date does not rebuild the historical bundle. Use the scored API for decisions that require the full retrieval path, including peer creative lookup. A peer's ad can suggest a test, but audience differences limit direct comparisons. New archives must follow the kickoff schema.
