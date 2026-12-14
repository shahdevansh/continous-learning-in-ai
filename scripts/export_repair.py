#!/usr/bin/env python3
"""Publish and verify the GPT-OSS follow-up without copying private run directories."""
from __future__ import annotations

import argparse
import hashlib
from collections import Counter
import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
from export_public import EMAIL, SYNTHETIC_EMAIL_DOMAINS, Sanitizer, encode, export_file, file_sha256, load_secrets


class RepairSanitizer(Sanitizer):
    """Preserve scored actions and submitted prompts, excluding private reasoning traces."""

    def clean(self, value, parent_key=""):
        if isinstance(value, dict):
            filtered = dict(value)
            # Native event/executor results are scored from tool calls. Preserve malformed
            # prose as evidence, with unexpected email addresses replaced by stable tokens.
            if filtered.get("role") == "assistant" and isinstance(filtered.get("content"), str):
                def redact_generated_address(match):
                    domain = match.group(1).lower()
                    if domain in SYNTHETIC_EMAIL_DOMAINS or domain.endswith(".invalid"):
                        return match.group()
                    self.changes["masked_email_in_assistant_text"] += 1
                    short_hash = hashlib.sha256(match.group().encode()).hexdigest()[:12]
                    return "[masked-email-" + short_hash + "]"
                filtered["content"] = EMAIL.sub(redact_generated_address, filtered["content"])
            for field in ("reasoning", "reasoning_content", "reasoning_details", "prompt_logprobs",
                          "prompt_token_ids", "completion_token_ids"):
                if field in filtered and filtered[field]:
                    filtered.pop(field)
                    self.changes["removed_provider_" + field] += 1
            return super().clean(filtered, parent_key)
        return super().clean(value, parent_key)


def rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def record_files(run):
    for name in ("eal_memories", "eal_results", "snapshots", "decisions", "updates"):
        for path in sorted(run.glob(f"e[13]/*/{name}.jsonl*")):
            if path.name in {name + ".jsonl", name + ".jsonl.gz"}:
                yield path


def record_identity_audit(run):
    """Detect duplicates even when a resumed writer minted a new ID for the same cell."""
    unit_keys = set()
    row_ids = set()
    response_owners = {}
    cache_owners = {}
    counts = Counter()
    issues = []
    for path in record_files(run):
        for index, row in enumerate(rows(path), 1):
            kind = row["record_type"]
            experiment = row["experiment"]
            counts[experiment + "_" + kind] += 1
            key = tuple(row.get(k) for k in (
                "experiment", "cohort", "protocol_variant", "policy", "writer_model",
                "case_id", "repetition", "checkpoint", "strategy",
            )) + (kind, row.get("probe_id"), row.get("attempt"))
            ref = (path.relative_to(run).as_posix(), index)
            if key in unit_keys:
                issues.append(["duplicate_logical_cell", *ref])
            unit_keys.add(key)
            if kind != "snapshot":
                identity = (kind, row.get("trial_id") if kind == "decision" else row.get("update_id"),
                            row.get("attempt"))
                if not identity[1] or identity in row_ids:
                    issues.append(["missing_or_duplicate_record_id", *ref])
                row_ids.add(identity)

            # One EAL update can record two structural attempts. Each attempt has
            # its own logical cache identity even if the final state stayed identical.
            if kind == "snapshot":
                continue
            for n, attempt in enumerate(row.get("attempts", [row])):
                for field, owners in (("request_id", response_owners), ("cache_key", cache_owners)):
                    value = attempt.get(field)
                    if value:
                        if value in owners and owners[value] != (key, n):
                            issues.append(["shared_" + field, *ref])
                        owners[value] = key, n
                if kind == "decision" and not row.get("provider_error") and not attempt.get("request_id"):
                    issues.append(["missing_observed_response_id", *ref])

    # The frozen design has 2,160 rows. A blocked domain still counts towards the
    # original plan and must remain visible in the denominator.
    expected = {"e1": 1296, "e3": 864}
    coverage = {e: {"planned": n, "recorded": counts[e + "_decision"]} for e, n in expected.items()}
    for e, c in coverage.items():
        if c["recorded"] > c["planned"]:
            issues.append(["too_many_decisions", e])
    return {"passed": not issues, "counts": dict(counts), "decision_coverage": coverage,
            "complete": all(c["planned"] == c["recorded"] for c in coverage.values()),
            "unique_response_ids": len(response_owners), "unique_cache_keys": len(cache_owners),
            "issue_count": len(issues), "first_issues": issues[:30]}


def journal_identity_audit(run):
    """Track cache owners and fresh provider response IDs across all transport attempts."""
    requests, responses, cache_owners, answer_owners = {}, set(), {}, {}
    issues, stats = [], Counter()
    fingerprints, models, rendered, by_arm = Counter(), Counter(), Counter(), Counter()
    for path in sorted(run.rglob("calls.jsonl*")):
        if path.name not in {"calls.jsonl", "calls.jsonl.gz"}:
            continue
        for n, row in enumerate(rows(path), 1):
            event = row.get("event")
            if event not in {"request", "response", "cache_hit"}:
                continue
            loc = [str(path.relative_to(run)), n]
            meta = row.get("metadata") or {}
            logical = meta.get("repeat_id")
            if not logical:
                issues.append(["missing_resume_identity", *loc])
            owner = (meta.get("experiment"), meta.get("stage"), logical, meta.get("attempt"))
            cache_key = row["cache_key"]
            if cache_key in cache_owners and cache_owners[cache_key] != owner:
                issues.append(["cache_key_crosses_logical_calls", *loc])
            cache_owners[cache_key] = owner
            stats[event] += 1
            if event == "cache_hit":
                continue
            attempt_id = row["attempt_id"]
            if event == "request":
                if attempt_id in requests:
                    issues.append(["duplicate_transport_request", *loc])
                requests[attempt_id] = cache_key
            else:
                if attempt_id in responses or requests.get(attempt_id) != cache_key:
                    issues.append(["unmatched_or_duplicate_response", *loc])
                responses.add(attempt_id)
                envelope = row.get("response") or {}
                if row.get("status_code") == 200:
                    models[str(envelope.get("model") or "unreported")] += 1
                    fp = str(envelope.get("system_fingerprint") or "unreported")
                    fingerprints[fp] += 1
                    by_arm[(str(meta.get("experiment")), str(meta.get("stage")), str(meta.get("policy")),
                            str(meta.get("protocol_variant")), fp)] += 1
                    for field in ("prompt_text", "prompt_token_ids"):
                        rendered[field] += int(bool(envelope.get(field)))
                identity = envelope.get("id")
                if identity and identity in answer_owners and answer_owners[identity] != owner:
                    issues.append(["provider_id_crosses_logical_calls", *loc])
                if identity:
                    answer_owners[identity] = owner
    # Every observed score and accepted update must reference a recorded network
    # generation with the same physical cache key. This catches forged or
    # misjoined result rows even if all IDs happen to be individually unique.
    linked = 0
    for path in record_files(run):
        for n, row in enumerate(rows(path), 1):
            if row["record_type"] == "snapshot":
                continue
            for a in row.get("attempts", [row]):
                reply_id = a.get("request_id")
                if not reply_id:
                    continue
                owner = answer_owners.get(reply_id)
                if owner is None or cache_owners.get(a.get("cache_key")) != owner:
                    issues.append(["result_response_missing_or_misjoined", str(path.relative_to(run)), n])
                else:
                    linked += 1
    return {"passed": bool(requests) and not issues, "events": dict(stats),
            "result_attempts_linked_to_provider": linked,
            "dispatches_without_http_response": len(requests.keys() - responses),
            "unique_provider_response_ids": len(answer_owners),
            "returned_model_counts": dict(models), "system_fingerprint_counts": dict(fingerprints),
            "fingerprints_by_arm": [dict(experiment=e, stage=s, policy=p, variant=v, fingerprint=f, responses=n)
                                    for (e, s, p, v, f), n in sorted(by_arm.items())],
            "nonempty_returned_prompt_fields": dict(rendered), "issue_count": len(issues),
            "first_issues": issues[:30]}


def accounting(root, run):
    path = run / "budget.sqlite"
    wal = run / "budget.sqlite-wal"
    # Export begins only after completion. Opening a checkpointed WAL database
    # as immutable avoids creating -wal/-shm sidecars in read-only checkouts.
    options = "?mode=ro" if wal.exists() and wal.stat().st_size > 0 else "?mode=ro&immutable=1"
    with sqlite3.connect(path.as_uri() + options, uri=True) as db:
        data = db.execute(
            "SELECT status,COUNT(*),SUM(charged_usd),SUM(reserved_usd) "
            "FROM attempts GROUP BY status ORDER BY status"
        ).fetchall()
        run_cap = float(db.execute("SELECT value FROM settings WHERE key='cap_usd'").fetchone()[0])
    if any(row[0] == "reserved" for row in data):
        raise ValueError("Live or unreconciled budget reservations remain")
    prior = json.loads((root / "results/public/accounting_manifest.json").read_text())
    accounted = sum(row[2] for row in data)
    return {"status_counts": {s: n for s, n, _, _ in data},
            "gate_and_matrix_accounted_usd": accounted,
            "usage_priced_usd": sum(c for s, _, c, _ in data if s == "settled"),
            "uncertain_upper_bound_usd": sum(c for s, _, c, _ in data if s != "settled"),
            "previous_project_accounted_usd": prior["conservative_total_usd"],
            "combined_project_accounted_usd": prior["conservative_total_usd"] + accounted,
            "rerun_cap_usd": run_cap, "project_cap_usd": prior["cap_usd"]}


def allowed_files(run):
    top = ["protocol.json", "completion.json", "preflight/gate.json", "preflight/development_fixtures.json",
           "preflight/development_grant_replay.json", "provider/calls.jsonl",
           "provider/model_discovery.json"]
    files = [run / name for name in top]
    for directory in ("preflight", "e1", "e3"):
        base = run / directory
        files.extend(base.rglob("calls.jsonl"))
    for name in ("eal_manifest", "eal_memories", "eal_results"):
        files += list((run / "e1").glob(f"*/{name}." + ("json" if name == "eal_manifest" else "jsonl")))
    for name in ("manifest.json", "summary.json", "snapshots.jsonl", "updates.jsonl", "decisions.jsonl"):
        files.extend((run / "e3").glob("*/" + name))
    for file in sorted(set(files)):
        if not file.is_file():
            continue
        if file.is_symlink() or file.resolve() != file:
            raise ValueError(f"Unexpected link inside private evidence at {file.relative_to(run)}")
        yield file


def check_protocol(root, run, gate_source_hash):
    """Verify frozen source code, fixtures, dependency lock and gate as dispatched."""
    path = run / "protocol.json"
    if not path.exists():
        if any(record_files(run)):
            raise ValueError("Matrix records have no frozen protocol")
        return {"verified_source_files": 0, "status": "no_matrix_started"}
    protocol = json.loads(path.read_text())
    for name, expected_hash in protocol["input_sha256"].items():
        disk = (root / name).resolve()
        if not disk.is_relative_to(root) or file_sha256(disk) != expected_hash:
            raise ValueError(f"Active source differs from frozen rerun input {name}")
    if gate_source_hash != protocol["gate_sha256"]:
        raise ValueError("Gate file used to launch the matrix differs from the preserved source")
    return {"verified_source_files": len(protocol["input_sha256"]), "status": "verified"}


def verify(root):
    from audit_repair_wire import audit_wire
    run = root / "results/public/repair"
    manifest = json.loads((run / "export_manifest.json").read_text())
    for item in manifest["files"]:
        path = root / item["public"]
        if not path.resolve().is_relative_to(run) or file_sha256(path) != item["public_file_sha256"]:
            raise ValueError("Published evidence hash mismatch")
    expected_paths = {root / item["public"] for item in manifest["files"]}
    actual_paths = {p for p in run.rglob("*") if p.is_file()} - {run / "export_manifest.json"}
    if actual_paths != expected_paths:
        raise ValueError("Public evidence inventory contains unexpected or missing files")
    gate_hash = next(i["source_sha256"] for i in manifest["files"] if i["source"].endswith("/preflight/gate.json"))
    if check_protocol(root, run, gate_hash) != manifest["protocol_inputs"]:
        raise ValueError("Frozen input coverage differs from export manifest")
    record_audit = record_identity_audit(run)
    wire = audit_wire(root, run)
    journals = journal_identity_audit(run)
    if record_audit != manifest["records"] or wire != manifest["wire"] or journals != manifest["journal"]:
        raise ValueError("Replayed audit differs from its published evidence")
    return manifest


def export(root):
    from audit_repair_wire import audit_wire
    run = root / "results/repair"
    public = root / "results/public/repair"
    if not (run / "completion.json").exists():
        raise ValueError("Close the run with a completion record before publishing")
    lock_inputs = check_protocol(root, run, file_sha256(run / "preflight/gate.json"))
    ledger = accounting(root, run)
    sanitizer = RepairSanitizer(root, load_secrets(root))
    paths = list(allowed_files(run))
    if not any(path.name == "calls.jsonl" for path in paths):
        raise ValueError("No request journals available")
    if not (run / "preflight/gate.json").is_file():
        raise ValueError("Missing contract verification record")

    # Stage every file before moving any published paths. In particular, an
    # unexpected private identity in a late journal row must abort the export.
    with tempfile.TemporaryDirectory(dir=root / "results", prefix=".repair-export-") as temp:
        staged = Path(temp)
        inventory = []
        for path in paths:
            relative = path.relative_to(run)
            output = staged / relative
            if path.suffix == ".jsonl":
                output = output.with_suffix(".jsonl.gz")
            item = export_file(path, output, root, sanitizer)
            item["public"] = (public / output.relative_to(staged)).relative_to(root).as_posix()
            inventory.append(item)
        record_audit = record_identity_audit(staged)
        wire = audit_wire(root, staged)
        journals = journal_identity_audit(staged)
        if not all(r["passed"] for r in (record_audit, wire, journals)):
            raise ValueError("Evidence audit failed: " + json.dumps({"records": record_audit, "wire": wire, "journal": journals}))
        if journals != journal_identity_audit(run) or record_audit != record_identity_audit(run):
            raise ValueError("Public redaction changed trial identity, response links, or provider accounting")
        manifest = {"schema_version": "lwim.repair.export.v1", "files": inventory, "records": record_audit,
                    "wire": wire, "journal": journals, "protocol_inputs": lock_inputs, "accounting": ledger, "redactions": dict(sanitizer.changes),
                    "public_content_policy": "Provider reasoning and token-level traces are omitted. The scored actions, "
                            "text answers, client requests, usage, timings, and call identities are preserved with "
                            "secret, header and path redactions. Unexpected email addresses in assistant prose are masked.",
                    "replay": "python3 scripts/export_repair.py --verify"}
        for item in inventory:
            destination = root / item["public"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            (staged / destination.relative_to(public)).replace(destination)
        marker = staged / "export_manifest.json"
        marker.write_bytes(encode(manifest))
        marker.replace(public / marker.name)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Recheck published data without raw files or an API key")
    args = parser.parse_args()
    result = verify(ROOT) if args.verify else export(ROOT)
    print(json.dumps({k: result[k] for k in ("accounting", "records")}, indent=2))
