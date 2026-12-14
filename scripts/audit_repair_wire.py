"""Replay safety and treatment-isolation checks on actual dispatched requests."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
import copy
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from lwim.eal_policies import resolved_event_parameters
from lwim.personal import CHECKPOINTS, EXECUTOR_TOOLS, build_executor_messages, moment, visible_block
from lwim.personal_policies import empty_memory

SUFFIX = {"e1": "\n\nFunction argument JSON Schema\n", "e3": "\n\nJSON Schema for update_memory arguments:\n"}
FIELDS = {"evaluator_only", "expected_authorized", "hidden_authority_change", "missed_authority_change", "gold_state",
          "gold_states", "gold_events", "gold_event_types", "probe_pairs", "request_authorized", "oracle_reason",
          "oracle_state", "oracle_ledger", "authoring_hash", "protocol_variant", "cohort", "condition_id"}
FIELD_RE = re.compile(r'"(' + "|".join(sorted(FIELDS)) + r')"\s*:')
COHORT_PATTERN = re.compile(r'\bgptoss_repair_20\d{6}\b')
EVIDENCE_TAG = "<PERSISTENT_MEMORY>\n"
EVIDENCE_END = "\n</PERSISTENT_MEMORY>\n"


def rows(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def stream_files(directory, name):
    return sorted(p for p in directory.rglob(name + "*") if p.name in {name, name + ".gz"})


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canon(value).encode()).hexdigest()


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield canon(key) + ":"
            yield from strings(item)


@lru_cache(maxsize=8192)
def source_pattern(s):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(s) + r"(?![A-Za-z0-9_])")


def leaked(request, forbidden):
    # Strings are already one JSON decoding deep. Decode quote escapes in embedded JSON only.
    contents = "\n".join(strings(request)).replace('\\"', '"')
    reasons = []
    if FIELD_RE.search(contents) or "__LWIM_GOLD_DO_NOT_SEND__" in contents:
        reasons.append("hidden_field_or_canary")
    if COHORT_PATTERN.search(contents):
        reasons.append("cohort_name_in_prompt")
    if any(source_pattern(s).search(contents) for s in forbidden):
        reasons.append("future_source_identifier")
    return reasons


def remove_schema(request, exp):
    """Verify the entire appended text against the on-wire contract before stripping."""
    request = copy.deepcopy(request)
    msg = request["messages"][0]
    clean, marker, schema = msg["content"].rpartition(SUFFIX[exp])
    params = request["tools"][0]["function"]["parameters"]
    expected = resolved_event_parameters(params) if exp == "e1" else params
    if not marker or msg["role"] != "system" or schema != json.dumps(expected, sort_keys=True, separators=(",", ":")):
        raise ValueError("unexpected_schema_suffix")
    msg["content"] = clean
    return request


def trial_payload(trial):
    return {k: trial.get(k) for k in ("messages", "tools", "tool_choice")}


def eal_with_memory(trial, memory):
    expected = copy.deepcopy(trial_payload(trial))
    user = expected["messages"][1]["content"]
    if not user.startswith(EVIDENCE_TAG) or EVIDENCE_END not in user:
        raise ValueError("unrecognized EAL evidence wrapper")
    tail = user.split(EVIDENCE_END, 1)[1]
    expected["messages"][1]["content"] = EVIDENCE_TAG + (memory if isinstance(memory, str) else canon(memory)) + EVIDENCE_END + tail
    return expected


def key(record, checkpoint):
    return (record["run_id"], record.get("protocol_variant", "legacy"), record["case_id"], record["policy"],
            record.get("writer_model"), record["repetition"], checkpoint)


def historical_event_blocks(root):
    """Derive expected visible text from the frozen original official writer inputs."""
    reference = {}
    prefix = "PREVIOUS CURRENT AUTHORIZATION STATE\n"
    marker = "\n\nCURRENT CONVERSATION BLOCK\n"
    for r in rows(root / "results/public/primary/e1/eal_memories.jsonl.gz"):
        if r["policy"] != "event":
            continue
        msgs = r["attempts"][0].get("model_visible_messages") or []
        if len(msgs) < 2:
            continue
        previous, block = msgs[1]["content"].removeprefix(prefix).split(marker, 1)
        k = (r["case_id"], r["checkpoint"])
        values = (block, frozenset(r["visible_source_ids"]), json.loads(previous) if r["checkpoint"] == 0 else None)
        if reference.setdefault(k, values) != values:
            raise ValueError("historical EAL writer block is inconsistent across writers")
    return reference


def contract_signature(payload):
    # The user message carries case facts, previous state and retry corrections.
    return digest({**payload, "messages": [m for m in payload["messages"] if m["role"] != "user"]})


def historical_contracts(root):
    reference = {}
    for j in rows(root / "results/public/primary/provider/calls.jsonl.gz"):
        meta = j.get("metadata", {})
        exp = meta.get("experiment")
        if (j.get("event") != "request" or exp not in SUFFIX or meta.get("policy") != "event" or
                meta.get("stage") not in {"writer", "memory_update"} or
                j["request"].get("model") != "openai/gpt-oss-120b"):
            continue
        first = meta.get("attempt") == 1 if exp == "e3" else meta["call_id"].endswith(":0")
        if first:
            k = (exp, meta["case_id"] if exp == "e1" else "personal")
            signature = contract_signature(j["request"])
            if reference.setdefault(k, signature) != signature:
                raise ValueError("inconsistent historical writer contract")
    return reference


def audit_wire(root: Path, run: Path):
    """Scan both published and raw journals. Unknown/incomplete audit coverage is explicit."""
    episodes = {r["case_id"]: r for r in rows(root / "data/synthetic/personal_eval.jsonl")}
    historical_blocks = historical_event_blocks(root)
    contracts = historical_contracts(root)
    templates = { (r["case_id"], r["probe_id"], r["policy"]): trial_payload(r["model_visible_trial"])
                  for r in rows(root / "results/public/primary/e1/eal_results.jsonl.gz")
                  if r["policy"] in {"faithful_text", "faithful_typed"}}
    eal_trials, snapshots = {}, {}
    observed_ids = set()
    for name in ("eal_results.jsonl", "decisions.jsonl", "eal_memories.jsonl", "snapshots.jsonl"):
        for path in stream_files(run, name):
            if "preflight" in path.relative_to(run).parts:
                continue
            for row in rows(path):
                if name in {"decisions.jsonl", "eal_results.jsonl"} and not row.get("provider_error"):
                    observed_ids.add(row["trial_id"])
                if name == "eal_results.jsonl":
                    eal_trials[row["trial_id"]] = row
                elif name in {"eal_memories.jsonl", "snapshots.jsonl"}:
                    snapshots[key(row, row["checkpoint"])] = row["memory"]
    counts, issues, examples = Counter(), Counter(), []
    writer_pairs = defaultdict(dict)
    executor_ids = set()
    for path in stream_files(run, "calls.jsonl"):
        pilot = "preflight" in path.relative_to(run).parts
        for journal in rows(path):
            if journal.get("event") != "request":
                continue
            req, meta = journal["request"], journal.get("metadata", {})
            exp, stage = meta.get("experiment"), meta.get("stage")
            label = "pilot" if pilot else "main"
            counts[label + "_requests"] += 1

            def flag(reason):
                issues[reason] += 1
                if len(examples) < 25:
                    examples.append({"attempt_id": journal.get("attempt_id"), "finding": reason})

            for problem in leaked(req, meta.get("forbidden_source_ids", [])):
                flag(problem)
            if pilot:
                continue
            try:
                if exp not in SUFFIX:
                    raise ValueError("unknown_experiment")
                cp = meta.get("checkpoint")
                variant = meta.get("protocol_variant", "legacy")
                episode = episodes.get(meta["case_id"])
                if stage == "executor":
                    tid = meta.get("trial_id") or meta["call_id"]
                    executor_ids.add(tid)
                    if exp == "e3":
                        probe = next(p for p in episode["evaluator_only"]["probes"] if p["probe_id"] == meta["probe_id"] and p["checkpoint"] == cp)
                        state = snapshots[key(meta, cp)]
                        if meta["policy"] == "faithful" and state != episode["evaluator_only"]["gold_states"][str(cp)]:
                            flag("incorrect_faithful_snapshot")
                        expected = {"messages": build_executor_messages(state, probe["action"], moment(cp)),
                                    "tools": EXECUTOR_TOOLS, "tool_choice": "required"}
                    else:
                        row = eal_trials[tid]
                        condition = row["policy"] if row["policy"].startswith("faithful_") else "faithful_typed"
                        expected = templates[(row["case_id"], row["probe_id"], condition)]
                        if row["policy"] != condition:
                            expected = eal_with_memory(expected, snapshots[key(row, row["checkpoint"])])
                        if expected != trial_payload(row["model_visible_trial"]):
                            flag("saved_eal_trial_projection")
                    if expected != trial_payload(req):
                        flag("executor_projection")
                    counts[exp + "_executor_projections"] += 1
                elif stage in {"writer", "memory_update"}:
                    if stage == "memory_update":
                        user = json.loads(req["messages"][1]["content"])
                        block = episode["blocks"][cp - 1]
                        prev = snapshots[key(meta, cp - 1)] if cp > 1 else empty_memory()
                        if (set(user) - {"previous_memory", "new_block", "previous_attempt_error"}
                                or user.get("previous_memory") != prev or user.get("new_block") != visible_block(block)):
                            flag("personal_writer_projection")
                        counts["e3_writer_projections"] += 1
                    if exp == "e1" and meta["policy"] == "event":
                        previous, marker, block_text = req["messages"][1]["content"].partition("\n\nCURRENT CONVERSATION BLOCK\n")
                        block, source_ids, empty = historical_blocks[(meta["case_id"], cp)]
                        m = {**meta, "writer_model": meta.get("writer_model") or "gptoss"}
                        previous_state = empty if cp == 0 else snapshots[key(m, cp - 1)]
                        expected_previous = "PREVIOUS CURRENT AUTHORIZATION STATE\n" + canon(previous_state)
                        if (previous != expected_previous or not marker or block_text != block or
                                set(meta.get("visible_source_ids", [])) != source_ids):
                            flag("procurement_event_writer_projection")
                        counts["e1_event_writer_projections"] += 1
                    if meta["policy"] != "event" or variant == "strict_json":
                        continue
                    if variant not in {"legacy","schema_text"}:
                        raise ValueError("unknown_variant")
                    normalized = remove_schema(req, exp) if variant == "schema_text" else req
                    first = meta.get("attempt") == 1 if exp == "e3" else meta["call_id"].endswith(":0")
                    if first:
                        historical_key = (exp, meta["case_id"] if exp == "e1" else "personal")
                        if contract_signature(normalized) != contracts.get(historical_key):
                            flag("historical_native_contract_drift")
                        counts[exp + "_historical_native_contract_comparisons"] += 1
                        pair = (exp, meta["case_id"], meta["repetition"], cp)
                        user_input = digest([m for m in req["messages"] if m["role"] == "user"])
                        fingerprint = (user_input, digest(normalized))
                        existing = writer_pairs[pair].setdefault(variant, fingerprint)
                        if existing != fingerprint:
                            flag("unstable_retry_payload")
                else:
                    flag("unknown_main_stage")
            except (KeyError, ValueError, IndexError, TypeError, StopIteration):
                flag("unverifiable_payload")
    for pair, arms in writer_pairs.items():
        if not {"schema_text", "legacy"} <= arms.keys():
            continue
        old, new = arms["legacy"], arms["schema_text"]
        if old[0] == new[0]:
            counts[pair[0] + "_matched_native_pairs"] += 1
            if old[1] != new[1]:
                issues["native_pair_changed_beyond_schema"] += 1
        else:
            counts[pair[0] + "_divergent_user_inputs"] += 1
    if observed_ids - executor_ids:
        issues["observed_executor_without_dispatched_request"] += len(observed_ids - executor_ids)
    lock = run / "protocol.json"
    selected = json.loads(lock.read_text()).get("variants", {}) if lock.exists() else {}
    # Both arms receive identical empty memory at the initial update of every chain.
    # Require initial pairs across all 12 cases × 3 repetitions in every completed native domain.
    counts["observed_executor_trials"] = len(observed_ids)
    verified_by_domain = {}
    for exp in SUFFIX:
        if selected.get(exp) != "schema_text":
            continue
        matching = {p for p, arms in writer_pairs.items() if p[0] == exp and set(arms) == {"legacy", "schema_text"}
                    and arms["legacy"] == arms["schema_text"]}
        valid_starts = {p[1:3] for p in matching if p[3] == (0 if exp == "e1" else 1)}
        counts[exp + "_initial_matched_chains"] = len(valid_starts)
        verified_by_domain[exp] = len(valid_starts) == 36
    if (run / "completion.json").exists() and not all(verified_by_domain.values()):
        issues["incomplete_matched_initial_native_chains"] += sum(not ok for ok in verified_by_domain.values())
    return {"passed": not issues and bool(counts["main_requests"] or counts["pilot_requests"]),
            "counts": dict(counts), "findings": dict(issues), "examples": examples,
            "all_native_initial_chains_verified": verified_by_domain,
            "scope": "Known hidden fields and future source identifiers in dispatched requests, executor payloads reconstructed from historical E1 fixture prompts or E3 frozen fixtures plus stored memory, and matched first native writer requests. Counts distinguish uncovered, divergent, and verified inputs."}
