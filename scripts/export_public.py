#!/usr/bin/env python3
"""Export completed synthetic experiment evidence as deterministic, audited gzip.

Only explicitly listed primary/extension/exploratory evidence is eligible. Original files,
the budget ledger, private notes, credentials, and diagnostic runs are untouched.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
JSONL_FILES = (
    "e1/eal_results.jsonl", "e1/eal_memories.jsonl",
    "e2/decisions.jsonl", "e2/updates.jsonl", "e2/snapshots.jsonl",
    "e3/decisions.jsonl", "e3/updates.jsonl", "e3/snapshots.jsonl",
    "provider/calls.jsonl",
)
JSON_FILES = (
    "e1/eal_manifest.json", "e2/manifest.json", "e2/summary.json",
    "e3/manifest.json", "e3/summary.json", "run_lock.json", "run_summary.json",
    "provider/model_discovery.json",
)
SECRET_FIELDS = {"api_key", "access_token", "password", "secret", "bearer_token"}
AUTH_HEADERS = {"authorization", "proxy-authorization", "x-api-key", "api-key"}
SYNTHETIC_EMAIL_DOMAINS = {"example.com", "example.net", "example.org", "test.invalid"}
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as incoming:
        while block := incoming.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def load_secrets(root: Path) -> tuple[str, ...]:
    """Read local credential values solely for exact-match redaction; never print."""
    values = []
    path = root / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.removeprefix("export ").split("=", 1)
            value = value.strip().strip("\"'")
            if value and any(term in key.upper() for term in ("API_KEY", "SECRET", "TOKEN")):
                values.append(value)
    return tuple(sorted(set(values), key=len, reverse=True))


class Sanitizer:
    def __init__(self, root: Path, secrets: tuple[str, ...], home: Path | None = None):
        self.secrets = secrets
        self.paths = sorted({str(root), str(root.resolve()), str(home or Path.home())}, key=len, reverse=True)
        self.changes: Counter[str] = Counter()
        self.email_domains: Counter[str] = Counter()

    def clean(self, value: Any, parent_key: str = "") -> Any:
        if isinstance(value, dict):
            out = {}
            for key, child in value.items():
                name = key.lower()
                if name in AUTH_HEADERS and ("header" in parent_key.lower() or name in {"proxy-authorization", "x-api-key", "api-key"}):
                    self.changes["removed_authentication_header"] += 1
                    continue
                if name in SECRET_FIELDS and child not in (None, "", "[REDACTED]", "[REDACTED_SECRET]"):
                    self.changes["redacted_secret_field"] += 1
                    out[key] = "[REDACTED_SECRET]"
                else:
                    out[key] = self.clean(child, key)
            return out
        if isinstance(value, list):
            return [self.clean(child, parent_key) for child in value]
        if isinstance(value, str):
            for secret in self.secrets:
                occurrences = value.count(secret)
                if occurrences:
                    self.changes["redacted_exact_credential"] += occurrences
                    value = value.replace(secret, "[REDACTED_SECRET]")
            for path in self.paths:
                occurrences = value.count(path)
                if occurrences:
                    self.changes["normalized_local_absolute_path"] += occurrences
                    value = value.replace(path, "PROJECTROOT")
            if "@" in value:
                for match in EMAIL.finditer(value):
                    domain = match.group(1).lower()
                    if domain not in SYNTHETIC_EMAIL_DOMAINS and not domain.endswith(".invalid"):
                        # Fail closed without including a possibly private address in logs.
                        raise ValueError("Unexpected non-synthetic email domain in public evidence")
                    self.email_domains[domain] += 1
            return value
        return value


def encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()


def export_file(source: Path, destination: Path, root: Path, sanitizer: Sanitizer) -> dict:
    before = source.stat()
    original_hash = hashlib.sha256()
    public_hash = hashlib.sha256()
    rows = 0
    changes_before = sanitizer.changes.copy()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".export-", dir=destination.parent)
    os.close(fd)
    temporary_path = Path(temporary)
    try:
        if source.suffix == ".jsonl":
            with source.open("rb") as incoming, temporary_path.open("wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as compressed:
                    for line_number, line in enumerate(incoming, 1):
                        original_hash.update(line)
                        if not line.strip():
                            continue
                        try:
                            payload = json.loads(line)
                        except ValueError:
                            raise ValueError(f"Invalid JSONL in {source.relative_to(root)} at line {line_number}") from None
                        clean = sanitizer.clean(payload)
                        encoded = encode(clean)
                        public_hash.update(encoded)
                        compressed.write(encoded)
                        rows += 1
        else:
            raw = source.read_bytes()
            original_hash.update(raw)
            encoded = encode(sanitizer.clean(json.loads(raw)))
            public_hash.update(encoded)
            temporary_path.write_bytes(encoded)
            rows = 1
        after = source.stat()
        stability = "unchanged_size_and_mtime"
        if before.st_size != after.st_size:
            raise RuntimeError(f"Source changed during export: {source.relative_to(root)}")
        if before.st_mtime_ns != after.st_mtime_ns:
            # iCloud hydration can change metadata while returning identical bytes.
            # A second independent full-file read must prove exact content equality.
            if file_sha256(source) != original_hash.hexdigest() or source.stat().st_size != before.st_size:
                raise RuntimeError(f"Source content changed during export: {source.relative_to(root)}")
            stability = "mtime_changed_but_independent_full_read_hash_identical"
        # Verify decompression/serialization before making the artifact visible.
        if source.suffix == ".jsonl":
            with gzip.open(temporary_path, "rb") as check:
                exported = check.read()
            if len(exported.splitlines()) != rows:
                raise RuntimeError("Public gzip row count mismatch")
        else:
            exported = temporary_path.read_bytes()
        if sha256(exported) != public_hash.hexdigest():
            raise RuntimeError("Public content hash mismatch")
        if any(secret.encode() in exported for secret in sanitizer.secrets):
            raise RuntimeError("Credential remained in sanitized public evidence")
        if any(path.encode() in exported for path in sanitizer.paths):
            raise RuntimeError("Local absolute path remained in public evidence")
        compressed_sha = sha256(temporary_path.read_bytes())
        size = temporary_path.stat().st_size
        temporary_path.replace(destination)
        return {
            "source": source.relative_to(root).as_posix(),
            "public": destination.relative_to(root).as_posix(),
            "source_sha256": original_hash.hexdigest(),
            "public_file_sha256": compressed_sha,
            "public_content_sha256": public_hash.hexdigest(),
            "records": rows, "source_bytes": before.st_size, "public_bytes": size,
            "source_stability": stability,
            "sanitization": dict(sanitizer.changes - changes_before),
        }
    finally:
        temporary_path.unlink(missing_ok=True)


def export_run(root: Path, run: str, *, completed: bool = False) -> dict:
    if run not in {"primary", "extension", "closure_diagnostic"}:
        raise ValueError("Only primary, extension and explicitly selected closure diagnostic may be exported")
    source_root = root / "results" / run
    if run != "primary" and not completed:
        raise ValueError("Extension/diagnostic export requires explicit --completed after the run stops")
    exploratory = run == "closure_diagnostic"
    completion_file = "summary.json" if exploratory else "run_summary.json"
    if not (source_root / completion_file).exists():
        raise ValueError("Run lacks its completion summary")
    sanitizer = Sanitizer(root, load_secrets(root))
    public_root = root / "results/public" / run
    files = []
    omitted_optional = []
    selected_files = (("decisions.jsonl", "provider/calls.jsonl", "manifest.json", "summary.json")
                      if exploratory else (*JSONL_FILES, *JSON_FILES))
    for relative in selected_files:
        source = source_root / relative
        if not source.exists():
            omitted_optional.append(relative)
            continue
        if source.is_symlink() or not source.resolve().is_relative_to(source_root.resolve()):
            raise ValueError("Public evidence must be a regular file inside its selected run")
        suffix = ".gz" if source.suffix == ".jsonl" else ""
        files.append(export_file(source, public_root / (relative + suffix), root, sanitizer))
    if not any(row["source"].endswith("provider/calls.jsonl") for row in files):
        raise ValueError("Public evidence requires the provider journal")
    manifest = {
        "schema_version": "lwim_public_export_v1", "run": run,
        "analysis_role": "exploratory_excluded_from_main" if exploratory else "main_experiment",
        "source_root": source_root.relative_to(root).as_posix(),
        "public_root": public_root.relative_to(root).as_posix(),
        "gzip": {"mtime": 0, "filename": "", "compresslevel": 9},
        "content_policy": "JSON values preserved except credential/header redaction and local-home path normalization; keys/order, observation IDs, scores and memory hashes preserved.",
        "excluded": ["credentials", "private_history_notes", "unselected_diagnostic_runs", "preflight_raw", "budget_sqlite"],
        "sanitization": dict(sanitizer.changes),
        "synthetic_email_domains": dict(sanitizer.email_domains),
        "missing_optional_files": omitted_optional,
        "total_jsonl_records": sum(row["records"] for row in files if row["source"].endswith(".jsonl")),
        "total_source_bytes": sum(row["source_bytes"] for row in files),
        "total_public_bytes": sum(row["public_bytes"] for row in files),
        "files": files,
    }
    public_root.mkdir(parents=True, exist_ok=True)
    (public_root / "export_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def export_accounting(root: Path, *, completed: bool = False) -> dict:
    """Publish only whitelisted accounting scalars, including diagnostic costs."""
    if not completed:
        raise ValueError("Accounting export requires confirmation that every paid run has stopped")
    database = root / "results/budget.sqlite"
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as db:
        attempts = db.execute("SELECT attempt_id,cache_key,created_at,status,reserved_usd,charged_usd,usage_json FROM attempts ORDER BY created_at,attempt_id").fetchall()
        cap = float(db.execute("SELECT value FROM settings WHERE key='cap_usd'").fetchone()[0])
    if any(row[3] == "reserved" for row in attempts):
        raise ValueError("Accounting snapshot still contains in-flight/orphan reservations; reconcile them first")
    provenance = {}
    for path in sorted((root / "results").rglob("calls.jsonl")):
        if "public" in path.relative_to(root / "results").parts:
            continue
        with path.open() as incoming:
            for line in incoming:
                if not line.strip():
                    continue
                row = json.loads(line)
                attempt_id = row.get("attempt_id")
                if not attempt_id:
                    continue
                item = provenance.setdefault(attempt_id, {})
                item["source_journal"] = path.relative_to(root).as_posix()
                if row.get("model_alias"):
                    item["model_alias"] = row["model_alias"]
                if row.get("request", {}).get("model"):
                    item["requested_model"] = row["request"]["model"]
                if row.get("response", {}).get("id"):
                    item["provider_request_id"] = row["response"]["id"]
    records = []
    for attempt_id, key, created, status, reserved, charged, raw_usage in attempts:
        usage = json.loads(raw_usage) if raw_usage else {}
        records.append({
            "attempt_id": attempt_id, "cache_key": key, "created_at": created,
            "status": status, "reserved_usd": reserved, "accounted_usd": charged,
            "usage_priced_usd": charged if status == "settled" else None,
            "uncertain_upper_bound_usd": charged if status != "settled" else 0.0,
            "input_tokens": usage.get("prompt_tokens", usage.get("input_tokens")),
            "output_tokens": usage.get("completion_tokens", usage.get("output_tokens")),
            "total_tokens": usage.get("total_tokens"),
            **provenance.get(attempt_id, {}),
        })
    sanitizer = Sanitizer(root, load_secrets(root))
    records = sanitizer.clean(records)
    summary = {
        "schema_version": "lwim_public_accounting_v1", "cap_usd": cap,
        "snapshot_at_utc": datetime.now(timezone.utc).isoformat(),
        "attempts": len(records), "statuses": dict(Counter(r["status"] for r in records)),
        "usage_priced_usd": sum(r["usage_priced_usd"] or 0 for r in records),
        "uncertain_upper_bound_usd": sum(r["uncertain_upper_bound_usd"] for r in records),
        "conservative_total_usd": sum(r["accounted_usd"] for r in records),
        "basis": "Completed usage times recorded token prices plus full reservations for unknown usage; includes diagnostic/development runs; not an invoice reconciliation.",
        "excluded_columns": ["raw_requests", "raw_responses", "credentials", "headers", "cached_response_database"],
    }
    summary["remaining_under_hard_cap_usd"] = cap - summary["conservative_total_usd"]
    summary["active_reservations"] = 0
    public = root / "results/public"
    public.mkdir(parents=True, exist_ok=True)
    json_path = public / "attempt_accounting.json"
    csv_path = public / "attempt_accounting.csv"
    json_path.write_bytes(encode({"summary": summary, "attempts": records}))
    columns = sorted({key for row in records for key in row})
    with csv_path.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        writer.writerows(records)
    summary["files"] = [{"path": p.relative_to(root).as_posix(), "sha256": sha256(p.read_bytes()), "bytes": p.stat().st_size} for p in (json_path, csv_path)]
    (public / "accounting_manifest.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=("primary", "extension", "closure_diagnostic"), default="primary")
    parser.add_argument("--completed", action="store_true", help="Confirm the extension writer has stopped")
    parser.add_argument("--accounting", action="store_true", help="Also export safe ledger fields after every paid run stops")
    args = parser.parse_args()
    manifest = export_run(ROOT, args.run, completed=args.completed)
    if args.accounting:
        export_accounting(ROOT, completed=args.completed)
    print(json.dumps({"run": args.run, "files": len(manifest["files"]),
                      "records": manifest["total_jsonl_records"],
                      "public_bytes": manifest["total_public_bytes"],
                      "sanitization": manifest["sanitization"],
                      "manifest": f"results/public/{args.run}/export_manifest.json"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
