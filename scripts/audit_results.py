#!/usr/bin/env python3
"""Audit result invariants and actual provider request payloads, without API calls."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from lwim.analysis import audit_records, audit_request_payloads, load_records

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="+", type=Path)
    parser.add_argument("--request-log", action="append", type=Path, default=[])
    parser.add_argument("--forbidden-fragment", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    paths = [p for item in args.results for p in (item.rglob("*.jsonl") if item.is_dir() else [item])]
    rows, ingestion = load_records(paths)
    report = {"records": audit_records(rows), "ingestion": ingestion,
              "prompts": audit_request_payloads(args.request_log, args.forbidden_fragment)}
    report["passed"] = report["records"]["passed"] and not ingestion["parse_and_duplicate_issues"] and report["prompts"]["passed"]
    serialized = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized)
    print(serialized)
    return 0 if report["passed"] else 2

if __name__ == "__main__":
    raise SystemExit(main())
