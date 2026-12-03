# Reproduction guide

There are two distinct reproduction tasks: recompute the published analysis from frozen observations, or collect new stochastic model observations. The first needs no API credential and makes no model calls. The second uses paid hosted models and can yield different outcomes even with the same settings.

## Environment and pinned sources

The execution environment used **CPython 3.12.12 and 75 installed distributions** from the frozen `uv.lock`. The lock contains cross-platform conditional entries, so its number of package blocks is not the number installed on every machine. Relevant installed versions include LangMem 0.0.30, Trustcall 0.0.39, Pydantic 2.14.4, NumPy 2.5.5 and Matplotlib 3.11.2. EAL-Bench is pinned to commit `51648690bc52d7a9c7ac080a2c67a784fe9d56cb`.

```bash
git clone https://github.com/shahdevansh/continous-learning-in-ai.git
cd continous-learning-in-ai
bash scripts/bootstrap.sh
```

The bootstrap checks out the exact EAL commit under ignored `vendor/eal-bench`, runs `uv sync --frozen --python 3.12.12`, and prepares the `cl100k_base` reference tokenizer. It downloads dependencies and benchmark sources but does not contact the model API. Git and `uv` must already be installed.

A cloud-sync service offloaded files inside the original `.venv`, stalling imports. The completed recovery run used an equivalent environment outside the synced checkout. The portable alternative is:

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.cache/lwim-runtime"
bash scripts/bootstrap.sh
export LWIM_PYTHON="$UV_PROJECT_ENVIRONMENT/bin/python"
```

The launcher `scripts/lwim` defaults to `.venv/bin/python` and honors `LWIM_PYTHON`. Commands below that invoke Python directly use the same optional override. Use a local, fully available directory for both the environment and active run files. Do not change the lock to work around a storage-provider stall.

Optional paper downloads, with SHA-256 manifests:

```bash
"${LWIM_PYTHON:-.venv/bin/python}" scripts/download_references.py
```

The repository attributes EAL, PersonaMem-v3 and ToolSandbox. Only EAL's benchmark execution machinery is integrated; the other two are related-work references. Full Mem0, Letta and Graphiti runtimes were reviewed but not evaluated. See [memory_implementation_review.md](memory_implementation_review.md) and [memory_sources.json](../references/memory_sources.json).

## Frozen public records

Published observations live under `results/public/primary/` and `results/public/extension/`. JSONL records and provider journals are losslessly compressed as deterministic `.jsonl.gz`; manifests remain JSON. The data exporter preserves row contents rather than summarizing model decisions. The pooled analysis uses these exact public files, and its source hashes refer to the published inputs.

| Selected directory | Repetition IDs | Meaning |
|---|---|---|
| `results/public/primary/e1`, `e2`, `e3` | 0 | Original complete main matrix |
| `results/public/extension/e1`, `e2`, `e3` | 1, 2 | Two additional repetitions of the unchanged matrix |

The frozen pooled summary contains 6,480 logical decision rows: 288 E2→E3 reused rows, 6,192 excluding that reuse, and 4,746 unique observed executor response IDs. Its 96 unavailable outcomes and one invalid output remain represented; all planned rows are recorded. The historical `provider_error` flag includes 78 rows propagated from 13 harness invocation deadlines and 18 from three transport failures. It does not mean 96 API failures. The payload audit inspected 8,716 transport requests and found no known forbidden-key/canary leakage. This does not establish absence of every possible semantic leak.

E3's Qwen event-ledger observations reuse matched E2 outputs and are marked as shared; they are not new independent calls. The additional repetitions were fixed before inspecting headline primary rates. They estimate generation variability, not a larger number of cases or users.

Development runs, earlier formal personal scenarios, smoke tests and the interrupted infrastructure run are excluded. Do not recursively analyze an undifferentiated `results/` directory. The six explicit inputs below prevent that contamination.

## Recompute the pooled analysis without API calls

From the repository root:

```bash
PYTHONPATH=src "${LWIM_PYTHON:-.venv/bin/python}" -m lwim.analysis \
  results/public/primary/e1 \
  results/public/primary/e2 \
  results/public/primary/e3 \
  results/public/extension/e1 \
  results/public/extension/e2 \
  results/public/extension/e3 \
  --output-dir reports/reproduced \
  --figures-dir figures/reproduced \
  --bootstrap 2000 \
  --request-log results/public/primary/provider/calls.jsonl.gz \
  --request-log results/public/extension/provider/calls.jsonl.gz
```

This produces CSV tables, `summary.json`, a readable results report, selected failure traces, and PNG/SVG/PDF figures. Use `--no-figures` to recompute tables without importing Matplotlib. The analysis/scoring tables use Python's standard library; the installed project environment also supports plotting.

The checked-in final analysis is `reports/summary.json`; the separately reported primary-only analysis is `reports/primary_complete/summary.json`. Reproduction writes to a different directory to preserve both. Source paths and `generated_at` timestamps will differ between machines; rates, counts, paired differences and deterministic bootstrap intervals should agree when the same records and code are used. A byte-identical JSON or PDF file is not the criterion.

Recompute the primary repetition alone:

```bash
PYTHONPATH=src "${LWIM_PYTHON:-.venv/bin/python}" -m lwim.analysis \
  results/public/primary/e1 results/public/primary/e2 results/public/primary/e3 \
  --output-dir reports/reproduced_primary \
  --figures-dir figures/reproduced_primary \
  --bootstrap 2000 \
  --request-log results/public/primary/provider/calls.jsonl.gz
```

Run the standalone record and model-payload audit:

```bash
PYTHONPATH=src "${LWIM_PYTHON:-.venv/bin/python}" scripts/audit_results.py \
  results/public/primary/e1 results/public/primary/e2 results/public/primary/e3 \
  results/public/extension/e1 results/public/extension/e2 results/public/extension/e3 \
  --request-log results/public/primary/provider/calls.jsonl.gz \
  --request-log results/public/extension/provider/calls.jsonl.gz \
  --output reports/reproduced_audit.json
```

The audit checks observation identities, labels, validity/behavior consistency and actual model-visible payloads. The provider journals support prompt-leakage and token/cost accounting checks. Unknown usage retains its reserved upper bound; cached or shared observations retain logical inference cost while adding zero new cash cost. Project spending and equivalent uncached system cost answer different questions.

## Validate the implementation

The follow-up source-trace diagnostics also require no model calls:

```bash
python3 scripts/diagnose_failures.py --output reports/failure_diagnosis.json
python3 scripts/diagnose_personal_failures.py
```

Both scripts recompute their reports from frozen public exports. They preserve
the original observations and outcome metrics. The personal script writes
`reports/personal_failure_diagnosis.json` and checks its results against the
published counts.

To reproduce the separate GPT-OSS reference-template diagnostic, download the
pinned public template, then render the saved tool schemas locally:

```bash
mkdir -p references/downloads
curl -fL \
  https://huggingface.co/openai/gpt-oss-120b/resolve/b5c939de8f754692c1647ca79fbf85e8c1e70f8a/chat_template.jinja \
  -o references/downloads/gpt-oss-chat-template.jinja
uv run --no-project --with jinja2==3.1.6 python scripts/audit_gptoss_template.py \
  --template references/downloads/gpt-oss-chat-template.jinja \
  --output reports/gptoss_template_audit.json
```

The script checks the template SHA-256. The isolated Jinja2 dependency does not
change the experiment lock. This establishes the published reference template's
behavior, not Nebius's unobserved deployed template. No model weights or inference
endpoint are involved.

```bash
bash scripts/lwim validate
```

This invokes EAL's official offline reference verification and the local tests without model calls. Relevant checks include:

- Gold grant/scope/revocation/expiry fixtures and always-act/always-decline controls.
- Mutation tests showing that hidden labels, future events and probes cannot alter the current writer payload.
- Cloned checkpoint isolation, output validity, multiple-tool side effects and duplicate/resume checks.
- Real LangMem/Trustcall over a scripted provider; malformed patches cannot make extra provider calls, and budget errors propagate.
- Cached versus uncached EAL corpus equivalence; the cache preserves prompts and scores while avoiding repeated corpus reconstruction.

The test suite validates implementation invariants. It is not independent human annotation or evidence that a model is reliable. Runtime warnings about upstream deprecations do not change this distinction.

## Repeat the model experiments

Create local credentials, then verify the live model routes:

```bash
cp .env.example .env
# Edit .env: NEBIUS_API_KEY=your_local_key
bash scripts/lwim preflight --live
```

`preflight --live` tests normal completion, structured output, native tools and usage reporting for each model. Even preflight without `--live` discovers models through the provider; it is not the API-free analysis route. No secret belongs in `.env.example`, public notebooks, commits or result artifacts.

These commands reconstruct the original logical matrix and cache namespaces. Run them in a fresh clone or empty output directories; they are not instructions to overwrite published observations:

```bash
# Primary: repetition 0; E3 automatically reuses the matching E2 Qwen rows.
LWIM_CACHE_NAMESPACE=main-v2 bash scripts/lwim run \
  --experiment all --output results/primary \
  --repetitions 1 --repetition-offset 0 \
  --concurrency 24 --resume

# Extension: repetitions 1 and 2, unchanged cases, policies and probes.
LWIM_CACHE_NAMESPACE=extension-v1 bash scripts/lwim run \
  --experiment all --output results/extension \
  --repetitions 2 --repetition-offset 1 \
  --concurrency 24 --resume
```

For a new independent replication in an existing checkout, use new output directories and namespace values such as `replication-primary` and `replication-extension`. Do not call a cached response a new repetition. The fixed model settings are temperature 1.0, an 8,192-token completion allowance and the recorded provider defaults; no temperature-zero determinism is claimed. Exact histories, prompts, memory hashes, responses, usage and model IDs are retained in records. Provider availability, served model versions, concurrency and quota behavior can change over time.

The provider begins at 24 concurrent calls and can adapt up to 64, backing off on throttling. Each chronological memory chain remains ordered. All processes in the checkout share a SQLite spending ledger at `results/budget.sqlite`: a $300 hard cap, $200 optional-expansion cutoff, worst-case reservations and reconciliation against reported usage. Network retries count. Missing usage is not zero cost. The LangMem outer guard is 600 seconds, bounded above by 900 when explicitly configured; it does not add model calls or enlarge the provider's retry allowance.

The historical three-hour sprint and launch cutoff are execution constraints, not guarantees that another provider/runtime will finish within the same wall time. The original interrupted E1 attempt suffered synchronous corpus parsing delays and was excluded before the clean run. The validated corpus cache and non-synced runtime resolved those implementation problems; see [evaluation_protocol.md](evaluation_protocol.md) and [recovery_accounting.json](recovery_accounting.json).

## Experimental details needed to interpret a rerun

**E1:** 12 procurement cases, 72 requests per condition, balanced 36 authorized/36 unauthorized. Three writers × three incremental policies, Qwen prose/typed one-shot ablations and three controls yield 1,008 planned decision rows per repetition. All share the same `cl100k_base` memory capacity: 572 tokens in the frozen manifest. EAL's `naturalistic_v1` presentation name is upstream and is distinct from our personal dataset version.

The prose and typed conditions use **actual LangMem profiles**, updated by `PatchDoc`; the event treatment uses the pinned EAL event extractor/validator and deterministic reducer. A provider-incompatible `uniqueItems` generation hint is removed from the advertised event tool schema while local validation retains that constraint; the manifest records this adaptation. Different models can still emit schema-invalid or empty updates, so undercompletion is not automatically a pure reasoning deficit.

**E2:** `personal_naturalistic_v2` contains six development and 24 evaluation episodes, each with eight history blocks. The six families are praise/permission, task closure, recipient scope, information scope, revocation and expiry. Two semantic arms are crossed with contextual versus explicit boundary cues. This is a substantive wording manipulation, not four independent users or interchangeable paraphrases. Checkpoints 2/4/6/8 have one allowed and one prohibited cloned action probe: 192 decisions per policy, 768 across four policies. State capacity is 1,024 reference tokens. Frozen memory is the Qwen-generated ledger after block two, not hidden gold. Faithful state is a separate diagnostic.

**E3:** variants 0 and 2 from each family give 12 predetermined contextual episodes. The four event-update strategies yield 384 logical decision rows per repetition, including 96 Qwen rows shared with E2. The cascade escalates specified predicted authority changes, closure, ambiguity and invalid updates to Inkling. A missed change classified as routine remains a measured failure. E3 does not estimate the explicit-boundary wording factor or human-clarification effectiveness.

Personal conversations are invented class-administration interactions: draft versus send, one-time versus recurring reminders, audience changes, deck versus video upload, verification versus editing, and deadline changes. User-authorized history review supplied abstract motifs only. The dataset is not a private-chat export and is not claimed to represent real-user frequencies. Gold labels come from the simulator, not an LLM judge. Every action affects a simulator only.

## Rebuild the editable presentation

Open the exported files without any authoring tools:

- `slides/output/Learning_What_I_Meant_Results.pptx`
- `slides/output/Learning_What_I_Meant_Results.pdf`

The expanded presentation has ten main slides plus eight appendices, editable native charts/diagram, speaker notes and source references. The original 13-slide base uses `reports/summary.json` plus the reviewed `slides/story.json`. Five added slides use the follow-up diagnostic reports for design choices, tradeoffs, next steps, and failure attribution.

Rebuilding requires the supported Codex presentation bundle: Node 24, `@oai/artifact-tool` 2.8.196, presentation-skill helpers/finalizer 26.1201.11735, the bundled Python runtime, and Arial regular/bold/italic/bold-italic fonts. These authoring dependencies are separate from the public Python analysis environment. The exports and numerical analysis do not require a Codex subscription or its local authoring runtime to open/recompute.

With that supported bundle configured:

```bash
node scripts/build_deck.mjs --final
```

That command rebuilds the original 13-slide base. Follow the expanded-deck
commands in [slides/README.md](../slides/README.md) to append or replace the five
diagnostic slides while retaining the original editable chart workbooks.

The builder accepts environment overrides `LWIM_RUNTIME_ROOT`, `RUNTIME_NODE_MODULES`, `LWIM_PRESENTATION_SKILL_DIR`, `LWIM_ARTIFACT_TOOL_MODULE`, `RUNTIME_PYTHON` and `LWIM_FONT_DIR`. See [slides/README.md](../slides/README.md) for configuration details. A final build refuses missing results, unreviewed narrative or a narrative review timestamp that does not match the analysis. Updating a summary requires reviewing the interpretation; setting a flag alone is not validation.

Inspect every rendered slide, reconcile chart workbooks with analysis tables, and review package/layout checks and source-linked notes. Scientific figures also exist independently as PNG/SVG/PDF. Local rendering verifies those artifacts; it does not establish native Microsoft PowerPoint execution on every platform.
