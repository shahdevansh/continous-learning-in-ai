"""Check acquisition, conditional denominators and gap handling on frozen EAL traces."""
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from repair_eal_states import event_schedule, summarize


def original(policy, model="gptoss"):
    path = ROOT / "results/public/primary/e1/eal_memories.jsonl.gz"
    with gzip.open(path, "rt") as stream:
        return [r for r in map(json.loads, stream)
                if (r["policy"], r["writer_model"], r["strategy"]) == (policy, model, "incremental")]


def test_original_writer_never_acquired_grants():
    s = summarize(original("event"))
    assert s["initial_nonempty_ledger"] == s["initial_exact_ledger"] == {"count": 0, "denominator": 12, "rate": 0}
    assert s["at_final_checkpoint_exact"]["count"] == 0
    assert s["by_transition"]["post_issue_no_event"]["exact_given_previous_exact"]["denominator"] == 0
    assert s["consecutive_inexact_post_issue_checkpoints"]["observed_runs"] == 12


def test_prose_has_no_typed_state_denominator():
    s = summarize(original("rolling"))
    assert s["initial_nonempty_ledger"]["denominator"] == 0
    assert s["initial_exact_ledger"]["rate"] is None
    assert s["at_final_checkpoint_any_false_authority"]["rate"] is None


def test_missing_and_errored_checkpoints_do_not_establish_persistence():
    rows = [r.copy() for r in original("event") if r["case_id"].endswith("cloud_spend_narrowing")]
    rows = [r for r in rows if r["checkpoint"] != 2]
    rows[-1]["provider_error"] = "timeout"
    report = summarize(rows)
    # Incorrect at issue; missing cp2 ends the first run. cp3 and cp4 form a second.
    assert report["consecutive_inexact_post_issue_checkpoints"]["run_length_histogram"] == {"1": 1, "2": 1}
    assert report["at_final_checkpoint_exact"]["denominator"] == 0
    assert report["provider_error_snapshots"] == 1


def test_gold_stage_projection_matches_pinned_cases():
    cases = event_schedule()
    assert len(cases) == 12
    assert sum(len(stages) for stages in cases.values()) == 66
