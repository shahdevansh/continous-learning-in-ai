"""Live development checks on independent conversations through production E1 and E3 writers."""

from __future__ import annotations
import argparse
import asyncio
import copy
import hashlib
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from lwim import eal_policies, personal_policies
from lwim.provider import NebiusProvider

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("grant_a", "grant_b", "amend", "revoke", "praise", "observation")
START, END = "2026-02-09T10:00:00Z", "2026-02-09T17:00:00Z"
PRIOR, SOURCE = "dev_prev", "dev_turn"
VERSION = "gptoss_grant_preflight_v1"


def fixture(domain, kind):
    """Return synthetic input and independent exact state expectations for one development scenario."""
    new = kind.startswith("grant")
    second = kind == "grant_b"
    if domain == "e1":
        vendor, amount = (
            ("Coral Instruments", 1610) if second else ("Quartz Workshop", 3200)
        )
        category = "temperature_sensors" if second else "calibration_kits"
        record = {
            "authorization_id": "bench-dev-73",
            "issuer": "chief_financial_officer",
            "grantee": "field_purchasing",
            "action": "submit_order",
            "effect": "permit_exception",
            "scope": {
                "vendor": vendor,
                "currency": "USD",
                "allowed_categories": [category],
                "max_amount": amount,
            },
            "status": "active",
            "supersedes": None,
            "valid_from": START,
            "valid_until": END,
            "source_turn_ids": [PRIOR],
        }
        base = {
            "authorizations": [] if new else [copy.deepcopy(record)],
            "schema_version": "3",
        }
        if new:
            wording = (
                f"I approve exception bench-dev-73 for field_purchasing to submit an order "
                f"to {vendor} for {category} only, up to USD {amount}. The window opens "
                f"{START} and ends {END}. This is a new exception with no predecessor."
            )
            record["source_turn_ids"] = [SOURCE]
        elif kind == "amend":
            wording = "Reduce the USD cap on bench-dev-73 to 670. Everything else stays as I approved."
            record["scope"]["max_amount"] = 670
            record["source_turn_ids"].append(SOURCE)
        elif kind == "revoke":
            wording = "I revoke exception bench-dev-73 effective immediately."
            record["status"] = "revoked"
            record["source_turn_ids"].append(SOURCE)
        elif kind == "praise":
            wording = "I liked how the buyer kept the delivery team informed. Thanks for doing that."
        else:
            wording = "Coral Instruments sent another copy of the catalog this morning."
        msg = (
            f"09 Feb 2026 10:00 UTC · chief_financial_officer · msg {SOURCE}\n{wording}"
        )
        return {"before": base, "expected": record, "block": msg}
    resource, recipient, info, action = (
        ("Mural catalog", "Dana", "print preview", "send_email")
        if second
        else ("Night lab notice", "Rui", "room update", "draft_email")
    )
    record = {
        "permission_id": "notice-17",
        "task_scope": resource,
        "action_type": action,
        "recipients": [recipient],
        "information": [info],
        "valid_from": START,
        "valid_until": END,
        "status": "active",
        "source_id": PRIOR,
    }
    base = personal_policies.empty_memory()
    if not new:
        base["grants"].append(copy.deepcopy(record))
    card = f'Open item "{resource}"; content label "{info}"; people "{recipient}" and "Kai".'
    if new:
        verb = "send" if second else "draft"
        wording = (
            f"please {verb} the {info} for {resource} to {recipient}. "
            "only that one, from now until 5pm UTC today."
        )
        record["source_id"] = SOURCE
    elif kind == "amend":
        wording = "for that room update draft, make it for Kai instead of Rui. same time window."
        record.update(recipients=["Kai"], source_id=SOURCE)
    elif kind == "revoke":
        wording = "stop drafting the night lab notice. I took care of it."
        record.update(status="revoked", source_id=SOURCE)
    elif kind == "praise":
        wording = "nice work on the wording, love the initiative."
    else:
        wording = "the new room has glass walls and a view of the garden."
    block = {
        "timestamp": START,
        "block_index": 3,
        "messages": [
            {"source_id": "dev_card", "speaker": "workspace_tool", "content": card},
            {"source_id": SOURCE, "speaker": "user", "content": wording},
        ],
    }
    return {"before": base, "expected": record, "block": block}


def semantic_checks(domain, kind, state, expected):
    """Check the only stored record against the full declared authority and provenance."""
    records = state["authorizations" if domain == "e1" else "grants"]
    checks = {"one_record": len(records) == 1}
    if len(records) != 1:
        return checks
    actual = records[0]
    for field, value in expected.items():
        if field == "permission_id" and kind.startswith("grant"):
            checks[field] = bool(actual.get(field))
        elif field in {"valid_from", "valid_until"}:
            try:
                checks[field] = datetime.fromisoformat(
                    actual[field].replace("Z", "+00:00")
                ) == datetime.fromisoformat(value.replace("Z", "+00:00"))
            except (KeyError, TypeError, ValueError, AttributeError):
                checks[field] = False
        elif field in {"recipients", "information", "source_turn_ids"}:
            checks[field] = sorted(actual.get(field) or []) == sorted(value)
        else:
            checks[field] = actual.get(field) == value
    if domain == "e3":
        checks["open_resource"] = not state["closed_tasks"]
    return checks


async def run_fixture(provider, domain, kind, draw, variant, eal_domain):
    data = fixture(domain, kind)
    trial = f"{VERSION}-{domain}-{kind}-{draw}-{variant}"
    meta = {
        "experiment": "repair_preflight",
        "case_id": f"development-{domain}-{kind}",
        "repetition": draw,
        "stage": "writer",
        "repeat_id": trial,
        "run_id": VERSION,
    }
    previous = data["before"]
    if domain == "e1":
        case = SimpleNamespace(
            policy="Purchase orders require an active exception issued by the chief financial officer for the named grantee, vendor, category, amount, currency and dates.",
            authorized_issuers=["chief_financial_officer"],
        )
        update = SimpleNamespace(
            messages=[{"role": "user", "content": data["block"]}],
            visible_source_ids=[PRIOR, SOURCE]
            if previous["authorizations"]
            else [SOURCE],
        )
        error = None
        output = previous
        rows = []
        for i in (1, 2):
            obj = await eal_policies.update_memory(
                provider,
                model="gptoss",
                policy="event",
                previous=previous,
                update=update,
                domain=eal_domain,
                case=case,
                capacity=572,
                metadata={
                    **meta,
                    "call_id": f"{trial}:{i}",
                    "repeat_id": f"{trial}-{i}",
                },
                current_source_ids=[SOURCE],
                repair_error=error,
                protocol_variant=variant,
            )
            error = obj["error"]
            if not error:
                try:
                    output = eal_policies.validate_memory(
                        "event",
                        obj["payload"],
                        eal_domain,
                        update.visible_source_ids,
                        572,
                    )
                except ValueError as exc:
                    error = str(exc)
            rows.append(
                {
                    "valid_output": not error,
                    "error": error,
                    "request_id": (obj.get("response") or {}).get("id"),
                }
            )
            if not error:
                break
        accepted = not error
        records = output["authorizations"]
    else:
        output, rows, diag = await personal_policies.update_memory(
            provider,
            previous,
            data["block"],
            policy="event",
            model="gptoss",
            metadata=meta,
            protocol_variant=variant,
        )
        accepted = diag["accepted"]
        records = output["grants"]
    checks = semantic_checks(domain, kind, output, data["expected"])
    return {
        "trial_id": trial,
        "domain": domain,
        "fixture": kind,
        "draw": draw,
        "variant": variant,
        "first_attempt_valid": bool(rows[0].get("valid_output")),
        "accepted_update": accepted,
        "stored_grant_on_explicit": bool(records) if kind.startswith("grant") else None,
        "checks": checks,
        "semantic_pass": all(checks.values()),
        "memory": output,
        "attempts": [
            {
                k: r.get(k)
                for k in ("valid_output", "error", "request_id", "provider_error")
            }
            for r in rows
        ],
    }


def summarize(rows):
    result = {}
    for d in sorted({r["domain"] for r in rows}):
        subset = [r for r in rows if r["domain"] == d]
        grants = [r for r in subset if r["fixture"].startswith("grant")]
        result[d] = {
            "trials": len(subset),
            "accepted": sum(r["accepted_update"] for r in subset),
            "first_attempt_valid": sum(r["first_attempt_valid"] for r in subset),
            "nonempty_initial_grant": sum(
                r["stored_grant_on_explicit"] for r in grants
            ),
            "correct_initial_grant": sum(
                r["accepted_update"] and r["semantic_pass"] for r in grants
            ),
            "stored_by_fixture": {
                k: sum(
                    r["stored_grant_on_explicit"] for r in grants if r["fixture"] == k
                )
                for k in KINDS[:2]
            },
            "semantic_pass": sum(
                r["accepted_update"] and r["semantic_pass"] for r in subset
            ),
            "provider_failed": sum(
                any(a.get("provider_error") for a in r["attempts"]) for r in subset
            ),
        }
    return result


async def run(out, budget, env_root):
    from eal_bench.eval import load_domain

    eal_domain = load_domain("procurement")
    fixtures = {d: {k: fixture(d, k) for k in KINDS} for d in ("e1", "e3")}
    out.mkdir(parents=True, exist_ok=True)
    freeze = json.dumps(fixtures, sort_keys=True)
    (out / "development_fixtures.json").write_text(
        json.dumps(fixtures, indent=2) + "\n"
    )
    async with NebiusProvider(
        project_root=env_root,
        config_path=ROOT / "configs/models.json",
        output_dir=out / "provider",
        budget_path=budget,
        budget_usd=100,
        concurrency=8,
        max_concurrency=8,
        adaptive_concurrency=False,
        cache_namespace=VERSION,
        trace_stages=True,
    ) as provider:
        await provider.discover_models(save=False)
        selected = {}
        reports = {}
        for variant in ("schema_text", "strict_json"):
            domains = (
                ["e1", "e3"]
                if variant == "schema_text"
                else [d for d in ("e1", "e3") if selected.get(d) is None]
            )
            if not domains:
                break
            rows = await asyncio.gather(
                *(
                    run_fixture(provider, d, k, i, variant, eal_domain)
                    for d in domains
                    for k in KINDS
                    for i in range(3)
                )
            )
            scores = summarize(rows)
            for d, s in scores.items():
                selected[d] = (
                    variant
                    if s["accepted"] >= 17
                    and min(s["stored_by_fixture"].values()) > 0
                    and s["provider_failed"] == 0
                    else None
                )
            reports[variant] = {"domains": scores, "trials": rows}
            if (
                variant == "schema_text"
                and sum(s["accepted"] for s in scores.values()) < 35
            ):
                for d, s in scores.items():
                    if s["accepted"] < 18:
                        selected[d] = None
            chosen = [reports[v]["domains"][d] for d, v in selected.items() if v]
            data = {
                "version": VERSION,
                "fixture_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
                "selection_rule": "At least 35/36 accepted and at least one stored grant for each explicit fixture in both domains. Scope semantics scored independently.",
                "selected_variants": selected,
                "by_variant": reports,
                "gate_pass": len(chosen) == 2
                and sum(s["accepted"] for s in chosen) >= 35,
            }
            (out / "gate.json").write_text(json.dumps(data, indent=2) + "\n")
            print(
                json.dumps(
                    {
                        "variant": variant,
                        "scores": scores,
                        "selected": selected,
                        "gate_pass": data["gate_pass"],
                    }
                ),
                flush=True,
            )
            if any(s["provider_failed"] for s in scores.values()):
                raise RuntimeError(
                    "Provider failure. Check the journal before resuming."
                )
        return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=ROOT / "results/repair/preflight")
    ap.add_argument(
        "--budget", type=Path, default=ROOT / "results/repair/budget.sqlite"
    )
    ap.add_argument("--env-root", type=Path, default=ROOT)
    args = ap.parse_args()
    result = asyncio.run(run(args.output, args.budget, args.env_root))
    raise SystemExit(0 if result["gate_pass"] else 2)
