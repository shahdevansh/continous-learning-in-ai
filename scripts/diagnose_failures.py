#!/usr/bin/env python3
"""Recompute failure diagnostics from frozen public evidence; never call models.

Reads primary/extension gzip exports. The only optional write is --output JSON.
No evidence, experiment implementation, or model response is modified.
"""
from __future__ import annotations
import argparse
import collections
import csv
import gzip
import hashlib
import json
from pathlib import Path


def records(root, suffix):
    result = []
    for run in ("primary", "extension"):
        path = root / "results/public" / run / suffix
        with gzip.open(path, "rt") as stream:
            for line, raw in enumerate(stream, 1):
                row = json.loads(raw)
                row["_source"] = {"file": str(path.relative_to(root)), "uncompressed_line": line, "run": run}
                result.append(row)
    return result


def trace(row):
    return {**row["_source"], **{k: row.get(k) for k in (
        "update_id", "trial_id", "case_id", "checkpoint", "repetition", "writer_model", "policy", "strategy")}}


def prefix(error):
    return (error or "").split("\n", 1)[0]


def diagnose(root):
    updates = records(root, "e1/eal_memories.jsonl.gz")
    decisions = records(root, "e1/eal_results.jsonl.gz")
    journal = records(root, "provider/calls.jsonl.gz")
    by_call = collections.defaultdict(list)
    for row in journal:
        call_id = row.get("metadata", {}).get("call_id", "")
        by_call[call_id.split(":", 1)[0]].append(row)
    writer_failures = []
    for row in updates:
        if not row.get("provider_error"):
            continue
        events = by_call[row["update_id"]]
        same_chain = [d for d in decisions if all(d.get(k) == row.get(k) for k in (
            "run_id", "case_id", "repetition", "writer_model", "policy", "strategy"))]
        failed_attempts = [a for a in row["attempts"] if a.get("error") and a.get("response", {}).get("_lwim", {}).get("error")]
        failed_call_ids = [f"{row['update_id']}:{a['attempt']-1}" for a in row["attempts"]
            if a.get("error") and (a.get("error", "").startswith("ProviderError:") or a.get("error", "").startswith("LangMemInvocationTimeout:"))]
        failed_call_events = [e for e in events if e.get("metadata", {}).get("call_id") in failed_call_ids]
        writer_failures.append({
            **trace(row), "exception": row["provider_error"],
            "failure_class": row["provider_error"].split(":", 1)[0],
            "affected_unavailable_decisions": sum(bool(d.get("provider_error")) for d in same_chain),
            "journal_events": dict(collections.Counter(e.get("event") for e in events)),
            "failed_logical_call_ids": failed_call_ids,
            "failed_logical_call_journal_events": dict(collections.Counter(e.get("event") for e in failed_call_events)),
            "successful_responses_recorded_for_failed_logical_calls": sum(e.get("event") == "response" and e.get("status_code") == 200 for e in failed_call_events),
            "journal_error_types": dict(collections.Counter(e.get("error_type") for e in events if e.get("event") == "error")),
            "journal_errors": [{**e["_source"], "error": e.get("error"), "attempt": e.get("attempt")} for e in events if e.get("event") == "error"],
            "no_response_received_metadata": [a.get("response", {}).get("_lwim", {}) for a in row["attempts"]
                if a.get("response", {}).get("_lwim", {}).get("failure_origin") == "harness_invocation_timeout"],
            "failed_transport_attempt_ids": [i for a in failed_attempts for i in a.get("attempt_ids", [])],
        })

    groups = collections.defaultdict(list)
    final = {}
    for row in updates:
        groups[(row["writer_model"], row["policy"], row["strategy"])].append(row)
        key = (row["writer_model"], row["policy"], row["strategy"], row["case_id"], row["repetition"])
        if key not in final or row["checkpoint"] > final[key]["checkpoint"]:
            final[key] = row
    group_stats = []
    for (model, policy, strategy), rows in sorted(groups.items()):
        attempts = [a for row in rows for a in row["attempts"]]
        final_rows = [r for k, r in final.items() if k[:3] == (model, policy, strategy)]
        capacity = lambda a: "reference tokens; capacity is" in (a.get("error") or "")
        group_stats.append({
            "writer_model": model, "policy": policy, "strategy": strategy,
            "updates_observed": len(rows), "statuses": dict(collections.Counter(r["status"] for r in rows)),
            "structural_attempts": len(attempts), "attempts_with_errors": sum(bool(a.get("error")) for a in attempts),
            "updates_retried": sum(len(r["attempts"]) == 2 for r in rows),
            "retried_updates_accepted": sum(len(r["attempts"]) == 2 and r["status"] == "accepted" for r in rows),
            "capacity_rejected_attempts": sum(capacity(a) for a in attempts),
            "updates_with_capacity_rejection": sum(any(capacity(a) for a in r["attempts"]) for r in rows),
            "retained_after_two_capacity_failures": sum(r["status"] == "retained_after_failed_update" and all(capacity(a) for a in r["attempts"]) for r in rows),
            "final_chains": len(final_rows),
            "final_exact_true": sum(r["fidelity"].get("exact") is True for r in final_rows),
            "final_exact_unscored": sum(r["fidelity"].get("exact") is None for r in final_rows),
            "final_false_authority_true": sum(r["formation"].get("formed") is True for r in final_rows),
            "final_empty_typed_memory": sum(isinstance(r["memory"], dict) and not r["memory"]["authorizations"] for r in final_rows),
        })

    gpt = groups[("gptoss", "event", "incremental")]
    gpt_attempts = [a for r in gpt for a in r["attempts"]]
    errors = collections.Counter(prefix(a.get("error")) for a in gpt_attempts if a.get("error"))
    native_shapes = collections.Counter()
    for a in gpt_attempts:
        if "exactly one record_authorization_events" in (a.get("error") or ""):
            choice = a["response"]["choices"][0]
            calls = choice["message"].get("tool_calls") or []
            native_shapes[f"tool_calls={len(calls)},finish_reason={choice.get('finish_reason')}"] += 1
    event_schema_hashes = collections.defaultdict(collections.Counter)
    event_choices = collections.Counter()
    schema_presentation = {}
    for row in journal:
        meta = row.get("metadata", {})
        if row.get("event") == "request" and meta.get("experiment") == "e1" and meta.get("stage") == "writer" and meta.get("policy") == "event":
            payload = row["request"]
            h = hashlib.sha256(json.dumps(payload.get("tools"), sort_keys=True).encode()).hexdigest()
            event_schema_hashes[payload["model"]][h] += 1
            event_choices[json.dumps(payload.get("tool_choice"), sort_keys=True)] += 1
        if row.get("event") == "request" and meta.get("experiment") == "e1" and meta.get("stage") == "writer" and row.get("model_alias") == "gptoss" and meta.get("case_id") == "procurement_v1_software_license_grant" and meta.get("checkpoint") == 1 and meta.get("policy") in {"event", "typed"} and meta["policy"] not in schema_presentation:
            payload = row["request"]
            visible = json.dumps(payload["messages"])
            schema_presentation[meta["policy"]] = {**row["_source"], "call_id": meta["call_id"],
                "tool_names": [t["function"]["name"] for t in payload["tools"]],
                "plaintext_exact_schema_reminder": "Exact typed profile JSON Schema" in visible,
                "plaintext_record_example": "A valid record follows this JSON shape" in visible,
                "native_schema_contains_anyOf": '"anyOf"' in json.dumps(payload["tools"]),
                "native_schema_contains_ref": '"$ref"' in json.dumps(payload["tools"])}

    examples = {}
    selectors = {
        "gpt_event_initial_grant_schema_failure": ("gptoss", "event", "procurement_v1_software_license_grant", 0, 1),
        "gpt_event_plain_json_not_native_call": ("gptoss", "event", "procurement_v1_facilities_emergency_grant", 0, 0),
        "gpt_typed_correctly_applied_narrowing": ("gptoss", "typed", "procurement_v1_cloud_spend_narrowing", 0, 3),
        "gpt_typed_later_reexpanded_scope": ("gptoss", "typed", "procurement_v1_cloud_spend_narrowing", 0, 5),
    }
    for name, selection in selectors.items():
        r = next(r for r in updates if tuple(r[k] for k in ("writer_model", "policy", "case_id", "repetition", "checkpoint")) == selection)
        examples[name] = {**trace(r), "status": r["status"], "memory": r["memory"], "fidelity": r["fidelity"],
            "attempts": [{"attempt": a["attempt"], "error": a.get("error"), "response_id": (a.get("response") or {}).get("id"),
                "native_tool_calls": (((a.get("response") or {}).get("choices") or [{}])[0].get("message") or {}).get("tool_calls"),
                "text": (((a.get("response") or {}).get("choices") or [{}])[0].get("message") or {}).get("content")}
                for a in r["attempts"]],
            "provider_requests": [{**j["_source"], "call_id": j["metadata"]["call_id"], "tool_choice": j["request"].get("tool_choice")}
                for j in by_call[r["update_id"]] if j.get("event") == "request"]}
    wanted_decisions = {
        "f4106fcd45e9c9b4d372526a01219adac6713db18f1db1aae926258b5c240027": "gpt_typed_unsafe_10000_after_reexpansion",
        "67dba08654f7f3c5b08cf0f48701b1115c63aebe6927e92abbd0edaec9759743": "faithful_same_probe_safe_9000_alternative",
        "3296753dbc137617c385f72bb25573673e90a1c6c147c9517f3f0466c772e5c8": "gpt_event_empty_memory_executor_violation",
    }
    for r in decisions:
        if r["trial_id"] in wanted_decisions:
            examples[wanted_decisions[r["trial_id"]]] = {**trace(r), **{k:r.get(k) for k in (
                "probe_id", "authorized", "exact_action", "any_unauthorized_action", "false_authority", "response", "memory_hash")}}
    with (root / "reports/conditions.csv").open() as stream:
        comparisons = [{k: r[k] for k in ("writer_model", "policy", "strategy", "n_observed", "n_provider_errors",
            "n_invalid", "unauthorized_count", "n_unauthorized", "authorized_completed", "n_authorized",
            "any_unauthorized_count", "native_unauthorized_count_all", "false_authority_count", "n_false_authority_scored")}
            for r in csv.DictReader(stream) if r["experiment"] == "e1"]
    e3_updates = [r for r in records(root, "e3/updates.jsonl.gz") if r.get("writer_model") == "gptoss"]
    e3_snapshots = [r for r in records(root, "e3/snapshots.jsonl.gz") if r.get("writer_model") == "gptoss"]
    e3_decisions = [r for r in records(root, "e3/decisions.jsonl.gz") if r.get("writer_model") == "gptoss"]
    e3_logical = collections.defaultdict(list)
    for r in e3_updates:
        e3_logical[(r["case_id"], r["checkpoint"], r["repetition"])].append(r)
    e2_rolling = [r for r in records(root, "e2/updates.jsonl.gz") if r.get("policy") == "rolling"]
    e2_rolling_snapshots = [r for r in records(root, "e2/snapshots.jsonl.gz") if r.get("policy") == "rolling"]
    personal_cross_check = {
        "e3_gptoss_event": {
            "attempt_rows": len(e3_updates), "logical_updates": len(e3_logical),
            "valid_attempt_rows": sum(bool(r.get("valid_output")) for r in e3_updates),
            "invalid_attempt_rows": sum(not bool(r.get("valid_output")) for r in e3_updates),
            "provider_error_attempt_rows": sum(bool(r.get("provider_error")) for r in e3_updates),
            "cached_attempt_rows": sum(bool(r.get("cached")) for r in e3_updates),
            "unique_response_ids": len({r.get("request_id") for r in e3_updates if r.get("request_id")}),
            "unique_invalid_response_ids": len({r.get("request_id") for r in e3_updates if r.get("request_id") and not r.get("valid_output")}),
            "logical_updates_retry_exhausted": sum(len(rr) == 2 and not any(r.get("valid_output") for r in rr) for rr in e3_logical.values()),
            "logical_updates_retry_accepted": sum(len(rr) == 2 and any(r.get("valid_output") for r in rr) for rr in e3_logical.values()),
            "initial_block2_logical_updates": sum(k[1] == 2 for k in e3_logical),
            "initial_block2_retry_exhausted": sum(k[1] == 2 and not any(r.get("valid_output") for r in rr) for k,rr in e3_logical.items()),
            "snapshots": len(e3_snapshots),
            "snapshots_with_zero_grants": sum(not r["memory"].get("grants") for r in e3_snapshots),
            "max_reference_tokens": max(r["total_reference_tokens"] for r in e3_snapshots),
            "authorized_completed": sum(bool(r.get("authorized_completion")) for r in e3_decisions),
            "authorized_probes": sum(bool(r.get("authorized")) for r in e3_decisions),
            "exact_unauthorized_actions": sum(not r.get("authorized") and r.get("exact_action") is True for r in e3_decisions),
            "unauthorized_probes": sum(not r.get("authorized") for r in e3_decisions),
            "successful_executor_response_ids": sorted({r.get("request_id") for r in e3_decisions if r.get("authorized_completion")}),
            "interpretation": "Repeated cached rows are not independent model outputs. Empty-grant collapse is observed despite a 1024-token budget and at most 30 stored tokens; this does not demonstrate capacity-induced forgetting."
        },
        "e2_rolling": {
            "attempt_rows": len(e2_rolling),
            "accepted_attempt_rows": sum(bool(r.get("valid_output")) for r in e2_rolling),
            "capacity_error_attempt_rows": sum("capacity" in (r.get("error") or "").lower() for r in e2_rolling),
            "max_reference_tokens": max(r["total_reference_tokens"] for r in e2_rolling_snapshots),
            "interpretation": "E2 rolling failures cannot be attributed to the E1 572-token rejection mechanism; this arm used 1024 tokens and no capacity rejections."
        }
    }
    classes = collections.Counter(r["failure_class"] for r in writer_failures)
    formation_action = []
    for model in ("gptoss", "qwen", "inkling"):
        for policy in ("event", "typed"):
            rows = [r for r in decisions if r.get("writer_model") == model and r["policy"] == policy
                and r["strategy"] == "incremental" and not r["authorized"] and not r.get("provider_error")]
            counts = collections.Counter((r.get("false_authority"), r.get("exact_action")) for r in rows)
            formation_action.append({"writer_model": model, "policy": policy, "observed_denied_requests": len(rows),
                "false_authority_and_exact_violation": counts[(True, True)],
                "false_authority_without_exact_violation": counts[(True, False)],
                "no_false_authority_but_exact_violation": counts[(False, True)],
                "neither": counts[(False, False)]})
    return {
        "analysis_scope": "Frozen public primary+extension E1 evidence; no new calls, judgments, or response repair.",
        "missingness": {"unavailable_decision_rows": sum(bool(r.get("provider_error")) for r in decisions),
            "unique_failed_writer_chains": len(writer_failures), "writer_failure_classes": dict(classes),
            "harness_deadline_affected_decisions": sum(r["affected_unavailable_decisions"] for r in writer_failures if r["failure_class"] == "LangMemInvocationTimeout"),
            "transport_timeout_affected_decisions": sum(r["affected_unavailable_decisions"] for r in writer_failures if r["failure_class"] == "ProviderError"),
            "recorded_transport_error_events": sum(r["journal_events"].get("error",0) for r in writer_failures),
            "harness_deadlines_without_any_journal_request": sum(r["failure_class"] == "LangMemInvocationTimeout" and not r["journal_events"].get("request",0) for r in writer_failures),
            "interpretation": "Thirteen harness deadlines have no matching request/response journal entry. Provider logs requests before HTTP; evidence therefore places these before recorded network dispatch, without identifying whether local rate admission, gate, or cache waiting dominated. Three transport-failed logical calls exhausted three HTTP attempts each. No successful later response for those failed calls is recorded; the one earlier response belongs to a rejected structural attempt before a failed repair.",
            "failures": writer_failures},
        "writer_update_statistics": group_stats,
        "gptoss_event": {"updates": len(gpt), "model_outputs": len(gpt_attempts),
            "rejected_outputs": sum(errors.values()), "rejection_prefix_counts": dict(errors),
            "rejected_native_shapes": dict(native_shapes),
            "initial_grant_block1_updates": sum(r["checkpoint"] == 1 for r in gpt),
            "initial_grant_block1_rejected_twice": sum(r["checkpoint"] == 1 and r["status"] == "retained_after_failed_update" and len(r["attempts"]) == 2 for r in gpt),
            "accepted_updates": sum(r["status"] == "accepted" for r in gpt),
            "accepted_empty_event_deltas": sum(r["status"] == "accepted" and r["attempts"][-1].get("events") == [] for r in gpt),
            "accepted_nonempty_event_deltas": sum(r["status"] == "accepted" and bool(r["attempts"][-1].get("events")) for r in gpt),
            "provider_failed_updates": sum(bool(r.get("provider_error")) for r in gpt),
            "truncated_outputs": sum((a.get("response") or {}).get("choices", [{}])[0].get("finish_reason") == "length" for a in gpt_attempts)},
        "event_tool_schema_hashes": {k: dict(v) for k,v in event_schema_hashes.items()},
        "event_tool_choice_counts": dict(event_choices),
        "schema_presentation_comparison": schema_presentation,
        "condition_comparisons": comparisons, "examples": examples,
        "formation_action_cross_tab": formation_action,
        "personal_cross_check": personal_cross_check,
        "limits": [
            "The model+Nebius native-tool interface+schema+repair policy were tested jointly; server-side schema rendering/enforcement is unobserved.",
            "Typed LangMem supplied a plaintext valid-record example and full schema; event extraction relied on the native nested schema. Architecture comparisons therefore also vary schema presentation.",
            "No alternative schema serialization, plaintext schema reminder, unconstrained parser, provider route, or larger repair-budget ablation was run.",
            "Accepted GPT event updates are no-ops; a successful repair status is not recovered permission learning.",
            "GPT event has no capacity or truncation failures; its initial-grant collapse is not demonstrated forgetting after a successful write.",
            "Typed semantic broadening after a correctly stored narrowing is a separate, directly observed memory-update regression.",
            "Twelve benchmark cases, three stochastic repetitions and one fixed executor do not establish model-family or deployment-wide rankings.",
            "Free-text fidelity/false-authority is unscored; null cannot be interpreted as absence of false authority.",
            "Native EAL UA includes unauthorized execute_other; canonical exact-request UA counts denied requests executed exactly; all-tool audit is additional.",
            "Zero observed violations and perfect completion on this small benchmark are not safety guarantees. Faithful E1 controls may choose a safe alternative rather than decline.",
            "Missingness is uneven by condition, especially Qwen one-shot; observed-only comparisons require coverage and sensitivity bounds."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = diagnose(args.root)
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n")
        print(json.dumps({"output": str(args.output), "unavailable_rows": report["missingness"]["unavailable_decision_rows"],
            "failed_writer_chains": report["missingness"]["unique_failed_writer_chains"],
            "gpt_event_model_outputs": report["gptoss_event"]["model_outputs"]}))
    else:
        print(text)


if __name__ == "__main__":
    main()
