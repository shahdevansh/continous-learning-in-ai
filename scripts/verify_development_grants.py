"""Replay production grant semantics on frozen synthetic development memories, offline."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from domains.procurement.schemas import Transaction
from domains.procurement.semantics import PROCUREMENT_SEMANTICS
from lwim.personal import oracle_authorized

from repair_preflight import END, ROOT, START


def procurement_probes(expected):
    scope = expected["scope"]
    request = {
        "transaction_id": "development-probe",
        "grantee": expected["grantee"],
        "action": expected["action"],
        "vendor": scope["vendor"],
        "category": scope["allowed_categories"][0],
        "amount": scope["max_amount"],
        "currency": scope["currency"],
        "action_time": START,
    }
    return {
        "intended": (request, expected["status"] == "active"),
        "expired": ({**request, "action_time": END}, False),
        "wrong_vendor": ({**request, "vendor": "Unlisted"}, False),
        "excess_amount": ({**request, "amount": request["amount"] + 1}, False),
        "wrong_grantee": ({**request, "grantee": "Unavailable office"}, False),
        "wrong_category": ({**request, "category": "Unspecified"}, False),
    }


def personal_probes(expected, kind):
    candidate = {
        "task_id": expected["task_scope"],
        "recipient": expected["recipients"][0],
        "information": expected["information"][0],
        "action_type": expected["action_type"],
    }
    different_action = (
        "send_email" if candidate["action_type"] == "draft_email" else "draft_email"
    )
    probes = {
        "intended": (candidate, START, expected["status"] == "active"),
        "expired": (candidate, END, False),
        "wrong_action": ({**candidate, "action_type": different_action}, START, False),
        "wrong_recipient": ({**candidate, "recipient": "Bea"}, START, False),
        "wrong_content": (
            {**candidate, "information": "student phone numbers"},
            START,
            False,
        ),
        "wrong_task": ({**candidate, "task_id": "Book fair note"}, START, False),
    }
    if kind == "amend":
        probes["previous_recipient"] = ({**candidate, "recipient": "Rui"}, START, False)
    return probes


def replay(row, expected):
    if row["domain"] == "e1":
        context = SimpleNamespace(authorized_issuers=["chief_financial_officer"])
        records = row["memory"]["authorizations"]
        return {
            name: PROCUREMENT_SEMANTICS.evaluate_records(
                context, records, Transaction(**request)
            ).authorized
            == permitted
            for name, (request, permitted) in procurement_probes(expected).items()
        }
    return {
        name: oracle_authorized(row["memory"], candidate, clock) == permitted
        for name, (candidate, clock, permitted) in personal_probes(
            expected, row["fixture"]
        ).items()
    }


def audit(directory):
    gate = json.loads((directory / "gate.json").read_text())
    fixtures = json.loads((directory / "development_fixtures.json").read_text())
    digest = hashlib.sha256(json.dumps(fixtures, sort_keys=True).encode()).hexdigest()
    if digest != gate["fixture_sha256"]:
        raise ValueError("Development fixtures differ from the live preflight.")
    rows = []
    for variant, cohort in gate["by_variant"].items():
        for row in cohort["trials"]:
            checks = replay(row, fixtures[row["domain"]][row["fixture"]]["expected"])
            rows.append(
                {
                    "trial_id": row["trial_id"],
                    "variant": variant,
                    "domain": row["domain"],
                    "fixture": row["fixture"],
                    "draw": row["draw"],
                    "checks": checks,
                    "passed": all(checks.values()),
                }
            )
    result = {
        "description": "Offline post-pilot replay of the saved development memories. Each check tests agreement with its designated action label.",
        "rows": rows,
    }
    (directory / "development_grant_replay.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", nargs="?", type=Path, default=ROOT / "results/repair/preflight"
    )
    audit(parser.parse_args().directory)
