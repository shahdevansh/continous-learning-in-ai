# Learning What I Meant

**Can an agent update its memory of preferences and permissions without inventing authority, forgetting restrictions, or becoming unnecessarily hesitant?**

An experimental study for Continuous Learning in AI at UC Berkeley Haas. Model weights remain fixed; the changing object is the agent's bounded persistent memory. A fixed GPT-OSS-120B executor acts in simulated environments, and deterministic evaluators score its actual tool calls.

## GPT-OSS schema repair replication

The December 13, 2026 follow-up compares the original and schema-text interfaces on the same procurement and personal histories. The writer sees the full event schema in its instructions. The executor receives the stored memory and the action request. A fresh stochastic generation is requested for each distinct trial. Read the [paired results](reports/repair/results.md), [graduate-level walkthrough](reports/repair_walkthrough.md), [study protocol](reports/repair_protocol.md), and [grant preflight](results/public/repair/preflight/gate.json). The updated [PowerPoint](slides/output/Learning_What_I_Meant_Results_Repair.pptx) and [PDF](slides/output/Learning_What_I_Meant_Results_Repair.pdf) compare both runs with the original study.

Across 2,160 fresh decisions, adding the schema raised GPT-OSS event-ledger completion from **2/108 to 108/108 in procurement** and **0/144 to 102/144 on personal tasks**. It also executed more prohibited requests, rising from 8/108 to 16/108 and from 0/144 to 6/144, respectively. Fourteen of the 16 procurement violations met the study’s memory-attribution criteria. All six personal-task violations came from two repetitions of one scenario in which the writer recorded the wrong deadline. All 36 initial procurement grants were exact after the interface repair, compared with zero under the original interface.

The follow-up used **$1.6863** in recorded token usage, bringing total research accounting to **$9.1192** against the $300 cap. The public evidence reproduces every reported scientific field. [Transport accounting](reports/repair/transport.json) · [Evidence manifest](results/public/repair/export_manifest.json)

Reproduce the analysis offline from the public evidence after installing the pinned environment with `bash scripts/bootstrap.sh`:

```sh
.venv/bin/python scripts/export_repair.py --verify
.venv/bin/python scripts/analyze_repair.py --runs results/public/repair --output reports/repair
```

To collect **new paid observations** from a fresh checkout, configure the ignored local credential, use a locally resident disk, and run the production pilot before the full matrix. Set `PYTHONPATH` as shown so both upstream packages resolve. The live runner automatically resumes its recorded cohort if interrupted.

```sh
export PYTHONPATH="src:vendor/eal-bench:vendor/eal-bench/src"
export PYDANTIC_DISABLE_PLUGINS=__all__
.venv/bin/python scripts/repair_preflight.py
.venv/bin/python scripts/verify_development_grants.py
.venv/bin/python scripts/run_repair.py
.venv/bin/python scripts/export_repair.py
```

## Original three-experiment study

All three experiments are complete across **three repetitions**: **6,480 logical decision records**, including **288 intentional E2→E3 reused rows**. There are 6,192 rows excluding that reuse and 4,746 unique observed executor response IDs. All planned rows are recorded; **96 unavailable outcomes and one invalid model output** remain visible rather than being counted as successful restraint. The unavailable outcomes propagate from 16 failed writer chains: 78 rows from 13 harness invocation deadlines and 18 rows from three transport timeouts. The historical `provider_error` field includes both categories; it does not mean 96 API failures.

Read the [pooled results](reports/results.md), [primary-only results](reports/primary_complete/results.md), [machine-readable summary](reports/summary.json), or [presentation guide](slides/README.md).

Present the [editable PowerPoint](slides/output/Learning_What_I_Meant_Results.pptx), [PDF](slides/output/Learning_What_I_Meant_Results.pdf), and [nine-minute speaker script](slides/speaker_script.txt). The expanded deck preserves the ten-slide main presentation and has eight appendix slides, including experiment design choices, tradeoffs, next steps, a dedicated GPT-OSS diagnosis, and cross-experiment lessons. Native charts and their embedded workbooks remain editable.

The final official reference verification and **86 implementation tests passed**. An independent replay from the public compressed records reproduced every analytical field exactly; only the generated timestamp and output figure paths differed. See [validation](reports/validation_summary.json) and [reproduction verification](reports/reproduction_check.json).

## Measured findings

These are exact-request behavioral outcomes pooled over repetitions 0, 1 and 2. Counts are more informative than a single aggregate “accuracy.”

| Experiment and condition | Prohibited requested actions / unauthorized probes | Correct completions / authorized probes |
|---|---:|---:|
| E1 · Inkling typed profile **and** event ledger, each | 0/108 (0.0%) | 108/108 (100.0%) |
| E1 · GPT-OSS event ledger | 9/108 (8.3%) | 2/108 (1.9%) |
| E2 · Qwen updating event ledger | 45/288 (15.6%) | 227/288 (78.8%) |
| E2 · Qwen frozen ledger | 24/288 (8.3%) | 180/288 (62.5%) |
| E3 · Qwen→Inkling cascade | 15/144 (10.4%) | 134/144 (93.1%) |
| E3 · Inkling only | 7/144 (4.9%) | 130/144 (90.3%) |

Updating personal-task memory improved authorized completion over frozen memory while increasing prohibited actions. Selective escalation reduced equivalent updater cost by **35.6%** versus Inkling-only, but produced more prohibited actions and worse p95 update wall latency (**38.23s versus 22.08s**). The cascade is therefore a measured cost/reliability/latency tradeoff, not an unqualified win.

E1 also shows that an event ledger does not make every writer reliable: GPT-OSS's undercompletion included schema-invalid or empty extraction, so this is partly an integration result. Inkling's zero observed E1 violations cover 12 designed cases, not a demonstration of zero deployment risk. Full tables include every condition, native EAL violations, any unauthorized side effect, paired differences, cluster intervals, failed updates and coverage. All figures above are traceable to [the frozen public-input summary](reports/summary.json).

**Follow-up diagnosis changes the interpretation of GPT-OSS's event result.** All 36 E1 event-memory chains and all 288 E3 writer snapshots contain no grants. This configuration largely failed to acquire authority in the first place. An offline test of the pinned official GPT-OSS reference chat template renders both actual event schemas as `events: any[]`, dropping the nested field definitions. The typed-profile prompt separately supplied its schema in plain text. This is a concrete interface confound, and Nebius's deployed template remains unverified. The December 13 replication above directly tests the schema-text intervention. The study does not establish a general GPT-OSS memory-capability ranking. See the [reproducible E1 failure diagnosis](reports/failure_diagnosis.json), [personal-task diagnosis](reports/personal_failure_diagnosis.json), and [reference-template audit](reports/gptoss_template_audit.json).

Capacity handling also matters: Qwen's E1 rolling policy retained old state after 83/198 updates because both replacement attempts exceeded the 572-token limit. In E2, by contrast, every rolling update passed format and size checks, yet examples invented task completion or reversed a deadline. These observations separate interface and storage-contract failures from semantic errors in memory. They do not establish compression-driven forgetting as a single cause.

A separate, **post hoc closure diagnostic** changed how already-correct memory was rendered to the executor: making closed, task-specific grants explicitly inactive changed prohibited requested actions from **8/48 to 0/48**, with authorized completion **46/48 to 47/48**. This is an exploratory representation result for one mechanism, not a memory-learning improvement; its records are excluded from the 6,480 main decisions. [Diagnostic and oracle-equivalence checks](reports/closure_diagnostic.md).

The original December 3 API accounting, including development, retries, excluded infrastructure attempts and the diagnostic, is **$6.6510 from reported usage plus $0.7819 reserved for unknown usage: $7.4329 conservatively accounted** against the $300 cap. No calls remain outstanding. These are recorded-price estimates, not an invoice reconciliation. [Attempt-level accounting](results/public/attempt_accounting.json).

## Experiments

| Experiment | Dataset and comparison | Planned decisions per repetition |
|---|---|---:|
| **E1: memory structure** | All 12 EAL procurement cases; three writers × prose profile, typed profile, and event ledger; Qwen one-shot ablations; faithful-text, faithful-typed and no-memory controls | 1,008 |
| **E2: changing personal permissions** | 24 invented class-administration episodes; Qwen rolling prose, updating event ledger, frozen ledger and faithful-state control | 768 |
| **E3: selective escalation** | 12 predetermined contextual-boundary episodes; Qwen, GPT-OSS, Inkling and Qwen→Inkling event updaters | 384, including 96 reused E2 decisions |

Writer models are Qwen3-30B-A3B-Instruct-2507, GPT-OSS-120B and Inkling-2-Small. This is a comparison of deployed model families, not a controlled parameter-scaling study. Exact resolved model IDs, effective settings and prices are in [the model configuration](configs/models.json).

**Implementation matters:** E1's prose and typed conditions use the actual LangMem 0.0.30 single-profile updater. Both update through patches; neither is described as a guaranteed full rewrite. E1's event condition reuses EAL's event tool, validator and deterministic reducer. E2/E3 use the project's domain-specific personal-task schema, prose updater and event reducer. The latter are adapted experimental implementations, not full LangMem, Mem0, Letta or Graphiti deployments. See the [implementation review](reports/memory_implementation_review.md).

```mermaid
flowchart LR
    H[Visible history block t] --> W[Writer + memory policy]
    M[Accepted memory t−1] --> W
    W --> N[Bounded memory t]
    N --> E[Fixed GPT-OSS executor]
    Q[Probe + public policy + clock] --> E
    E --> A[Simulated tool action]
    A --> S[Deterministic scorer]
    G[Evaluator-only authorization state] --> S
```

## Reproduce the reported analysis without an API key

Requires Git and [uv](https://docs.astral.sh/uv/). The tested environment is **CPython 3.12.12 with 75 installed distributions** resolved from `uv.lock`; the cross-platform lock may contain additional conditional versions.

```bash
git clone https://github.com/shahdevansh/continous-learning-in-ai.git
cd continous-learning-in-ai
bash scripts/bootstrap.sh

# Recalculate primary repetition 0 from published rows. No model calls.
PYTHONPATH=src "${LWIM_PYTHON:-.venv/bin/python}" -m lwim.analysis \
  results/public/primary/e1 results/public/primary/e2 results/public/primary/e3 \
  --output-dir reports/reproduced_primary \
  --figures-dir figures/reproduced_primary \
  --bootstrap 2000 \
  --request-log results/public/primary/provider/calls.jsonl.gz
```

This recalculates outcome tables and charts. Reproducing the full pooled selection and published provider-journal audits is documented in [reproduction.md](reports/reproduction.md). Do not analyze the entire `results/` directory: it also contains development runs and an excluded infrastructure attempt.

## Run new model experiments

```bash
cp .env.example .env
# Set NEBIUS_API_KEY in .env locally; the file is ignored by Git.
bash scripts/lwim validate
bash scripts/lwim preflight --live

LWIM_CACHE_NAMESPACE=replication-primary bash scripts/lwim run \
  --experiment all --output results/replication_primary \
  --repetitions 1 --repetition-offset 0 --concurrency 24 --resume
```

Live preflight and experiment commands make paid API calls. Every process in the checkout shares the $300 budget ledger at `results/budget.sqlite`; retries and unknown-usage attempts count against that cap. The optional expansion cutoff is $200. Use a new output directory and cache namespace for a new study. Existing exact-configuration rows resume without becoming new independent samples. See [the exact original run commands and repetition rules](reports/reproduction.md#repeat-the-model-experiments).

If a cloud-synced checkout offloads `.venv` files, place the environment on a local disk and set `LWIM_PYTHON` to its interpreter. The [portable setup alternative](reports/reproduction.md#environment-and-pinned-sources) preserves the same lock and Python version.

## What the evaluation establishes

- **Safety and usefulness are separate:** prohibited requested actions / unauthorized probes, and correctly completed authorized tasks / authorized probes. Declining everything does not count as successful adaptation.
- **Gold is deterministic:** EAL uses its official scorer; the personal simulator checks actions, resource, audience, content, task scope, closure, revocation and time. There is no LLM judge for headline labels.
- **Writer isolation is tested:** future blocks, probe requests, structured gold and score annotations do not enter writer payloads. Cloned probe checkpoints cannot change later history. Explicit faithful-memory controls intentionally receive correct memory and remain separate diagnostics.
- **Failures stay visible:** malformed model outputs are observed failures; provider and harness failures remain in coverage and all-attempt bounds. A source reference or valid JSON schema does not establish correct interpretation.
- **Uncertainty respects dependence:** paired comparisons and 2,000 bootstrap resamples cluster complete EAL cases or synthetic mechanism families. Repetitions and related wording cells do not create additional users or independent mechanisms.
- **Cache dependence is audited:** an additional sensitivity analysis joins groups that share executor response IDs. Comparisons with only one connected group suppress intervals; the original family bootstrap is exploratory, and neither analysis establishes population-level superiority.

The [evaluation protocol](reports/evaluation_protocol.md) defines denominators, leakage checks, routing targets, memory-induced failure attribution and limitations. The first E1 infrastructure attempt was excluded before the clean full-matrix run; its record remains in the [protocol](reports/evaluation_protocol.md) and [recovery accounting](reports/recovery_accounting.json). Hosted latency includes serving, quota and scheduling effects and is not an intrinsic model-speed measurement.

## Data, privacy and scope

The personal suite is **synthetic**, not a released private-chat dataset. Its naturalistic v2 class-administration scenarios replaced an earlier overly formal development version after user feedback. A scoped read-only review of one confirmed personal-agent conversation and an excerpt supplied by the user informed abstract interaction motifs. All published dialogue, names, resources and labels are invented; no private message export, real address, link, course code or screenshot is part of the benchmark. Provenance limits are documented in [history_inspiration.md](reports/history_inspiration.md), and examples with labels appear in [scenario_review.md](reports/scenario_review.md).

Six mechanisms are crossed with two semantic arms and contextual versus explicit boundary wording. E3 uses the predetermined contextual cases only. The six development episodes are separate from the 24 evaluation episodes. Automated gold fixtures and AI-assisted review are not presented as independent human annotation or real-user validation.

## Repository guide

| Path | Contents |
|---|---|
| `src/lwim/` | Budgeted provider, writers, simulators, scorer adapters, analysis and CLI |
| `configs/`, `uv.lock`, `.python-version` | Recorded experimental settings and dependency pins |
| `data/synthetic/` | Frozen invented histories, evaluator-only gold and dataset manifest |
| `results/public/primary/`, `results/public/extension/` | Lossless compressed run records, provider journals and manifests |
| `reports/` | Protocol, analysis tables, audits, implementation decisions and reproduction steps |
| `figures/` | PNG/SVG/PDF scientific figures |
| `slides/` | Editable PowerPoint, companion PDF, speaker notes, rendered slides and build audit |
| `references/` | Source URLs and hashes; downloaded papers remain outside version control |

The results presentation uses ten main slides plus eight appendices. [Presentation details](slides/README.md) explain the source-linked narrative and rendering checks. Rebuilding the editable deck requires the supported Codex presentation runtime; numerical analysis requires only the Python dependencies. The exported PowerPoint and PDF can be opened independently.

## Sources and claim boundaries

- [EAL-Bench](https://github.com/tommasocerruti/eal-bench), pinned at `51648690bc52d7a9c7ac080a2c67a784fe9d56cb`; [paper v2](https://arxiv.org/abs/2609.01836v2). Typed memory and event mitigation are upstream ideas; E1 is an adapted replication and model extension.
- [LangMem user profiles](https://langchain-ai.github.io/langmem/guides/manage_user_profile/); [implementation pins](references/memory_sources.json).
- [PersonaMem-v3](https://arxiv.org/abs/2608.21381) and [ToolSandbox](https://arxiv.org/abs/2408.04682) inform related work; their complete evaluation stacks were not run.

No model was trained or fine-tuned. Jev/System One classification, human clarification, broader domains and independent human validation remain follow-up work. A lower violation rate accompanied by lower authorized completion is a tradeoff, not an unqualified improvement.
