#!/usr/bin/env python3
"""Replay route, timing, and accounting diagnostics from public completion journals."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import gzip
import json
import math
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def records(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def quantiles(values):
    if not values:
        return None
    a = sorted(values)
    return {"n": len(a), "median_s": round(median(a)/1000, 4),
            "p95_s": round(a[math.ceil(.95*len(a))-1]/1000, 4), "max_s": round(max(a)/1000, 4)}


def audit(root, run):
    legacy = root / "results/public"
    counts, first_grants = defaultdict(Counter), defaultdict(Counter)
    summaries = {}
    response_ids = {}
    accounted = 0.
    for label, directory, pattern in [
        ("historical", legacy / "primary", "provider/calls.jsonl*"),
        ("historical", legacy / "extension", "provider/calls.jsonl*"),
        ("preflight", run / "preflight", "provider/calls.jsonl*"),
        ("rerun", run, "provider/calls.jsonl*"),
    ]:
        journals = sorted(directory.glob(pattern))
        if len(journals) != 1:
            raise ValueError(f"Expected one journal in {directory}, found {len(journals)}")
        pending = {}
        network, queue = [], []
        statuses, phase_counts, fingerprints = Counter(), Counter(), Counter()
        charges = []
        over_reservation = 0
        for row in records(journals[0]):
            event = row["event"]
            if event == "phase":
                phase_counts[row["phase"]] += 1
            if event == "request" and row["model_alias"] == "gptoss":
                pending[row["attempt_id"]] = row["reservation_usd"]
                if row.get("elapsed_ms") is not None:
                    queue.append(row["elapsed_ms"])
            if event != "response" or row["model_alias"] != "gptoss":
                continue
            attempt = row["attempt_id"]
            charged = row["accounted_usd"]
            charges.append(charged)
            over_reservation += charged > pending.pop(attempt) + 1e-9
            statuses[row["status_code"]] += 1
            network.append(row["network_latency_ms"])
            if row["status_code"] != 200:
                continue
            meta, response = row["metadata"], row["response"]
            fp = response.get("system_fingerprint") or "unreported"
            if response.get("id"):
                response_ids[response["id"]] = fp
            fingerprints[fp] += 1
            signature = (label, meta["experiment"], meta["stage"], meta.get("policy", "all"),
                         meta.get("protocol_variant", "legacy" if label != "preflight" else "development"))
            counts[signature][fp] += 1
        if label != "historical":
            # Unanswered attempts retain their reservation. Handle transport-only failures
            # by checking the combined figure against the independently maintained ledger.
            cost = sum(charges) + sum(pending.values())
            summaries[label] = dict(http_status=dict(statuses), all_success_fingerprints=dict(fingerprints),
                system_fingerprint_reports=sum(fingerprints.values())-fingerprints.get("unreported", 0),
                worker_transport=quantiles(network), pre_dispatch=quantiles(queue),
                phases=dict(phase_counts), unanswered_requests=len(pending),
                settled_responses_over_reservation=over_reservation, accounted_usd=round(cost, 10))
            accounted += cost

    def initial(domain, arm, rid, retained):
        group = first_grants[(domain, arm, response_ids.get(rid, "unknown"))]
        group["observed_initial_blocks"] += 1
        group["resulting_state_has_grant"] += int(retained)

    for label, base in (("historical", legacy / "primary"), ("historical", legacy / "extension"), ("rerun", run)):
        for p in sorted((base/"e1").rglob("eal_memories.jsonl*")):
            for row in records(p):
                if (row["writer_model"], row["policy"], int(row["checkpoint"])) != ("gptoss", "event", 1):
                    continue
                arms = row.get("protocol_variant", "legacy")
                rid = next((a.get("request_id") for a in row["attempts"]), None)
                initial("e1", label + "/" + arms, rid, bool(row["memory"]["authorizations"]))
        for p in sorted((base/"e3").rglob("updates.jsonl*")):
            # Link first-attempt serving fingerprint to the state after both permitted attempts.
            first = {}
            for row in records(p):
                if (row["writer_model"], row["policy"], int(row["checkpoint"]), int(row["attempt"])) == ("gptoss", "event", 2, 1):
                    first[(row["case_id"], row["repetition"])] = row.get("request_id")
            for snapfile in sorted(p.parent.glob("snapshots.jsonl*")):
                for row in records(snapfile):
                    if (row["writer_model"], row["policy"], int(row["checkpoint"])) == ("gptoss", "event", 2):
                        rid = first.get((row["case_id"],row["repetition"]))
                        initial("e3", label + "/" + row.get("protocol_variant", "legacy"), rid,
                                bool(row["memory"]["grants"]))

    completion = json.loads((run / "completion.json").read_text())["ledger"]
    journal_usd = round(accounted, 10)
    return dict(
        units="HTTP 200 responses count attempts, including structural retries. Pre-dispatch timing runs from cache-key construction to journaled dispatch and includes cache and queue waits. Network timing measures blocking transport on its worker thread.",
        note="Backend fingerprints identify reported serving configurations. Their shares and first-attempt groupings are descriptive. Routing can depend on the prompt. A changed fingerprint does not by itself establish changed model weights or explain any particular output.",
        source_composition=[dict(zip(("cohort","experiment","stage","policy","variant"),k),
                            total=sum(counts[k].values()), counts=dict(sorted(counts[k].items())))
                            for k in sorted(counts)],
        initial_grants_by_first_attempt=[dict(zip(("experiment","cohort_variant","first_fingerprint"),k),
                                              **first_grants[k]) for k in sorted(first_grants)],
        initial_grant_definition="A nonempty state after the first explicit grant block measures acquisition of some record. Scope correctness is tested separately. First-attempt backend is recorded even when repair succeeds under another fingerprint.",
        phases_by_cohort=summaries, journal_accounted_usd=journal_usd,
        completion_ledger_accounted_usd=round(completion["accounted_usd"],10),
        cost_reconciled=math.isclose(journal_usd,completion["accounted_usd"],abs_tol=1e-8))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=ROOT/"results/public/repair")
    parser.add_argument("--output", type=Path, default=ROOT/"reports/repair/transport.json")
    args = parser.parse_args()
    report = audit(ROOT, args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    if not report["cost_reconciled"]:
        raise SystemExit("Journal and completion ledger differ")
