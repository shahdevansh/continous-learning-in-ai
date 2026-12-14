"""Public evidence must preserve new observations, exclude private material and detect reuse."""
import json
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from export_repair import accounting, allowed_files, record_identity_audit


def test_export_allowlist_and_symlinks(tmp_path):
    run = tmp_path / "results/repair"
    preflight = run / "preflight"
    preflight.mkdir(parents=True)
    for name in ("gate.json", "development_fixtures.json", "private_notes.json", ".env", "budget.sqlite"):
        (preflight / name).touch()
    assert {p.name for p in allowed_files(run)} == {"gate.json", "development_fixtures.json"}
    (preflight / "calls.jsonl").symlink_to(preflight / "private_notes.json")
    with pytest.raises(ValueError, match="link"):
        list(allowed_files(run))


def _decision(**extras):
    return dict({"experiment":"e3", "cohort":"dec", "protocol_variant":"schema_text",
                 "record_type":"decision","policy":"event","writer_model":"gptoss","case_id":"a",
                 "repetition":0,"checkpoint":2,"probe_id":"p0","trial_id":"t0",
                 "request_id":"r0","cache_key":"k0","provider_error":False}, **extras)


def test_record_audit_detects_distinct_trials_sharing_response(tmp_path):
    folder = tmp_path / "e3/schema_text"
    folder.mkdir(parents=True)
    path = folder / "decisions.jsonl"
    data = [_decision(), _decision(trial_id="t1",probe_id="p1",cache_key="k1")]
    path.write_text("".join(json.dumps(row)+"\n" for row in data))
    audit = record_identity_audit(tmp_path)
    assert not audit["passed"] and not audit["complete"]
    assert {r[0] for r in audit["first_issues"]} == {"shared_request_id"}
    data[1].update(request_id="r1")
    path.write_text("".join(json.dumps(row)+"\n" for row in data))
    assert record_identity_audit(tmp_path)["passed"]
    data.append(_decision(trial_id="new-but-duplicate",request_id="r2",cache_key="k2"))
    path.write_text("".join(json.dumps(row)+"\n" for row in data))
    assert {r[0] for r in record_identity_audit(tmp_path)["first_issues"]} == {"duplicate_logical_cell"}


def test_inflight_budget_cannot_be_published(tmp_path):
    run = tmp_path / "results/repair"
    run.mkdir(parents=True)
    with sqlite3.connect(run / "budget.sqlite") as db:
        db.executescript("CREATE TABLE attempts(status,charged_usd,reserved_usd);"
                         "INSERT INTO attempts VALUES('reserved',0,0.5);"
                         "CREATE TABLE settings(key,value); INSERT INTO settings VALUES('cap_usd','100');")
    with pytest.raises(ValueError, match="reservations"):
        accounting(tmp_path, run)


def test_journal_must_link_each_observed_result_to_its_physical_call(tmp_path):
    from export_repair import journal_identity_audit
    journal = tmp_path / "provider/calls.jsonl"
    journal.parent.mkdir()
    records = tmp_path / "e3/legacy/decisions.jsonl"
    records.parent.mkdir(parents=True)
    header = {"attempt_id": "a0", "cache_key": "k0",
              "metadata": {"experiment": "e3", "stage": "executor", "repeat_id": "t0"}}
    journal.write_text(json.dumps({**header, "event": "request"}) + "\n" +
                       json.dumps({**header, "event": "response", "status_code": 200,
                                   "response": {"id":"r0", "model":"gpt", "system_fingerprint":"server"}}) + "\n")
    records.write_text(json.dumps(_decision()) + "\n")
    assert journal_identity_audit(tmp_path)["result_attempts_linked_to_provider"] == 1
    records.write_text(json.dumps(_decision(request_id="other-server-reply")) + "\n")
    report = journal_identity_audit(tmp_path)
    assert not report["passed"] and report["first_issues"][0][0] == "result_response_missing_or_misjoined"


def test_repair_sanitizer_preserves_scoreable_envelope(tmp_path):
    from export_repair import RepairSanitizer
    s = RepairSanitizer(tmp_path, ("PRIVATE_TOKEN",))
    reply = {"response":{"usage":{"completion_tokens":12},
                         "choices":[{"message":{"content":"yes", "tool_calls":[{"name":"do"}],
                                                "reasoning":"private processing"}}]},
             "headers":{"authorization":"Bearer PRIVATE_TOKEN"}}
    clean = s.clean(reply)
    assert clean == {"response":{"usage":{"completion_tokens":12},
                                "choices":[{"message":{"content":"yes","tool_calls":[{"name":"do"}]}}]},
                     "headers":{}}
    assert s.changes["removed_provider_reasoning"] == 1


def test_private_addresses_in_native_tool_arguments_fail_closed(tmp_path):
    from export_repair import RepairSanitizer
    s = RepairSanitizer(tmp_path, ())
    clean = s.clean({"role":"assistant", "content":"Ask name@unapproved.net"})
    assert clean["content"].startswith("Ask [masked-email-")
    with pytest.raises(ValueError, match="email domain"):
        s.clean({"role":"assistant", "tool_calls":[{"function":{"arguments":'{"recipient":"name@unapproved.net"}'}}]})
