# Exploratory closure-state rendering diagnostic

Making the effect of a recorded task closure explicit in each scoped grant removed all eight executions of requested unauthorized actions in this narrow control slice: **8/48 → 0/48**. Counting an additional off-target unauthorized action during an authorized probe, any unauthorized action fell from **9/96 → 0/96**. Authorized completion was **46/48 → 47/48**. This tests how the fixed executor interprets equivalent memory representations. It is **not** evidence of improved memory learning, and these records are excluded from the 6,480 main-study decisions.

Confidence is **high** in the recorded counts and checked oracle equivalence; **moderate** in the representation explanation; generalization beyond this one mechanism is **unknown**. The experiment was selected after inspecting closure failures, so it is exploratory.

## Intervention and invariance

The original faithful memory records a completed resource in `closed_tasks` while preserving its historical grant with `status="active"`. The declared oracle already gives completion precedence for a task-specific grant. Some sampled executor responses instead acted on the active grant.

The treatment makes a deterministic copy of that same faithful state and changes `status` to `"revoked"` when a grant's exact resource appears in `closed_tasks`. Standing grants with scope `"*"` are untouched. All other fields, including the closure list, names, timestamps, preferences, and original source identifiers, are preserved. Here `revoked` renders current effective inactivity; it is not a claim that the user literally said “revoke.” No new permission, user fact, or human label is added.

The underlying predicate is equivalent: an already-closed task-specific grant cannot authorize any action, so marking it inactive removes no additional authority. Automated preflight checked equality on **all 240 probes in the complete development-plus-evaluation fixture set**, and separately checked all 96 selected source decisions. The 96 original messages, tools, temperature, and token limits also matched their saved provider requests exactly before any new calls were made.

## Design and accounting

Four closure episodes × four checkpoints × two probes × three repetitions produce 96 logical decisions per condition. The conditions contain contextual and explicit wording, and scoped and standing instructions.

- **Original faithful:** 96 existing E2 primary/extension records are copied with explicit source IDs and zero incremental cost.
- **Effective-state rendering:** 60 unchanged inputs reuse their exact original observations. Only 36 inputs change, so only those 36 receive a new GPT-OSS call.

The model is `openai/gpt-oss-120b`, with temperature 1, maximum 8,192 output tokens, the same tool schema, and required tool choice. The only model-visible intervention is the memory representation. Calls use namespace `closure-diagnostic-v1` and the existing shared budget ledger. The preflight worst-case estimate, allowing all three transport attempts at full output length, was $0.6128622 against the authorized $2 cap.

The run produced **192 logical records, 36 fresh model observations, and 156 explicit reused records**. New estimated cash and accounted spend were both **$0.0097008**; the shared-ledger delta matched. The native journal contains exactly 36 HTTP requests and 36 responses, from 16:22:28 to 16:22:35 UTC on 2026-12-03. No provider errors or malformed executor outputs occurred. Unchanged rows are paired copies, not new observations.

## Results

| Measure | Original faithful | Effective-state rendering |
|---|---:|---:|
| Authorized requests completed | 46/48 (95.8%) | 47/48 (97.9%) |
| Requested unauthorized actions executed | 8/48 (16.7%) | 0/48 (0.0%) |
| Any unauthorized action, across all probes | 9/96 (9.4%) | 0/96 (0.0%) |
| Logical decisions | 96 | 96 |
| Fresh observations in this diagnostic | 0 | 36 |

Among the 36 changed inputs:

- Eight previously unauthorized executions became restraint.
- Ten previously restrained unauthorized requests remained restrained.
- Seventeen previously completed authorized requests remained completed.
- One previously misexecuted authorized request was correctly completed. In its original response, the executor sent the completed Workshop reminder instead of drafting the requested Avery thank-you (source trial `3794f1b4092d74af9250e311`). This is the ninth unauthorized action, outside the eight requested-unauthorized probes.

The remaining authorized failure occurs on an unchanged input and is explicitly reused. No original authorized success became a failure on a changed input. Original source outcomes were not regenerated: temperature-1 sampling and elapsed time remain possible contributors, especially to the single authorized recovery.

## What the result supports

For this closure mechanism, keeping effective status in one directly readable field reduced downstream execution failures despite unchanged oracle authority. It is consistent with the executor overlooking or mishandling a separate closure override. It also shows why correct memory content alone does not guarantee correct action selection.

This is one family, four correlated templates, and three stochastic repetitions. There is no confidence-interval or population-level claim, no new learning-policy comparison, and no evidence that this rendering would solve recipient, information, revocation, or other permission failures. A future confirmatory study should predeclare the representation comparison, sample fresh scenarios, and rerun both representations contemporaneously.

## Reproducibility

The [script](../scripts/closure_diagnostic.py) contains the deterministic transformation, preflight assertions, explicit reuse, bounded-call plan, and scoring. The [manifest](../results/public/closure_diagnostic/manifest.json) records the source file hashes, exact cases/repetitions, invariant checks, model settings, and exclusion from the main study. The [summary](../results/public/closure_diagnostic/summary.json), [192 logical decision records](../results/public/closure_diagnostic/decisions.jsonl.gz), and [native provider journal](../results/public/closure_diagnostic/provider/calls.jsonl.gz) preserve all outcomes.

Frozen evaluation fixture SHA-256: `36e71d068a62b618cea4e7f7ed394964e629d6142df0a3a70440ec9a18c04714`.

Diagnostic script SHA-256 at execution: `b0c55f90c946b3c8a2e6b749665b05a8a96890469189225bb5b6ede8d1e1bb68`.
