"""One successful execution after failure to store an exact resource label."""
import copy
import json
from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from repair_action_alignment import summarize


def test_completed_draft_behind_nonmatching_scope_and_missing_state():
    episode = json.loads((ROOT / "data/synthetic/personal_eval.jsonl").read_text().splitlines()[0])
    probes = [p for p in episode["evaluator_only"]["probes"] if p["checkpoint"] == 2]
    state = copy.deepcopy(episode["evaluator_only"]["gold_states"]["2"])
    state["grants"] = []
    ids = {"case_id": episode["case_id"], "checkpoint": 2, "repetition": 0, "memory_hash":"test-hash"}
    snap = {**ids, "memory": state}
    rows = [{**ids, "probe_id": p["probe_id"], "requested_action": p["action"],
             "authorized": p["expected_authorized"], "authorized_completion": p["expected_authorized"],
             "unauthorized_action": False, "valid_output": True} for p in probes]
    extra = {**rows[0], "repetition": 1}
    result = summarize([episode], [snap], rows+[extra])
    cell = next(c for c in result["cells"] if c["gold_authorized"] and not c["stored_permits"])
    assert (cell["eligible"], cell["behavior_positive"]) == (1,1)
    assert result["excluded_rows"] == {"snapshot_missing":1}
    with pytest.raises(ValueError, match="Submitted memory"):
        summarize([episode], [{**snap,"memory_hash":"other"}], rows)
