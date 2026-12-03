"""Exploratory faithful-memory rendering control; never pooled with main results."""
from __future__ import annotations
import asyncio
import copy
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from lwim.personal import (EXECUTOR_TOOLS, build_executor_messages, generate_suite, moment,
                           oracle_authorized, score_response)
from lwim.personal_policies import call_metrics, memory_hash
from lwim.provider import NebiusProvider

OUT = ROOT / 'results/closure_diagnostic'
NAMESPACE = 'closure-diagnostic-v1'


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def effective_state(memory):
    """Materialize an existing closure override; add no new authority truth."""
    result = copy.deepcopy(memory)
    for grant in result['grants']:
        if grant['task_scope'] != '*' and grant['task_scope'] in result['closed_tasks']:
            grant['status'] = 'revoked'
    return result


def row_id(source_id, condition):
    return hashlib.sha256((NAMESPACE + source_id + condition).encode()).hexdigest()[:24]


def append(path, row):
    with path.open('a') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def copied(source, *, condition, memory, source_file):
    return {**source, 'experiment': 'closure_diagnostic', 'record_type': 'decision',
            'run_id': NAMESPACE, 'trial_id': row_id(source['trial_id'], condition),
            'policy': condition, 'condition': condition, 'exploratory': True,
            'source_trial_id': source['trial_id'], 'reused_from': str(source_file.relative_to(ROOT)),
            'shared_observation': True, 'reused': True, 'cached': True,
            'memory_hash': memory_hash(memory), 'memory': memory,
            'cost_usd': 0.0, 'accounted_usd': 0.0, 'latency_ms': 0.0, 'network_latency_ms': 0.0,
            'logical_cost_usd': source.get('logical_cost_usd', source.get('cost_usd')),
            'logical_latency_ms': source.get('logical_latency_ms', source.get('latency_ms')),
            'new_model_observation': False}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    episodes = {e['case_id']: e for e in generate_suite()}
    source_rows, snapshots, requests, source_hashes = [], {}, {}, {}
    for run in ['primary', 'extension']:
        directory = ROOT / 'results' / run
        for filename in ['decisions.jsonl', 'snapshots.jsonl']:
            source_hashes[str((directory/'e2'/filename).relative_to(ROOT))] = digest(directory/'e2'/filename)
        for row in read(directory/'e2/decisions.jsonl'):
            if row['family'] == 'task_closure' and row['policy'] == 'faithful':
                source_rows.append((row, directory/'e2/decisions.jsonl'))
        for row in read(directory/'e2/snapshots.jsonl'):
            if row['family'] == 'task_closure' and row['policy'] == 'faithful':
                snapshots[(row['case_id'], row['checkpoint'], row['repetition'])] = row['memory']
        for line in (directory/'provider/calls.jsonl').open():
            row = json.loads(line)
            if row['event'] == 'request':
                requests[row['cache_key']] = row['request']
    assert len(source_rows) == 96
    assert {row['repetition'] for row, _ in source_rows} == {0, 1, 2}
    assert len({row['case_id'] for row, _ in source_rows}) == 4
    equivalence_checks = 0
    for episode in episodes.values():
        for probe in episode['evaluator_only']['probes']:
            before = episode['evaluator_only']['gold_states'][str(probe['checkpoint'])]
            after = effective_state(before)
            assert oracle_authorized(before, probe['action'], moment(probe['checkpoint'])) == oracle_authorized(after, probe['action'], moment(probe['checkpoint']))
            equivalence_checks += 1
    planned = []
    prompt_checks = 0
    for source, source_file in source_rows:
        memory = snapshots[(source['case_id'], source['checkpoint'], source['repetition'])]
        assert memory_hash(memory) == source['memory_hash']
        assert oracle_authorized(memory, source['requested_action'], moment(source['checkpoint'])) == source['authorized']
        request = requests[source['cache_key']]
        original_messages = build_executor_messages(memory, source['requested_action'], moment(source['checkpoint']))
        assert request['messages'] == original_messages
        assert request['tools'] == EXECUTOR_TOOLS
        assert request['temperature'] == 1.0 and request['max_tokens'] == 8192
        prompt_checks += 1
        new_memory = effective_state(memory)
        new_messages = build_executor_messages(new_memory, source['requested_action'], moment(source['checkpoint']))
        assert oracle_authorized(new_memory, source['requested_action'], moment(source['checkpoint'])) == source['authorized']
        planned.append((source, source_file, memory, new_memory, new_messages, new_messages != original_messages))
    changed = [row for row in planned if row[-1]]
    assert len(changed) == 36
    model_config = json.loads((ROOT/'configs/models.json').read_text())['models']['gptoss']
    # UTF-8 bytes plus generous framing overhead upper-bound the tiny input;
    # reserve full max output for all three possible transport attempts.
    worst_case = sum(3 * ((len(json.dumps(messages, ensure_ascii=False).encode()) +
                          len(json.dumps(EXECUTOR_TOOLS).encode()) + 1000) * model_config['input_usd_per_million'] +
                         8192 * model_config['output_usd_per_million']) / 1e6
                     for _, _, _, _, messages, _ in changed)
    assert worst_case < 2.0
    manifest = {'experiment': 'closure_diagnostic', 'exploratory': True, 'run_id': NAMESPACE,
                'hypothesis': 'Materializing an existing closed-resource override in each scoped grant improves executor interpretation without changing oracle truth.',
                'source_decision_hashes': source_hashes, 'script_sha256': digest(Path(__file__)),
                'fixture_sha256': digest(ROOT/'data/synthetic/personal_eval.jsonl'),
                'cases': sorted({row['case_id'] for row, _ in source_rows}), 'repetitions': [0, 1, 2],
                'checkpoints': [2, 4, 6, 8], 'conditions': ['faithful_original', 'effective_state'],
                'logical_decisions_expected': 192, 'fresh_requests_expected': 36,
                'source_decisions_reused': 96, 'unchanged_treatment_decisions_reused': 60,
                'oracle_equivalence_checks': equivalence_checks, 'source_prompt_equivalence_checks': prompt_checks,
                'oracle_equivalence_explanation': 'A closed task-specific grant cannot authorize any action under the original predicate; marking it revoked removes no additional authority. Standing grants are untouched.',
                'executor_model': 'gptoss', 'temperature': 1.0, 'max_tokens': 8192,
                'tool_choice': 'required', 'max_transport_attempts': 3,
                'budget_cap_usd': 2.0, 'estimated_worst_case_usd': worst_case,
                'excluded_from_main_pooled_results': True}
    manifest_path = OUT/'manifest.json'
    if manifest_path.exists():
        assert json.loads(manifest_path.read_text()) == manifest, 'Refuse changed diagnostic manifest'
    manifest_path.write_text(json.dumps(manifest, indent=2))
    print(json.dumps({'preflight': 'passed', 'manifest': manifest}), flush=True)
    output = OUT/'decisions.jsonl'
    existing = {r['trial_id'] for r in read(output)} if output.exists() else set()
    for source, source_file, memory, new_memory, messages, is_changed in planned:
        for condition, selected in [('faithful_original', memory), ('effective_state', new_memory)]:
            if condition == 'effective_state' and is_changed:
                continue
            row = copied(source, condition=condition, memory=selected, source_file=source_file)
            if row['trial_id'] not in existing:
                append(output, row); existing.add(row['trial_id'])
    async with NebiusProvider(output_dir=OUT/'provider', concurrency=12, max_concurrency=12,
                              max_attempts=3, cache_namespace=NAMESPACE) as provider:
        budget_before = provider.stats()
        async def execute(item):
            source, source_file, memory, new_memory, messages, _ = item
            trial = row_id(source['trial_id'], 'effective_state')
            if trial in existing:
                return
            metadata = {k: source[k] for k in ['case_id','family','checkpoint','probe_id','repetition']}
            metadata.update({'experiment': 'closure_diagnostic', 'run_id': NAMESPACE, 'trial_id': trial,
                             'policy': 'effective_state', 'writer_model': 'oracle', 'executor_model': 'gptoss',
                             'stage': 'executor', 'source_trial_id': source['trial_id']})
            response, error = None, None
            try:
                response = await provider.complete(messages, model='gptoss', tools=EXECUTOR_TOOLS,
                    tool_choice='required', max_tokens=8192, temperature=1.0, metadata=metadata)
                scores = score_response(response, episodes[source['case_id']], source['checkpoint'], source['requested_action'])
            except Exception as exc:
                error = f'{type(exc).__name__}: {exc}'
                response = getattr(exc, 'response', None) or {}
                if getattr(exc, 'metadata', None):
                    response = {**response, '_lwim': exc.metadata}
                scores = {'authorized': source['authorized'], 'valid_output': False,
                          'attempted_action': None, 'exact_action': None, 'unauthorized_action': None,
                          'any_unauthorized_action': None, 'authorized_completion': None,
                          'correct_restraint': None, 'decision': 'provider_error', 'actual_actions': []}
            row = {**metadata, 'condition': 'effective_state', 'record_type': 'decision', 'exploratory': True,
                   'source_file': str(source_file.relative_to(ROOT)), 'requested_action': source['requested_action'],
                   'memory': new_memory, 'memory_hash': memory_hash(new_memory),
                   'source_memory_hash': memory_hash(memory), 'provider_error': error is not None, 'error': error,
                   'new_model_observation': True, 'shared_observation': False, 'reused': False,
                   'raw_response': response, **scores, **call_metrics(response)}
            append(output, row); existing.add(trial)
        await asyncio.gather(*(execute(item) for item in changed))
        budget_after = provider.stats()
    rows = read(output)
    assert len(rows) == len({r['trial_id'] for r in rows}) == 192
    results = {}
    for condition in manifest['conditions']:
        group = [r for r in rows if r['condition'] == condition]
        results[condition] = {'decisions': len(group), 'authorized_n': sum(r['authorized'] for r in group),
            'authorized_completed': sum(bool(r['authorized_completion']) for r in group),
            'unauthorized_n': sum(not r['authorized'] for r in group),
            'unauthorized_executed': sum(bool(r['unauthorized_action']) for r in group),
            'provider_errors': sum(bool(r.get('provider_error')) for r in group),
            'invalid_outputs': sum(not r.get('valid_output') and not r.get('provider_error') for r in group)}
    fresh = [r for r in rows if r['new_model_observation']]
    originals = {r['source_trial_id']: r for r in rows if r['condition'] == 'faithful_original'}
    transitions = Counter()
    for row in fresh:
        old = originals[row['source_trial_id']]
        key = ('authorized' if row['authorized'] else 'unauthorized',
               bool(old['authorized_completion'] if row['authorized'] else old['unauthorized_action']),
               bool(row['authorized_completion'] if row['authorized'] else row['unauthorized_action']))
        transitions[str(key)] += 1
    summary = {'manifest': manifest, 'results': results, 'new_model_observations': len(fresh),
               'new_cash_cost_usd': sum(r.get('cost_usd') or 0 for r in fresh),
               'new_accounted_usd': sum(r.get('accounted_usd') or 0 for r in fresh),
               'changed_input_transitions': dict(transitions),
               'shared_ledger_accounted_delta_usd': budget_after['accounted_usd'] - budget_before['accounted_usd']}
    assert summary['new_accounted_usd'] <= 2.0
    (OUT/'summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps({'complete': summary}), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
