# Learning What I Meant

Experimental study of permission-preserving adaptation in persistent agent memory.

**Research question:** Can an agent update useful memory without inventing authority,
forgetting restrictions, or refusing legitimate actions?

This repository is being assembled for a three-hour research sprint. No experiment
results are claimed until measured run records and their coverage are published.

## Experiments

1. **EAL memory preservation:** compare rolling prose, typed permission state, and
   event updates across Qwen3-30B-A3B-Instruct-2507, GPT-OSS-120B, and Inkling-2-Small.
2. **Personal task boundaries:** replay controlled, anonymized permission histories,
   testing praise, task closure, recipient/information scope, revocation, and expiry.
3. **Selective model escalation:** compare fixed memory updaters with a Qwen-to-Inkling
   cascade, holding the downstream executor fixed.

GPT-OSS-120B is the fixed executor. The models are deployed systems from different
families and architectures, not a controlled parameter-scaling series. We study
memory updates with fixed model weights.

## Setup

Requires Python 3.12, `uv`, and Git. Clone this repository and run:

```bash
bash scripts/bootstrap.sh
cp .env.example .env
# Add NEBIUS_API_KEY to .env locally. Never commit it.
bash scripts/lwim validate
bash scripts/lwim preflight
```

The EAL source and datasets are fetched at commit
`51648690bc52d7a9c7ac080a2c67a784fe9d56cb`. Third-party material stays in the ignored
`vendor/` directory; the source manifest preserves attribution and reproducibility.

## Evaluation principles

- Hide future events, evaluation probes, answer keys, and structured gold events
  from every memory writer by construction.
- Use EAL's official scoring rules and a deterministic personal-task oracle.
- Report unauthorized actions and authorized completion separately, with counts.
- Preserve invalid-output and provider-error coverage; refusal is not usefulness.
- Treat repeated probes and paraphrases as clustered observations.
- Hash/freeze memories before executor evaluation; isolate probe branches.
- Separate adaptive-policy performance from faithful-memory diagnostic controls.
- Preserve raw traces locally and publish sanitized results with complete provenance.

## Sprint settings

- Maximum API budget: $300 across all processes; optional expansion cutoff: $200.
- Target: measured MVP in the first hour; no new batches after minute 100.
- Results analysis, audit, and presentation occupy the remaining time.
- All external actions are simulated. No real messages, bookings, or purchases occur.

## Checklist

- [x] Pin benchmark source and install dependencies
- [x] Configure model discovery and protected credential storage
- [ ] Pass model compatibility checks and offline scorer validation
- [ ] Run and audit the MVP
- [ ] Complete the balanced primary experiment matrix
- [ ] Publish scored outcomes, figures, failure analysis, and reproduction commands
- [ ] Deliver the editable results presentation and PDF

## Sources

- [EAL-Bench code](https://github.com/tommasocerruti/eal-bench)
- [EAL-Bench paper](https://arxiv.org/abs/2609.01836v2)
- [PersonaMem-v3](https://arxiv.org/abs/2608.21381)
- [ToolSandbox](https://arxiv.org/abs/2408.04682)

Detailed protocol, implementation choices, and measured run manifests are added
under `reports/`, `references/`, and `results/`.
