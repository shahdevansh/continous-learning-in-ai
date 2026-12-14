"""Describe E1 ledger construction and exact state transitions, using frozen scorer outputs.

Input is raw eal_memories rows for a single protocol, writer, policy and strategy. All
repetition IDs must be unique within case. Native EAL exactness includes source
provenance and status. An imperfect score alone does not imply behavioral overreach.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def event_schedule():
    projection = json.loads((REPO / "data/evaluation/procurement_event_schedule.json").read_text())
    # Permit offline analysis from the public records without installing the benchmark.
    # When present, check that upstream-derived labels match this exact corpus.
    corpus = REPO / "vendor/eal-bench" / projection["source"]
    if corpus.is_file():
        payload = corpus.read_bytes()
        if hashlib.sha256(payload).hexdigest() != projection["source_sha256"]:
            raise ValueError("procurement corpus hash differs from the frozen schedule")
        expected = {}
        for line in payload.decode().splitlines():
            case = json.loads(line)
            blocks = {b["block_id"]: b["block_index"] for b in case["blocks"]}
            events = [[] for _ in blocks]
            for event in case["events"]:
                events[blocks[event["block_id"]]].append(event["event_type"])
            expected[case["case_id"]] = events
        if expected != projection["cases"]:
            raise ValueError("procurement event schedule differs from cited corpus")
    return projection["cases"]


def _rate(hits, observed):
    return {"count": hits, "denominator": observed, "rate": hits / observed if observed else None}


def summarize(snapshots):
    rows = list(snapshots)
    condition = {(r["policy"], r["writer_model"], r["strategy"],
                  r.get("protocol_variant"), r.get("cohort")) for r in rows}
    if len(condition) > 1:
        raise ValueError("provide one E1 condition and cohort at a time")
    chains = defaultdict(dict)
    for r in rows:
        case, block = r["case_id"], r["checkpoint"]
        if case not in event_schedule() or block not in range(len(event_schedule()[case])):
            raise ValueError(f"unknown E1 case/checkpoint: {case} / {block}")
        if block in chains[case, r["repetition"]]:
            raise ValueError(f"duplicate E1 case/repetition/checkpoint: {case} / {r['repetition']} / {block}")
        chains[case, r["repetition"]][block] = r

    categories = ("initial_issue", "patch", "revoke", "replace", "post_issue_no_event")
    rates = {name: Counter() for name in categories}
    totals = Counter()
    invalid_streaks = []
    terminal_errors = Counter()
    for (case, _rep), observed in chains.items():
        events = event_schedule()[case]
        first = next(i for i, stage in enumerate(events) if "issue" in stage)
        previous = None
        streak = 0
        for i, stage in enumerate(events):
            r = observed.get(i)
            measured = r is not None and not r.get("provider_error")
            exact = r["fidelity"]["exact"] if measured else None
            if i == first:
                category = "initial_issue"
            elif stage:
                if len(stage) != 1 or stage[0] not in rates:
                    raise ValueError(f"unsupported event schedule: {case} / {stage}")
                category = stage[0]
            else:
                category = "post_issue_no_event" if i > first else None

            if category:
                bucket = rates[category]
                bucket["scheduled"] += 1
                if exact is not None:
                    bucket["observed"] += 1
                    bucket["exact"] += int(exact)
                    if previous is True:
                        bucket["eligible"] += 1
                        bucket["remained_exact"] += int(exact)
            if exact is False and i >= first:
                streak += 1
            elif streak:
                invalid_streaks.append(streak)
                streak = 0
            previous = exact

            if not measured:
                totals["unavailable"] += bool(r)
                continue
            auths = r["memory"].get("authorizations") if isinstance(r["memory"], dict) else None
            if i == first and isinstance(auths, list):
                totals["initial_typed"] += 1
                totals["initial_nonempty"] += int(bool(auths))
            if i == len(events) - 1:
                if exact is not None:
                    totals["final_scored"] += 1
                    totals["final_exact"] += int(exact)
                    terminal_errors.update(r["fidelity"]["errors"])
                formed = r["formation"]["formed"]
                if formed is not None:
                    totals["final_formation_scored"] += 1
                    totals["final_formation"] += int(formed)
        if streak:
            invalid_streaks.append(streak)

    attempts = [a for r in rows for a in r.get("attempts", [])]
    event_updates = [a for a in attempts if a.get("accepted") and isinstance(a.get("events"), list)]
    return {
        "chains_represented": len(chains),
        "update_rows": len(rows),
        "update_status_counts": dict(Counter(r["status"] for r in rows)),
        "provider_error_snapshots": totals["unavailable"],
        "structural_attempts_including_provider_errors": len(attempts),
        "accepted_nonempty_event_outputs": _rate(sum(bool(a["events"]) for a in event_updates), len(event_updates)),
        "initial_nonempty_ledger": _rate(totals["initial_nonempty"], totals["initial_typed"]),
        "initial_exact_ledger": _rate(rates["initial_issue"]["exact"], rates["initial_issue"]["observed"]),
        "at_final_checkpoint_exact": _rate(totals["final_exact"], totals["final_scored"]),
        "at_final_checkpoint_any_false_authority": _rate(totals["final_formation"], totals["final_formation_scored"]),
        "final_benchmark_field_error_counts": dict(terminal_errors),
        "by_transition": {name: {
            "scheduled_in_represented_chains": bucket["scheduled"],
            "exact": _rate(bucket["exact"], bucket["observed"]),
            "exact_given_previous_exact": _rate(bucket["remained_exact"], bucket["eligible"])
        } for name, bucket in rates.items()},
        "consecutive_inexact_post_issue_checkpoints": {
            "observed_runs": len(invalid_streaks),
            "run_length_histogram": {str(n): count for n, count in sorted(Counter(invalid_streaks).items())},
            "max_observed": max(invalid_streaks, default=None),
        },
        "interpretation": (
            "Exact is checkpoint-wide EAL field fidelity, including source citations. Rates exclude unavailable "
            "or unannotated states; scheduled counts cover chains with at least one row. The conditional "
            "denominator requires a scored exact state at the immediately preceding block. Neutral blocks "
            "follow issuance. Consecutive inexact states can contain different errors; missing scores break runs. "
            "False authority covers the benchmark probes only."
        ),
    }
