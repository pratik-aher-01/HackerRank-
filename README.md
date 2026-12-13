# Campaign Decision Agent

**Which ad should get the next dollar, and when should you keep it?**

This Python agent turns a marketing brief, historical results and the ads people actually saw into a budget recommendation. It tells you which placements to fund, how much to spend, what to hold back and which evidence would change the decision.

Built for **HackerRank Orchestrate · December 2026** by [Pratik Aher](https://github.com/pratik-aher-01).

[Quick start](#quick-start) · [Architecture](#architecture) · [Results](#results) · [Technical guide](code/README.md)

## One video, two decisions

Samsung had $160 to renew a California ad. The brief required the “Samsung presents” opening. Both candidates used the same video file, but viewers saw different parts of it.

![The first edit shows the required introduction at 0.876 seconds. The second starts at 7.8 seconds.](code/docs/playback.svg)

| California edit | Cost per retained order | Return rate | Recommendation |
| --- | ---: | ---: | --- |
| Opening sequence | $8.34 | 6.56% | Fund $160. The required introduction is visible. |
| Quick Share demo | $11.24 | 7.46% | Hold. The introduction could not be verified in this edit. |

Both passed the 10% return limit. The key design choice was to verify **the footage delivered to each placement**. Approving the source file once would have carried the same approval across both edits.

## Architecture

![How the agent retrieves evidence, checks business rules and creative approval, allocates the budget and audits its output](code/docs/architecture.svg)

The [interactive CLI](code/cli.py) and [batch runner](code/solution.py) share `CampaignAgent.answer()` for existing requests.

1. **Reconstruct the decision date.** [Retrieval](code/retrieval/evidence.py) reads the campaign brief and SQLite records. A correction published tomorrow cannot change today's recommendation.
2. **Check what can run.** [Business rules](code/semantic.py) and [creative review](code/vision/eligibility.py) connect each restriction to the relevant ad, audience, crop or video window.
3. **Decide where to spend.** The [optimizer](code/allocation/engine.py) ranks divisible spend by the client's objective and compares combinations for fixed bookings. It can leave the entire budget unspent.
4. **Explain and verify.** The [evaluator](code/evaluation/scored.py) checks the evidence, math, spending limits and [experiment design](code/experiments/proposals.py). Each case gets a verdict and a trace.

**Where AI fits.** The Python API supports Gemini and NVIDIA for ambiguous instructions and targeted media inspection. The reproducible batch run uses local rules and reviewed observations from earlier model calls and manual inspection. It makes zero fresh API calls. Python enforces the financial limits.

## Quick start

Use Python 3.11. The original [HackerRank kickoff dataset](https://github.com/interviewstreet/hackerrank-orchestrate-december26) is required and excluded from this repository. Place its intact `dataset/` folder beside `code/`. The CSV alone lacks the reports and media needed for a decision.

From the repository root, activate a virtual environment and run these commands.

```bash
python -m pip install -r code/requirements.txt
python -X utf8 code/cli.py analyze case_216 --trace
```

| Task | Command |
| --- | --- |
| Open the interactive menu | `python -X utf8 code/cli.py` |
| Find requests by keyword | `python code/cli.py search Cursor` |
| Inspect a case where the full budget was withheld | `python -X utf8 code/cli.py analyze case_513` |
| Generate all plans, verdicts and traces | `python -B -X utf8 code/solution.py` |
| Run the tests | `python -B -m unittest discover -s code/tests` |

The batch command writes `output.csv` and updates the reports in `code/evaluation/`. See the [technical guide](code/README.md) for Windows and Unix setup, separate replay paths and the expected output hash.

## Results

The release processed **500 requests across 30 campaigns**. Of $70,136 available across those independent scenarios, the agent recommended spending $62,074 and holding back $8,062.

| Check | Recorded result |
| --- | --- |
| Automated tests | 134 passed |
| Worked examples | 37/37 allocation plans and 59/59 funded amounts matched |
| Paired requests | All 171 pairs had identical questions but different available evidence |
| Internal evaluation | 466 passed · 34 flagged for review · 0 failed |
| Clean archive replay | Byte-identical predictions |

A review flag can mean one ad still lacks evidence while another is safe to fund. These verdicts measure the checks implemented here. They do not establish hidden-set accuracy.

## Limits

The interactive custom mode reuses an existing case's evidence. Keep its original cutoff when exploring a different budget. Unseen media and unfamiliar restrictions may need additional review. The [technical guide](code/README.md#evaluation) explains where the agent and evaluator share assumptions.
