# Campaign Decision Agent

> An intelligent marketing agent that answers one fundamental question — where should the next advertising dollar go?

![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-4285F4?style=for-the-badge&logo=googlegemini&logoColor=white)
![NVIDIA](https://img.shields.io/badge/NVIDIA-76B900?style=for-the-badge&logo=nvidia&logoColor=white)

**Built for HackerRank Orchestrate — December 2026**

[Overview](#overview) · [Architecture](#system-architecture) · [Features](#key-features) · [Quick Start](#quick-start) · [Results](#evaluation-results) · [Documentation](code/README.md)

---

## Overview

Marketing teams often face a difficult decision. One advertisement generates more clicks, another produces more confirmed orders, and a third appears profitable but violates a business restriction.

Which one deserves the next investment?

Campaign Decision Agent is a hybrid AI system that analyzes historical advertising performance, interprets business requirements, examines visual creatives and recommends evidence-backed budget allocations.

The system combines multimodal AI, mathematical optimization and independent evaluation to make reliable and explainable marketing decisions.

It can also recommend withholding the entire budget when available evidence does not justify further spending.

## Project Highlights

| Metric | Result |
|---|---:|
| Marketing campaigns | 30 |
| Scored requests processed | 500 |
| SQLite databases | 8 |
| Image assets | 60 |
| Video assets | 28 |
| Automated tests passed | 134 |
| Worked allocation agreement | 37/37 |
| Evidence references generated | 8,732 |
| Detected financial violations | 0 |
| Reproducible offline execution | Supported |

## System Architecture

![Campaign Decision Agent Architecture](code/docs/architecture.svg)

The application follows a modular architecture with two entry points.

- **Interactive CLI** for exploring campaigns and individual marketing decisions.
- **Batch execution** for processing the complete dataset and generating structured predictions.

Both interfaces share the existing `CampaignAgent` for standard request analysis.

```mermaid
flowchart TD
    A[Marketing Request] --> B[Evidence Retrieval]
    B --> C[Temporal Filtering]

    C --> D[Semantic Interpretation]
    C --> E[Multimodal Inspection]
    C --> F[Financial Measurement]

    D --> G[Eligibility and Constraints]
    E --> G
    F --> G

    G --> H[Budget Optimization]
    H --> I[Experiment Analysis]
    I --> J[Recommendation Generation]

    J --> K[Independent Evaluation]
    K --> L[Output CSV]
    K --> M[Execution Traces]
    K --> N[Evaluation Reports]
```

## Key Features

### 01. Temporal Evidence Retrieval

Historical decisions must reflect the information available at the time they were made.

The retrieval engine collects relevant campaign records while filtering future publications, ineffective restrictions and unavailable measurements.

- Read-only SQLite access
- Case-specific evidence retrieval
- Publication and effective-date validation
- Evidence provenance tracking
- Conflicting report reconciliation
- Cross-case isolation

During evaluation, 249 records were excluded across 201 scored requests because of temporal restrictions.

### 02. Hybrid AI Reasoning

The system separates semantic interpretation from financial enforcement.

| AI-assisted interpretation | Deterministic computation |
|---|---|
| Natural-language requirements | Financial calculations |
| Creative understanding | Budget conservation |
| Ambiguous restrictions | Spending limits |
| Visual observations | Eligibility enforcement |
| Experiment interpretation | Mathematical optimization |

This architecture allows AI to interpret complex information while keeping financial decisions verifiable and reproducible.

### 03. Multimodal Creative Intelligence

The agent supports visual inspection of advertisements through image processing, video frame extraction and multimodal AI.

Capabilities include:

- Image and video understanding
- Timestamp-specific frame extraction
- Playback-window verification
- Creative approval validation
- Multiple attachment handling
- Content-based observation caching
- Crop and visual variant isolation

#### Example — Samsung Galaxy Z Fold8

Two advertisements referenced the same original video but displayed different playback windows.

![Samsung Playback Window Analysis](code/docs/playback.svg)

The client required the approved opening containing “Samsung presents” to be visible in the delivered advertisement.

| Parameter | Ad 195 | Ad 194 |
|---|---:|---:|
| Playback window | 0–5.2s | 7.8–12s |
| Historical spend | $775.44 | $775.44 |
| Qualifying orders | 93 | 69 |
| Cost per order | $8.34 | $11.24 |
| Return rate | 6.56% | 7.46% |
| Creative eligibility | Approved | Unverified |
| Recommended allocation | $160 | $0 |

The agent verified the mandatory introduction at approximately 0.876 seconds and recommended funding the eligible advertisement.

### 04. Constraint-Aware Budget Optimization

The optimizer selects an appropriate allocation strategy based on the structure of each business problem.

| Strategy | Purpose |
|---|---|
| Greedy ranking | Divisible budgets and eligible placements |
| Block enumeration | Mutually exclusive booking alternatives |
| Package enumeration | Combined bookings and overlapping restrictions |

The optimization engine supports three primary objectives:

- Minimize cost per qualifying outcome.
- Maximize confirmed outcomes.
- Maximize net contribution.

All recommendations respect applicable spending limits, eligibility conditions, financial restrictions and available evidence.

### 05. Financial Measurement Engine

The financial engine uses Python's `Decimal` and `Fraction` types for precise calculations.

**Cost per outcome**

$$
CPO = \frac{Total\ Spend}{Qualifying\ Outcomes}
$$

**Secondary metric rate**

$$
Rate = \frac{Observed\ Events}{Reviewed\ Population} \times 100
$$

**Net contribution**

$$
Net = Outcomes \times (Value - Incentive) - Spend
$$

Incentive deductions are applied only when required by the measurement definition.

**Budget conservation**

$$
Budget = \sum_{i=1}^{n} Allocation_i + Unallocated
$$

The system distinguishes confirmed, pending, projected, unavailable and zero-valued measurements.

### 06. Experiment and Causal Analysis

Historical performance differences do not automatically establish causation.

The experiment engine evaluates:

- Randomization and assignment validity
- Audience contamination
- Duplicate observations
- Reporting and settlement windows
- Controlled creative variables
- Experiment pricing and feasibility
- Strength of causal evidence

It also proposes follow-up A/B tests with controlled variables, measurable success criteria and explicit prerequisites.

### 07. Independent Evaluation

Every generated recommendation passes through an evaluation workflow.

```mermaid
flowchart TD
    A[Generated Decision] --> B[Evidence Verification]
    B --> C[Financial Validation]
    C --> D[Constraint Verification]
    D --> E[Creative and Experiment Checks]
    E --> F[Claim Validation]
    F --> G{Evaluation Verdict}

    G --> H[PASS]
    G --> I[REVIEW]
    G --> J[FAIL]
```

| Verdict | Meaning |
|---|---|
| PASS | Implemented validation checks passed |
| REVIEW | Evidence remains unresolved or requires further investigation |
| FAIL | A validation or consistency violation was detected |

The evaluator examines source relationships, measurement identities, budget balances, creative approvals, experimental claims and output integrity.

## Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python 3.11 |
| Database | SQLite |
| Semantic intelligence | Gemini and NVIDIA models |
| Multimodal intelligence | Vision-language models |
| Video processing | PyAV / FFmpeg |
| Image processing | Pillow |
| Financial arithmetic | Decimal and Fraction |
| Optimization | Greedy ranking and enumeration |
| Content identification | SHA-256 |
| Testing | Python unittest |
| Interface | Interactive CLI |
| Output format | CSV, JSON, JSONL and Markdown |

## Project Structure

```text
HackerRank-/
│
├── code/
│   ├── allocation/          # Budget optimization
│   ├── evaluation/          # Validation and benchmarking
│   ├── experiments/         # Experiment reasoning
│   ├── measurement/         # Financial calculations
│   ├── retrieval/           # Evidence collection
│   ├── vision/              # Multimodal intelligence
│   ├── tests/               # Automated test suite
│   ├── docs/                # Architecture diagrams
│   │
│   ├── solution.py          # Main agent and batch execution
│   ├── cli.py               # Interactive terminal interface
│   ├── main.py              # Diagnostic entry point
│   ├── semantic.py          # Semantic interpretation
│   ├── business.py          # Business rule extraction
│   ├── models.py            # Data structures
│   ├── presentation.py      # Recommendation generation
│   ├── benchmark.py         # Performance benchmarks
│   ├── requirements.txt     # Dependencies
│   └── README.md            # Technical documentation
│
├── verify_release.py        # Release verification utility
├── .gitignore
└── README.md
```

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/pratik-aher-01/HackerRank-.git
cd HackerRank-
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux / macOS:

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
python -m pip install -r code/requirements.txt
```

### 4. Configure the dataset

The original challenge dataset is excluded from this repository.

Obtain the original kickoff dataset from the [HackerRank Orchestrate repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26) and place the complete `dataset/` directory beside `code/`.

The application requires the supplied CSV files, SQLite databases, campaign briefs and multimedia assets.

### 5. Launch the interactive CLI

```bash
python -B -X utf8 code/cli.py
```

## CLI Usage

| Command | Functionality |
|---|---|
| `python code/cli.py` | Launch interactive interface |
| `python code/cli.py status` | Inspect system configuration |
| `python code/cli.py campaigns` | Explore available campaigns |
| `python code/cli.py search Samsung` | Search marketing requests |
| `python code/cli.py analyze case_216` | Analyze an individual request |
| `python code/cli.py analyze case_82 --trace` | Display decision trace |
| `python code/cli.py analyze case_513 --json` | Generate structured JSON |
| `python code/cli.py --help` | Display available commands |

The interactive interface supports guided custom questions using existing campaign records as templates.

## Run the Complete Agent

```bash
python -B -X utf8 code/solution.py
```

The batch execution generates:

| Output | Description |
|---|---|
| `output.csv` | Marketing investment recommendations |
| `evaluation.md` | Individual evaluation verdicts |
| `usage_report.md` | AI model usage and cost accounting |
| `scored.jsonl` | Structured execution traces |

## Evaluation Results

### Automated testing

```bash
python -B -m unittest discover -s code/tests -v
```

### Benchmark execution

```bash
python -B code/benchmark.py
```

### Recorded performance

| Evaluation metric | Result |
|---|---:|
| Automated tests | 134/134 |
| Worked allocation agreement | 37/37 |
| Individual funded amounts | 59/59 |
| Worked primary numerical agreement | 270/270 |
| Worked secondary numerical agreement | 206/206 |
| Paired evidence changes detected | 171/171 |
| Scored requests processed | 500/500 |
| Internal PASS | 466 |
| Internal REVIEW | 34 |
| Internal FAIL | 0 |

### Budget allocation results

| Metric | Result |
|---|---:|
| Total available budget | $70,136 |
| Recommended investment | $62,074 |
| Unallocated budget | $8,062 |
| Fully funded requests | 344 |
| Partially funded requests | 145 |
| Fully withheld requests | 11 |
| Funded placements | 577 |

These results represent internal validation and worked-example agreement. Hidden evaluation accuracy remains unknown.

## Engineering Challenges

### Temporal data leakage

Identical marketing questions sometimes contained different applicable historical evidence.

The retrieval system uses publication dates, effective dates and request-specific cutoffs to prevent future information from influencing decisions.

### Cross-image information leakage

During a multimodal pilot, a model repeated text from an original image when analyzing its cropped version.

Isolating sensitive visual variants improved factual grounding in the observed experiment.

### Natural-language ambiguity

An unfamiliar spending restriction initially caused the deterministic interpreter to miss a financial ceiling.

A controlled NVIDIA inference experiment successfully identified the unfamiliar restriction and changed the proposed allocation from $125 to $95 after validation.

### AI hallucination prevention

Model-generated financial facts and business restrictions are validated against available evidence before they can influence authorization.

Unsupported recommendations remain unresolved.

## AI Usage and Reproducibility

The project supports two execution modes.

### Offline scored execution

- Deterministic financial calculations.
- Reviewed visual and semantic evidence.
- Historical model-derived observations.
- Zero fresh external inference calls.
- Reproducible CSV generation.
- No API credentials required for the supplied offline workflow.

### Optional live AI integration

- Gemini and NVIDIA provider support.
- Targeted semantic interpretation.
- On-demand multimodal investigation.
- Structured response validation.
- Configurable request limits.
- Provider failure handling and usage accounting.

Live inference requires explicit provider configuration and API integration through the agent's optional provider interfaces.

## Limitations

- The current implementation expects the original challenge dataset schema.
- Guided custom requests reuse existing case evidence and should retain the original evidence cutoff.
- Unfamiliar business instructions may require additional interpretation.
- Unseen creative assets may require fresh visual inspection.
- The evaluator shares some interpretation inputs with the production agent.
- Historical performance cannot guarantee future advertising returns.

## Documentation

For detailed implementation decisions, financial formulas, evaluation methodology, reproduction instructions and technical limitations, see the [Technical README](code/README.md).

## Author

**Pratik Rajesh Aher**

Artificial Intelligence & Data Science Engineering

[GitHub](https://github.com/pratik-aher-01) · [LinkedIn](https://www.linkedin.com/in/pratik-aher-513a0932a/)

---

Developed for HackerRank Orchestrate — December 2026.
