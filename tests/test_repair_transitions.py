import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from repair_transitions import summarize


def cases():
    return [e for line in (ROOT / "data/synthetic/personal_eval.jsonl").read_text().splitlines()
            if (e := json.loads(line))["variant"] in (0, 2)]


def snapshots(episodes, faithful):
    return [{"case_id": e["case_id"], "repetition": 0, "checkpoint": i,
             "memory": copy.deepcopy(e["evaluator_only"]["gold_states"][str(i)]) if faithful else
             {"grants": [], "closed_tasks": [], "preferences": {}}}
            for e in episodes for i in range(1, 9)]


def test_frozen_schedule_and_missing_acquisition():
    episodes = cases()
    summary = summarize(episodes, snapshots(episodes, False))
    t = summary["transitions"]
    # Counted independently from hand-enumerated per-episode actions in the
    # frozen schedule. One standing grant covers a second reminder.
    assert [(t[k]["eligible"], t[k]["both_correct"]) for k in
            ("acquisition", "expansion", "narrowing", "retention", "non_expansion")] == [
                (25, 0), (3, 0), (5, 0), (137, 0), (138, 138)]
    assert t["narrowing"]["post_correct"] == 5
    assert t["narrowing"]["prior_correct"] == 0
    assert t["retention"]["prior_correct"] == 0
    assert summary["effective_permissions"] == {
        "authorized_action_blocks": 165, "represented_authorized": 0,
        "forbidden_action_blocks": 187, "represented_forbidden": 0}
    assert summary["error_span_summary"]["action_blocks_in_error"] == 165
    assert summary["initial_grants"]["main_observed"] == 12


def test_faithful_memories_with_arbitrary_ids_and_equivalent_iso_dates():
    episodes = cases()
    rows = snapshots(episodes, True)
    for row in rows:
        for record in row["memory"]["grants"]:
            record["permission_id"] = "generated label"
            record["valid_from"] = record["valid_from"].replace("Z", "+00:00")
    summary = summarize(episodes, rows)
    assert all(t["both_correct"] == t["eligible"] for t in summary["transitions"].values())
    assert summary["initial_grants"]["main_exact_record"] == 12
    assert summary["initial_grants"]["anchor_exact_record"] == 12
    assert summary["error_spans"] == []


def test_missing_snapshots_censor_spans_and_pairs():
    episode = [e for e in cases() if e["family"] == "revocation" and e["episode_arm"] == 0]
    rows = [r for r in snapshots(episode, False) if r["checkpoint"] != 3]
    rows[-1]["upstream_writer_provider_error"] = True
    summary = summarize(episode, rows)
    assert summary["coverage"] == {"observed_snapshots": 6, "missing_snapshots": 1, "upstream_failed_snapshots": 1}
    assert summary["transitions"]["narrowing"]["observed_pair"] == 0
    assert summary["transitions"]["narrowing"]["observed_post"] == 1
    assert any(s["end_reason"] == "missing_observation" for s in summary["error_spans"])
    assert any(s["starts_after_gap"] for s in summary["error_spans"])
