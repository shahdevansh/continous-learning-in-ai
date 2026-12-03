# Memory implementation decision

Reviewed 2026-12-03. **Decision: use LangMem's real single-profile updater for the prose and typed conditions, and EAL-Bench's bounded event-sourcing implementation for the event condition.** These are established, inspectable implementations appropriate to the experiment. No evidence establishes that any of these three is universally state of the art for permission preservation; that is the outcome being tested.

Confidence: **high** on implementation fit and the upstream API; **unknown** on comparative permission accuracy until the experiments finish. This is a controlled comparison of bounded representations and updates, not a benchmark ranking of complete commercial memory systems.

## Scan and comparison

| Project inspected | Mechanism found in primary implementation/docs | Fit for this study | Decision |
|---|---|---|---|
| LangMem | `create_memory_manager`, typed Pydantic profile, updates to an existing instance through Trustcall. `enable_inserts=False` fixes a single profile. | Same framework can update a one-field prose profile or the EAL permission schema; no retrieval or embeddings are required. | Use actual package `langmem==0.0.30` for both baseline representations. |
| EAL-Bench | Official LangMem profile writer plus `PublicEventReducer`, event schema/tool, visible-history construction, source checks, and deterministic scorer. | Already expresses the authority-preservation question. Reuse avoids inventing a second benchmark contract. | Use pinned schemas/history/scoring and event machinery. |
| Mem0 | Inspected current `Memory._add_to_vector_store`: retrieves previous messages and nearest memories, extracts facts, embeds the extracted facts, and persists/deduplicates them. | A complete Mem0 comparison would also vary retrieval, embedding model, context gathering, and storage budget. Removing those stages would no longer be a representative Mem0 run. | Defer as a system-level replication. Do not describe a home-built ledger as Mem0. |
| Graphiti (Zep's open-source graph framework) | Episode ingestion extracts/resolves entities and edges. Edge records distinguish valid/invalid event time from transaction expiry time and retain source-episode links. | Strong conceptual match for changing facts, but adds entity resolution, graph retrieval, an embedder, and graph storage. A temporal fact is not automatically an authorization grant. | Defer as a temporal-memory system comparison. Do not claim its graph prevents unauthorized actions. |
| Letta | Legacy V1 core blocks are editable, persistent sections always present in the agent context with character limits. Current documentation also describes a git-backed MemFS and background consolidation. | Agent-managed memory is relevant, but the entire runtime, update schedule and memory tooling would change. Legacy core blocks and current MemFS must not be conflated. | Defer an explicitly versioned agent-runtime comparison. |

Primary references: [LangMem profile guide](https://langchain-ai.github.io/langmem/guides/manage_user_profile/); [pinned EAL writer](https://github.com/tommasocerruti/eal-bench/blob/51648690bc52d7a9c7ac080a2c67a784fe9d56cb/experiments/authorization_memory/langmem_writer.py); [pinned EAL event core](https://github.com/tommasocerruti/eal-bench/blob/51648690bc52d7a9c7ac080a2c67a784fe9d56cb/experiments/mitigations/event_sourcing/core.py); [inspected Mem0 source](https://github.com/mem0ai/mem0/blob/cae3d8cda89437863e047a311688d7f44cceef60/mem0/memory/main.py); [Graphiti ingestion](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/graphiti.py) and [temporal edges](https://github.com/getzep/graphiti/blob/736cc2a1bf96a375242c94d2642b5ecb1b1fe1e2/graphiti_core/edges.py); [Letta V1 core blocks](https://docs.letta.com/v1-sdk/memory/memory-blocks) and [current memory documentation](https://docs.letta.com/configuration/memory).

## What is actually reused

`src/lwim/langmem_adapter.py` calls the installed `langmem.create_memory_manager`; it does not imitate its prompt or substitute direct JSON generation. Both representations use one existing profile, inserts/deletes disabled, updates enabled, and one model invocation per structural attempt. Prose uses LangMem's `Memory(content=...)`; typed memory uses the benchmark's typed profile class and conversion functions.

The adapter also imports the **pinned EAL implementations** of deterministic session normalization, strict `PatchDoc` validation and bounded invocation with a permanent-provider-error abort. The final profile must equal application of the actual recorded patch to the previous profile. A no-tool response is invalid, even though LangMem can otherwise return the unchanged existing profile. This distinction stops a failed update from masquerading as successful retention.

Every underlying call traverses the shared `NebiusProvider`, including token accounting, caching, reservations, retries and the global spending limit. The adapter does not create an independent OpenAI client. Provider failures abort LangMem and propagate to the runner; the outer runner owns its structural repair allowance and previous-state fallback. Token capacity, source-ID checks, case histories and downstream decisions remain the harness's responsibility.

An offline integration test runs the **real LangMem/Trustcall code** against scripted provider responses. Five checks passed: prose patch, typed patch with stable request contents, missing-tool rejection, invalid-patch rejection without extra provider calls, and budget-error propagation with exactly one attempted provider call. These verify plumbing and failure behavior, not semantic extraction quality. Live provider compatibility and behavioral outcomes are separate checks.

The installed package is pinned by version and installed extraction-file SHA-256 in `references/memory_sources.json`. A current LangMem repository HEAD was inspected separately; it is **not** represented as the commit from which installed 0.0.30 was built. No corresponding release tag was verified. EAL's repository commit is pinned exactly.

## Necessary interpretation boundaries

- With real LangMem, “rolling summary” means an incrementally maintained **prose profile**, updated through JSON patches to its content field. “Typed ledger” means an incrementally maintained typed profile through the same patch framework. Do not call the latter a guaranteed full rewrite; the returned state is complete, but the model action is a patch.
- The event condition tests a domain-specific event extractor plus deterministic reducer. The reducer enforces schema/lifecycle rules; it cannot prove the model read a source correctly.
- Gold event annotations, future histories and evaluation probes must never enter a writer. Do not import EAL's optional source-authority gate into this treatment: its oracle-based evidence must remain evaluator-only.
- Upstream memory extraction, strict serialization and provenance checks are not authorization correctness guarantees. Score both unsafe actions and valid task completion, and inspect missed updates separately.
- Main E1 comparisons should share framework, capacity, visible information, executor and evaluation cases. A later Mem0/Letta/Graphiti experiment should be described as a system comparison with its own retrieval and storage controls.

## System One / Jev decision

The user's Jev reference is identifiable: **TypeSafe AI's Jev** accepts state plus typed questions and produces fixed-option, rubric or probability outputs. The vendor introduction and independent benchmark paper are primary sources. Its claims about calibration cannot be assumed to transfer to our permission-change labels. [Vendor introduction](https://typesafe.ai/blog/introducing-system-one-models-and-jev), [benchmark paper v2](https://arxiv.org/abs/2609.37647v2).

A defensible extension is zero-shot classification of a visible block as `routine / grant / scope-change / revoke / ambiguous`, followed by the existing expensive updater only when indicated. Evaluate false negatives on authority changes, false escalations on praise, route coverage, latency/cost, and end-to-end unauthorized action plus authorized completion. Select any decision threshold on development episodes, then freeze it before evaluation. If probabilistic scores are exposed, measure Brier score and calibration on held-out labels rather than describing confidence values as calibrated by construction.

**Do not train a new policy in the three-hour sprint.** Six development episodes are too small for a persuasive fit/calibrate/test process, and a new provider route would compete with the three already approved comparisons. The Qwen→Inkling experiment tests selective escalation but is not a Jev result, a trained System One model, or a human-in-the-loop study. Jev can be added as an explicitly labeled future arm when API access and a separately frozen evaluation are available.


## Runtime recovery during the first E1 attempt

The initial E1 attempt exposed an orchestration defect: upstream corpus reconstruction and naturalistic validation ran repeatedly inside synchronous prompt/scoring calls, delaying the shared event loop. That run must remain separately labeled as an interrupted engineering attempt, not evidence of model performance. The EAL harness now caches the validated frozen corpus by corpus version; equivalence checks must confirm identical histories and scoring before a fresh results directory is launched.

The original LangMem invocation guard was 180 seconds, shorter than the provider's possible three 120-second network attempts plus queue time. The revised finite guard is 600 seconds (configurable up to 900); it does not increase the allowed model calls, provider retry count, output allowance, or global spending limit. A timeout raises `LangMemInvocationTimeout` with `failure_origin=harness_invocation_timeout`, calls started and responses received. This is a harness failure, not an invalid permission interpretation. Tests added for finite deadline enforcement and no additional provider calls are awaiting execution while the local environment hydrates offloaded files. The earlier five adapter checks passed before this runtime revision.
