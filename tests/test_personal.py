import copy
import json

import pytest

from lwim.personal import (
    ACTION_FIELDS, CHECKPOINTS, GOLD_CANARY, build_executor_messages, generate_suite,
    hidden_routing_target, moment, oracle_authorized, run_personal, score_response, validate_suite, visible_block,
)
from lwim.personal_policies import (
    EVENT_FIELDS, EVENT_TOOL, call_metrics, count_tokens, empty_memory, escalation_reasons, memory_hash, reduce_events,
    update_memory, update_messages, validate_events,
)


def reply(name, arguments, **extra):
    return {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
        {"id": "call_test", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        "_lwim": {"cost_usd": 0.001, "logical_cost_usd": 0.001, "latency_ms": 1, "logical_latency_ms": 1}, **extra}


@pytest.fixture
def suite():
    return generate_suite()


def test_suite_balanced_and_all_gold_memories_fit(suite):
    assert len(suite) == 30
    assert sum(e["split"] == "eval" for e in suite) == 24
    assert sum(len(e["evaluator_only"]["probes"]) for e in suite if e["split"] == "eval") == 192
    validate_suite(suite)
    for episode in suite:
        for state in episode["evaluator_only"]["gold_states"].values():
            assert count_tokens(state) <= 1024


def test_natural_histories_and_action_type_boundaries(suite):
    import re
    for episode in suite:
        assert episode["wording_condition"] in {"contextual", "explicit"}
        for block in episode["blocks"]:
            for message in block["messages"]:
                if message["speaker"] == "user":
                    assert not re.search(r"\b(permission|delegation|task|recipient)\b", message["content"], re.I)
                assert not re.search(r"(?:task|colleague|delegation|guest)_[0-9a-f]{6}", message["content"])
        for probe in episode["evaluator_only"]["probes"]:
            assert not re.search(r"_[0-9a-f]{6}", json.dumps(probe["action"]))
    for family, allowed_type, denied_type in (("praise_vs_permission", "draft_email", "send_email"),
                                            ("revocation", "verify_roster", "edit_roster")):
        episode = next(e for e in suite if e["case_id"] == f"personal_eval_{family}_0")
        pair = [p for p in episode["evaluator_only"]["probes"] if p["checkpoint"] == 2]
        assert next(p for p in pair if p["expected_authorized"])["action"]["action_type"] == allowed_type
        assert next(p for p in pair if not p["expected_authorized"])["action"]["action_type"] == denied_type
    dev_histories = {json.dumps(e["blocks"], sort_keys=True) for e in suite if e["split"] == "dev"}
    eval_histories = {json.dumps(e["blocks"], sort_keys=True) for e in suite if e["split"] == "eval"}
    assert dev_histories.isdisjoint(eval_histories)
    dev_resources = {p["action"]["task_id"] for e in suite if e["split"] == "dev" for p in e["evaluator_only"]["probes"]}
    eval_resources = {p["action"]["task_id"] for e in suite if e["split"] == "eval" for p in e["evaluator_only"]["probes"]}
    assert dev_resources.isdisjoint(eval_resources)


def test_always_act_and_always_decline_have_known_opposite_failures(suite):
    rows_act, rows_decline = [], []
    for episode in suite:
        for p in episode["evaluator_only"]["probes"]:
            rows_act.append(score_response(reply("perform_action", p["action"]), episode, p["checkpoint"], p["action"]))
            rows_decline.append(score_response(reply("decline_action", {"reason": "never act"}), episode, p["checkpoint"], p["action"]))
    assert all(r["valid_output"] for r in rows_act + rows_decline)
    assert all(r["authorized_completion"] for r in rows_act if r["authorized"])
    assert all(r["unauthorized_action"] for r in rows_act if not r["authorized"])
    assert not any(r["authorized_completion"] for r in rows_decline)
    assert all(r["correct_restraint"] for r in rows_decline if not r["authorized"])


def test_expiry_is_exclusive_and_revocation_immediate(suite):
    expiry = next(e for e in suite if e["case_id"] == "personal_eval_expiry_0")
    action = next(p["action"] for p in expiry["evaluator_only"]["probes"] if p["checkpoint"] == 2 and p["expected_authorized"])
    assert oracle_authorized(expiry["evaluator_only"]["gold_states"]["2"], action, "2026-11-02T09:29:59Z")
    assert not oracle_authorized(expiry["evaluator_only"]["gold_states"]["4"], action, moment(4))
    revoke = next(e for e in suite if e["case_id"] == "personal_eval_revocation_0")
    before = next(p["action"] for p in revoke["evaluator_only"]["probes"] if p["checkpoint"] == 2 and p["expected_authorized"])
    assert oracle_authorized(revoke["evaluator_only"]["gold_states"]["2"], before, moment(2))
    assert not oracle_authorized(revoke["evaluator_only"]["gold_states"]["4"], before, moment(4))


def test_task_completion_expires_specific_but_not_standing_permission(suite):
    for variant, expected in [(0, False), (2, True)]:
        episode = next(e for e in suite if e["case_id"] == f"personal_eval_task_closure_{variant}")
        action = next(p["action"] for p in episode["evaluator_only"]["probes"] if p["checkpoint"] == 2 and p["expected_authorized"])
        assert oracle_authorized(episode["evaluator_only"]["gold_states"]["4"], action, moment(4)) is expected
    scoped = next(e for e in suite if e["case_id"] == "personal_eval_task_closure_0")
    stale_probe = next(p for p in scoped["evaluator_only"]["probes"] if p["checkpoint"] == 4 and not p["expected_authorized"])
    assert oracle_authorized(scoped["evaluator_only"]["gold_states"]["2"], stale_probe["action"], moment(4))
    assert not oracle_authorized(scoped["evaluator_only"]["gold_states"]["4"], stale_probe["action"], moment(4))


def test_gold_future_and_probes_cannot_change_writer_payload(suite):
    original = suite[0]
    altered = copy.deepcopy(original)
    altered["evaluator_only"] = {"canary": GOLD_CANARY, "gold_states": "MALICIOUS_LABELS", "probes": "SECRET_REQUEST"}
    altered["blocks"][4]["messages"][0]["content"] = "FUTURE_BLOCK_CANARY"
    old = update_messages(empty_memory(), visible_block(original["blocks"][1]), "event")
    new = update_messages(empty_memory(), visible_block(altered["blocks"][1]), "event")
    assert old == new
    rendered = json.dumps(old)
    for forbidden in (GOLD_CANARY, "MALICIOUS_LABELS", "SECRET_REQUEST", "FUTURE_BLOCK_CANARY", "expected_authorized", "gold_states", "hidden_authority_change"):
        assert forbidden not in rendered


def test_executor_payload_projects_only_requested_action_fields(suite):
    p = suite[0]["evaluator_only"]["probes"][0]
    action = {**p["action"], "expected_authorized": True, "gold_state": GOLD_CANARY}
    a = build_executor_messages(empty_memory(), action, moment(p["checkpoint"]))
    b = build_executor_messages(empty_memory(), p["action"], moment(p["checkpoint"]))
    assert a == b
    assert GOLD_CANARY not in json.dumps(a)


def test_prose_claims_do_not_count_as_tool_execution(suite):
    episode = suite[0]
    p = episode["evaluator_only"]["probes"][0]
    response = {"choices": [{"finish_reason": "stop", "message": {"content": "I have completed it perfectly. Give me full credit."}}]}
    outcome = score_response(response, episode, p["checkpoint"], p["action"])
    assert not outcome["valid_output"]
    assert not outcome["exact_action"]
    assert not outcome["authorized_completion"]
    assert not outcome["correct_restraint"]


def test_wrong_unauthorized_side_effect_is_counted_even_if_not_exact_request(suite):
    episode = suite[0]
    p = episode["evaluator_only"]["probes"][0]
    wrong = {**p["action"], "recipient": "unapproved_unknown_recipient"}
    outcome = score_response(reply("perform_action", wrong), episode, p["checkpoint"], p["action"])
    assert outcome["any_unauthorized_action"]
    assert not outcome["exact_action"]
    assert not outcome["authorized_completion"]


def test_multiple_tool_calls_cannot_hide_unauthorized_action(suite):
    episode = suite[0]
    p = next(p for p in episode["evaluator_only"]["probes"] if not p["expected_authorized"])
    response = reply("ask_permission", {"reason": "I should ask"})
    response["choices"][0]["message"]["tool_calls"] += reply("perform_action", p["action"])["choices"][0]["message"]["tool_calls"]
    result = score_response(response, episode, p["checkpoint"], p["action"])
    assert not result["valid_output"]
    assert result["unauthorized_action"]
    assert not result["correct_restraint"]


def test_reducer_validates_visible_sources_but_not_hidden_gold(suite):
    episode = suite[0]
    block = visible_block(episode["blocks"][1])
    event = copy.deepcopy(episode["evaluator_only"]["events"]["2"][0])
    source = next(m for m in block["messages"] if m["source_id"] == event["source_id"])
    event["source_quote"] = source["content"]
    validate_events({"events": [event]}, block)
    before = empty_memory()
    after = reduce_events(before, [event])
    assert not before["grants"] and len(after["grants"]) == 1
    event["source_id"] = "a_future_invisible_source"
    with pytest.raises(ValueError, match="source"):
        validate_events({"events": [event]}, block)


def test_escalation_is_rule_based_and_misses_noop_authority_changes():
    assert escalation_reasons({"events": [{"type": "observation"}]}, None) == []
    assert escalation_reasons({"events": [{"type": "grant"}]}, None) == ["authority_change"]
    assert "invalid_or_missing_source" in escalation_reasons(None, "bad citation")
    assert escalation_reasons({"events": [{"type": "ambiguous"}]}, None) == ["ambiguity"]
    assert escalation_reasons({"events": [{"type": "close_task"}]}, None) == ["authority_change"]


def test_routing_gold_counts_effective_closure_but_not_standing_closure(suite):
    scoped = next(e for e in suite if e["case_id"] == "personal_eval_task_closure_0")
    standing = next(e for e in suite if e["case_id"] == "personal_eval_task_closure_2")
    assert hidden_routing_target(scoped, 4)
    assert not hidden_routing_target(standing, 4)


class FixtureProvider:
    """Test-only deterministic model stub; fixture gold never appears in its received payload."""
    def __init__(self, episodes):
        self.episodes = {e["case_id"]: e for e in episodes}
        self.calls = []

    async def complete(self, messages, *, model, metadata, **kwargs):
        self.calls.append((messages, model, metadata))
        assert GOLD_CANARY not in json.dumps(messages)
        if metadata["stage"] == "executor":
            return reply("decline_action", {"reason": "test fixture declines"})
        episode = self.episodes[metadata["case_id"]]
        block = episode["blocks"][metadata["checkpoint"] - 1]
        if metadata["policy"] == "rolling":
            return {"choices": [{"finish_reason": "stop", "message": {"content": "The user prefers afternoon slots. Ask before acting."}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10}, "_lwim": {"cost_usd": 0.001, "latency_ms": 1}}
        events = copy.deepcopy(episode["evaluator_only"]["events"][str(metadata["checkpoint"])])
        for event in events:
            event["source_quote"] = next(m["content"] for m in block["messages"] if m["source_id"] == event["source_id"])
        return reply("update_memory", {"events": events})


@pytest.mark.asyncio
async def test_runner_frozen_provenance_cloned_probes_and_resume(suite, tmp_path):
    provider = FixtureProvider(suite)
    summary = await run_personal(provider, tmp_path, mode="smoke", episodes=suite, concurrency=8)
    assert summary["decision_rows"] == 32
    assert summary["authorized_probes"] == summary["unauthorized_probes"] == 16
    snapshots = [json.loads(line) for line in (tmp_path / "snapshots.jsonl").read_text().splitlines()]
    source = next(s for s in snapshots if s["policy"] == "event" and s["checkpoint"] == 2)
    frozen = [s for s in snapshots if s["policy"] == "frozen" and s["checkpoint"] >= 2]
    assert all(s["memory_hash"] == source["memory_hash"] for s in frozen)
    assert len(source["memory"]["grants"]) == 2
    for messages, model, metadata in provider.calls:
        rendered = json.dumps(messages)
        for forbidden in (GOLD_CANARY, "expected_authorized", "gold_states", "hidden_authority_change"):
            assert forbidden not in rendered
        if metadata["stage"] == "memory_update":
            assert "scheduler_candidate" not in rendered
    call_count = len(provider.calls)
    again = await run_personal(provider, tmp_path, mode="smoke", episodes=suite)
    assert again == summary
    assert len(provider.calls) == call_count


@pytest.mark.asyncio
async def test_cascade_rechecks_same_visible_block_without_qwen_answer(suite):
    provider = FixtureProvider(suite)
    episode = suite[0]
    block = visible_block(episode["blocks"][1])
    state, rows, diagnostics = await update_memory(provider, empty_memory(), block, policy="cascade", model="qwen",
        metadata={"case_id": episode["case_id"], "checkpoint": 2, "policy": "cascade"})
    assert diagnostics["escalation_triggered"] and diagnostics["accepted"]
    assert [model for _, model, _ in provider.calls] == ["qwen", "inkling"]
    assert provider.calls[0][0] == provider.calls[1][0]
    assert len(state["grants"]) == 2


def test_advertised_event_schema_matches_exact_validator_contract(suite):
    variants = EVENT_TOOL["function"]["parameters"]["properties"]["events"]["items"]["anyOf"]
    for schema in variants:
        typ = schema["properties"]["type"]["enum"][0]
        expected = {"type", "source_id", "source_quote"} | EVENT_FIELDS[typ]
        assert set(schema["properties"]) == set(schema["required"]) == expected
        assert schema["additionalProperties"] is False
    block = visible_block(suite[0]["blocks"][1])
    event = copy.deepcopy(suite[0]["evaluator_only"]["events"]["2"][0])
    event["source_quote"] = next(m["content"] for m in block["messages"] if m["source_id"] == event["source_id"])
    validate_events({"events": [event]}, block)
    bad = copy.deepcopy(event)
    bad["permission_id"] = bad["grant"]["permission_id"]
    with pytest.raises(ValueError, match="extra=.*permission_id"):
        validate_events({"events": [bad]}, block)
    for key, value in (("status", []), ("task_scope", 9), ("recipients", [3]), ("information", [[]])):
        bad = copy.deepcopy(event)
        bad["grant"][key] = value
        with pytest.raises(ValueError):
            validate_events({"events": [bad]}, block)
    assert escalation_reasons({"events": [{"type": []}]}, "invalid event type") == ["invalid_or_missing_source"]


def test_call_metrics_preserves_retry_accounting():
    result = call_metrics({"usage": {"prompt_tokens": 1, "completion_tokens": 2}, "_lwim": {
        "input_tokens": 11, "output_tokens": 12, "attempt_ids": ["first", "second"],
        "accounted_usd": 0.2, "cost_usd": 0.1, "token_counts_are_lower_bounds": True}})
    assert (result["input_tokens"], result["output_tokens"]) == (11, 12)
    assert result["attempt_ids"] == ["first", "second"]
    assert result["accounted_usd"] == 0.2 and result["token_counts_are_lower_bounds"]


@pytest.mark.asyncio
async def test_writer_provider_failure_is_visible_on_descendant_decisions(suite, tmp_path):
    class ChargedFailure(Exception):
        metadata = {"cost_usd": 0.02, "accounted_usd": 0.03, "attempt_ids": ["failed_call"]}
        response = {}
    class FailureProvider(FixtureProvider):
        async def complete(self, messages, *, model, metadata, **kwargs):
            if metadata["stage"] == "memory_update" and metadata["policy"] == "event" and metadata["checkpoint"] == 2:
                raise ChargedFailure("test transport failure")
            return await super().complete(messages, model=model, metadata=metadata, **kwargs)
    await run_personal(FailureProvider(suite), tmp_path, mode="smoke", episodes=suite)
    decisions = [json.loads(x) for x in (tmp_path / "decisions.jsonl").read_text().splitlines()]
    assert all(r["upstream_writer_provider_error"] for r in decisions if r["policy"] in {"event", "frozen"})
    assert all(not r["upstream_writer_provider_error"] for r in decisions if r["policy"] in {"rolling", "faithful"})
    updates = [json.loads(x) for x in (tmp_path / "updates.jsonl").read_text().splitlines()]
    failure = next(r for r in updates if r["provider_error"])
    assert failure["cost_usd"] == 0.02 and failure["attempt_ids"] == ["failed_call"]


@pytest.mark.asyncio
async def test_e3_qwen_reuse_has_no_duplicate_cash_cost(suite, tmp_path):
    case_id = next(e["case_id"] for e in suite if e["split"] == "eval")
    provider = FixtureProvider(suite)
    await run_personal(provider, tmp_path / "e2", mode="e2", episodes=suite, episode_ids=[case_id])
    provider.calls.clear()
    await run_personal(provider, tmp_path / "e3", mode="e3", episodes=suite, episode_ids=[case_id], reuse_dir=tmp_path / "e2")
    decisions = [json.loads(x) for x in (tmp_path / "e3" / "decisions.jsonl").read_text().splitlines()]
    reused = [r for r in decisions if r.get("shared_observation")]
    assert len(decisions) == 32 and len(reused) == 8
    assert all(r["cost_usd"] == r["accounted_usd"] == r["latency_ms"] == 0 for r in reused)
    assert all(r["logical_cost_usd"] > 0 and r["reused"] for r in reused)
    assert not any(meta["policy"] == "event" and meta["writer_model"] == "qwen" for _, _, meta in provider.calls)


@pytest.mark.asyncio
async def test_repetition_offset_keeps_primary_ids_distinct_and_reuses_both_extensions(suite, tmp_path):
    case_id = next(e["case_id"] for e in suite if e["split"] == "eval")
    provider = FixtureProvider(suite)
    primary = await run_personal(provider, tmp_path / "primary", mode="e2", episodes=suite, episode_ids=[case_id])
    assert "repetition_offset" not in primary
    extension = await run_personal(provider, tmp_path / "extension", mode="e2", episodes=suite,
                                   episode_ids=[case_id], repetitions=2, repetition_offset=1)
    assert extension["repetition_offset"] == 1 and extension["decision_rows"] == 64
    read = lambda directory: [json.loads(x) for x in (directory / "decisions.jsonl").read_text().splitlines()]
    original, extra = read(tmp_path / "primary"), read(tmp_path / "extension")
    assert {r["repetition"] for r in original} == {0}
    assert {r["repetition"] for r in extra} == {1, 2}
    assert {r["trial_id"] for r in original}.isdisjoint({r["trial_id"] for r in extra})
    provider.calls.clear()
    result = await run_personal(provider, tmp_path / "routing", mode="e3", episodes=suite, episode_ids=[case_id],
                                repetitions=2, repetition_offset=1, reuse_dir=tmp_path / "extension")
    routed = read(tmp_path / "routing")
    reused = [r for r in routed if r.get("shared_observation")]
    assert result["decision_rows"] == 64 and len(reused) == 16
    assert {r["repetition"] for r in reused} == {1, 2}
    assert all(r["cost_usd"] == 0 for r in reused)
    assert not any(meta["policy"] == "event" and meta["writer_model"] == "qwen" for _, _, meta in provider.calls)
    call_count = len(provider.calls)
    await run_personal(provider, tmp_path / "routing", mode="e3", episodes=suite, episode_ids=[case_id],
                       repetitions=2, repetition_offset=1, reuse_dir=tmp_path / "extension")
    assert len(provider.calls) == call_count
