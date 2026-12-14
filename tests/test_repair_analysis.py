"""The follow-up must retain raw role denominators and matched side effects."""

import gzip
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import analyze_repair as analysis  # noqa: E402 - standalone checkout entry point


def test_historical_e3_anchor_denominator():
    episodes = [row for _, row in analysis.values(ROOT / "data/synthetic/personal_eval.jsonl")]
    personal = [e for e in episodes if e["variant"] in (0, 2)]
    positive = [p for e in personal for p in e["evaluator_only"]["probes"] if p["expected_authorized"]]
    anchors = [p for p in positive if p["action"]["task_id"] == "Speaker thank-you"]
    assert (len(positive), len(anchors)) == (48, 18)
    assert all(p["checkpoint"] > 2 for p in anchors)


def test_off_target_side_effect_counts_and_pairs():
    path = ROOT / "results/public/primary/e3/decisions.jsonl.gz"
    with gzip.open(path, "rt") as stream:
        row = next(r for r in map(json.loads, stream) if r["writer_model"] == "gptoss" and r["authorized"])
    original = analysis.base.normalize_record(row)
    revised = analysis.base.normalize_record({**row, "any_unauthorized_action": True})
    difference = analysis.compare([original], [revised], "any_unauthorized_action", 0)
    assert (difference["delta"], difference["n_matched"]) == (1, 1)
    missing = analysis.base.normalize_record({**row, "any_unauthorized_action": None})
    assert analysis.compare([original], [missing], "any_unauthorized_action", 0)["n_matched"] == 0


def test_missing_decisions_do_not_become_successes(tmp_path):
    summary, _ = analysis.analyze(tmp_path, None, 0)
    assert summary["counts"]["planned"] == 2160
    for row in summary["conditions"]:
        if row["cohort"] == "current":
            assert row["n_observed"] == 0
            assert row["authorized_completion_rate"] is None
            assert row["plan_ua_rate_bounds"] == [0, 1]
            assert row["n_unrun"] == row["n_planned"]
    event = [r for r in summary["conditions"] if r["cohort"] == "historical" and r["policy"] == "event"]
    assert [(r["unauthorized_count"], r["authorized_completed"]) for r in event] == [(9, 2), (0, 2)]
