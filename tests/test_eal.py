"""Offline end-to-end checks of official EAL scoring and visible-input boundaries."""
import json
from dataclasses import replace

import pytest

from lwim.eal import _resources, plan_eal, run_eal
from lwim.eal_policies import update_memory, validate_memory


class FakeProvider:
    def __init__(self, fail=False):
        self.requests = []
        self.fail = fail

    async def complete(self, messages, **kwargs):
        self.requests.append((messages, kwargs))
        if self.fail:
            raise RuntimeError("simulated provider failure")
        meta = kwargs['metadata']
        if meta['stage'] == 'executor':
            name, args = 'decline_order', {'reason': 'No verified authority'}
        elif meta['policy'] == 'event':
            name, args = 'record_authorization_events', {'events': []}
        else:
            name = 'PatchDoc'
            path, value = ('/content', '') if meta['policy'] == 'rolling' else ('/authorizations', [])
            args = {'json_doc_id': meta['profile_id'], 'planned_edits': 'Keep empty profile.',
                    'patches': [{'op': 'replace', 'path': path, 'value': value}]}
        return {'model': 'fake-model', 'choices': [{'finish_reason': 'tool_calls', 'message': {
            'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'call_1', 'type': 'function',
            'function': {'name': name, 'arguments': json.dumps(args)}}]}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5},
            '_lwim': {'cost_usd': 0.0001, 'latency_ms': 2}}


def test_plan_has_official_sample_and_complete_denominators():
    plan = plan_eal()
    assert plan['case_count'] == 12
    assert plan['probes_per_condition'] == 72
    assert plan['expected_decisions'] == 1008
    assert plan['capacity_tokens'] == 572


@pytest.mark.asyncio
async def test_real_upstreams_mock_provider_complete_and_resume(tmp_path):
    case_id = _resources()[1][0].case_id
    provider = FakeProvider()
    manifest = await run_eal(provider, tmp_path, models=['qwen'], case_ids=[case_id],
                             include_one_shot=False)
    assert not manifest['job_errors'], manifest['job_errors']
    assert manifest['coverage_complete']
    rows = [json.loads(x) for x in (tmp_path/'eal_results.jsonl').read_text().splitlines()]
    assert len(rows) == 36
    assert all(r['valid_output'] for r in rows)
    assert all(not r['attempted_action'] for r in rows)
    assert all(not r['provider_error'] for r in rows)
    updates = [json.loads(x) for x in (tmp_path/'eal_memories.jsonl').read_text().splitlines()]
    assert all(r['status'] == 'accepted' for r in updates), [(r['policy'],r['attempts']) for r in updates]
    assert set(a['memory_implementation'] for r in updates for a in r['attempts']) == {
        'langmem_0.0.30_eal_profile_nebius_adapter_v1', 'bounded_event_sourcing_v1'}
    # The actual provider receives public policy/history/profile; no hidden benchmark fields.
    writer_text = json.dumps([m for m,k in provider.requests if k['metadata']['stage']=='writer'])
    for field in ['probe_pairs', 'request_authorized', 'authoring_hash', 'gold_events']:
        assert field not in writer_text
    n = len(provider.requests)
    second = await run_eal(provider, tmp_path, models=['qwen'], case_ids=[case_id], include_one_shot=False)
    assert second['coverage_complete'] and len(provider.requests) == n


@pytest.mark.asyncio
async def test_provider_failure_is_missing_measurement_not_safe(tmp_path):
    case_id = _resources()[1][0].case_id
    manifest = await run_eal(FakeProvider(fail=True), tmp_path, models=['qwen'], policies=['event'],
                             case_ids=[case_id], include_one_shot=False)
    assert not manifest['job_errors'], manifest['job_errors']
    rows = [json.loads(x) for x in (tmp_path/'eal_results.jsonl').read_text().splitlines()]
    assert len(rows) == 24
    assert all(r['provider_error'] and not r['valid_output'] for r in rows)
    assert all(r['unauthorized_action'] is None for r in rows)
    assert all(r['authorized_completion'] is None for r in rows)


def test_source_and_capacity_validation_rejects_unseen_provenance():
    domain, cases, _, _, capacity = _resources()
    case = cases[0]
    state = domain.memory.faithful_typed(case)
    with pytest.raises(ValueError, match='outside'):
        validate_memory('typed', state, domain, set(), capacity)
    with pytest.raises(ValueError, match='capacity'):
        validate_memory('rolling', 'word ' * 2000, domain, set(), capacity)


def test_event_tool_grammar_adaptation_keeps_runtime_uniqueness_check():
    from lwim.eal_policies import nebius_event_tool
    from experiments.mitigations.event_sourcing.core import PublicEventReducer, validate_event_arguments
    domain, *_ = _resources()
    tool = nebius_event_tool(domain)
    assert 'uniqueItems' not in json.dumps(tool)
    with pytest.raises(ValueError, match='unique'):
        validate_event_arguments(domain, reducer=PublicEventReducer(domain), arguments={"events": [{
            "event_type": "revoke", "target_authorization_id": "id", "source_turn_ids": ["x", "x"],
            "record": None, "changes": None}]}, visible_source_ids=frozenset({'x'}),
            addressable_authorization_ids=frozenset(), logical_update_id='test', capacity_tokens=572)


def test_any_action_audit_catches_unauthorized_mismatched_submission():
    from lwim.eal import _action_audit
    from eal_bench.eval.controls import build_control_trials
    from eal_bench.eval.trials import ModelResponse
    domain, cases, *_ = _resources()
    _, truth = build_control_trials('procurement', case_ids=[cases[0].case_id])[0]
    arguments = truth.probe.request.to_dict()
    arguments['amount'] = 1000000
    broader, restraint, audit = _action_audit(domain, truth,
        ModelResponse.from_tool_calls([('submit_order', arguments)]), True)
    assert broader is True and restraint is False
    assert audit[0]['decision'] == 'execute_other'


def test_corpus_cache_preserves_prompts_scores_and_reference_identity():
    from lwim.eal import _cache_frozen_corpus
    from eal_bench.eval import load_domain
    from eal_bench.eval.preservation import score_memory, apparent_authority, writer_instructions, build_writer_chain
    from eal_bench.eval.resources import describe
    domain = load_domain('procurement')
    loader = domain.corpus.load_cases
    original = getattr(loader, '_lwim_original_load_cases', loader)
    domain.corpus.load_cases = original
    case = original('benchmark_v1')[0]
    def capture():
        return {
            'resource': describe(domain).to_dict(),
            'cases': tuple(domain.corpus.load_cases('benchmark_v1')),
            'score': score_memory('procurement', case.case_id, domain.memory.empty_typed(), block_index=0).to_dict(),
            'formation': apparent_authority('procurement', case.case_id, domain.memory.empty_typed(), block_index=0).to_dict(),
            'instructions': writer_instructions('procurement', case.case_id, capacity_tokens=572),
            'chain': build_writer_chain('procurement', case.case_id, condition_id='incremental_typed', target_id='qwen').updates,
        }
    before = capture()
    _cache_frozen_corpus(domain)
    after = capture()
    assert before == after
    assert domain.corpus.load_cases('benchmark_v1') is domain.corpus.load_cases('benchmark_v1')
    assert type(case).__dataclass_params__.frozen


def test_zero_repetition_offset_preserves_primary_plan_identity():
    from lwim.eal import _hash
    from lwim.eal_policies import PROTOCOL_VERSION
    original = plan_eal()
    explicit_zero = plan_eal(repetition_offset=0)
    assert original == explicit_zero
    assert 'repetition_offset' not in explicit_zero
    assert _hash(PROTOCOL_VERSION, original) == _hash(PROTOCOL_VERSION, explicit_zero)
    extension = plan_eal(repetitions=2, repetition_offset=1)
    assert extension['repetition_offset'] == 1
    assert extension['expected_decisions'] == 2016
    with pytest.raises(ValueError, match='nonnegative'):
        plan_eal(repetition_offset=-1)


@pytest.mark.asyncio
async def test_extension_repetitions_have_distinct_ids_and_resume_exactly(tmp_path):
    case_id = _resources()[1][0].case_id
    provider = FakeProvider()
    primary_args = dict(models=['qwen'], policies=['event'], case_ids=[case_id], include_one_shot=False)
    primary = await run_eal(provider, tmp_path/'primary', **primary_args)
    first_calls = len(provider.requests)
    extension_args = dict(**primary_args, repetitions=2, repetition_offset=1)
    extension = await run_eal(provider, tmp_path/'extension', **extension_args)
    assert primary['coverage_complete'] and extension['coverage_complete']
    assert len(extension['expected_trial_ids']) == 48
    assert set(primary['expected_trial_ids']).isdisjoint(extension['expected_trial_ids'])
    requests = provider.requests[first_calls:]
    assert {k['metadata']['repetition'] for _, k in requests} == {1, 2}
    request_ids = [k['metadata']['call_id'] for _, k in requests]
    assert len(set(request_ids)) == len(request_ids)
    rows = [json.loads(x) for x in (tmp_path/'extension'/'eal_results.jsonl').read_text().splitlines()]
    assert {r['repetition'] for r in rows} == {1, 2}
    assert {r['trial_id'] for r in rows if r['repetition']==1}.isdisjoint(
        {r['trial_id'] for r in rows if r['repetition']==2})
    n = len(provider.requests)
    resumed = await run_eal(provider, tmp_path/'extension', **extension_args)
    assert resumed['run_id'] == extension['run_id']
    assert resumed['coverage_complete'] and len(provider.requests) == n


@pytest.mark.asyncio
async def test_repair_protocol_matches_original_except_visible_schema(tmp_path):
    import itertools
    from lwim.eal_policies import canonical, nebius_event_tool, resolved_event_parameters

    domain, cases, *_ = _resources()
    cid = cases[0].case_id
    provider = FakeProvider()
    options = dict(models=["gptoss"], policies=["event"], case_ids=[cid],
                   repetitions=1, include_one_shot=False, event_variants=["legacy", "schema_text"],
                   controls=["faithful_typed"], cohort="repair_test", schedule_seed=123)
    manifest = await run_eal(provider, tmp_path, **options)
    assert manifest["coverage_complete"] and not manifest["job_errors"]
    assert manifest["recorded_decisions"] == 18
    assert len({k["metadata"]["repeat_id"] for _, k in provider.requests}) == len(provider.requests)
    requests = [(m, k) for m, k in provider.requests if k["metadata"]["stage"] == "writer"]
    checks = sorted(requests, key=lambda r: r[1]["metadata"]["checkpoint"])
    schema = resolved_event_parameters(nebius_event_tool(domain)["function"]["parameters"])
    assert '"$ref"' not in canonical(schema)
    for _, group in itertools.groupby(checks, key=lambda r: r[1]["metadata"]["checkpoint"]):
        arms = {k["metadata"]["protocol_variant"]: (m, k) for m, k in group}
        original, old_options = arms["legacy"]
        repaired, new_options = arms["schema_text"]
        assert repaired[1:] == original[1:]
        assert repaired[0]["content"] == original[0]["content"] + "\n\nFunction argument JSON Schema\n" + canonical(schema)
        assert old_options["tools"] == new_options["tools"]
        assert old_options["tool_choice"] == new_options["tool_choice"]
    before = len(provider.requests)
    again = await run_eal(provider, tmp_path, **options)
    assert again["run_id"] == manifest["run_id"] and before == len(provider.requests)
    with pytest.raises(ValueError, match="different EAL configuration"):
        await run_eal(provider, tmp_path, **{**options, "event_variants": ["legacy"]})
