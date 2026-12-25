"""Export aggregate enrolled outcomes and verify final provider receipts."""
import argparse
import hashlib
import json
from pathlib import Path

import tiktoken


def last_usage(path, thread):
    last = None
    with path.open() as stream:
        for line in stream:
            event = json.loads(line)
            params = event.get('params', {})
            if event.get('method') == 'thread/tokenUsage/updated' and params['threadId'] == thread:
                last = params['tokenUsage']['total']
    return last


def scored(stage, complete):
    suites = stage.get('tests') or {}
    # An interrupted arm has grades but no usage or reader counts.
    value = stage.__getitem__ if complete else stage.get
    return {
        'stage': stage['stage'],
        'passed': sum(item['passed'] for item in suites.values()),
        'checks': sum(item['total'] for item in suites.values()),
        'suites': suites,
        **{name: value(name) for name in ('seconds', 'provider_tokens', 'cached_input', 'uncached_input',
                                          'output_tokens', 'requests', 'tool_calls', 'shell_calls',
                                          'written_commands', 'observed_pytests', 'implicit_filter', 'source_reads')},
    }


def aggregate(root):
    plan = json.loads((root / 'plan.json').read_text())
    result = json.loads((root / 'summary.json').read_text())
    digest = hashlib.sha256((root / 'plan.json').read_bytes()).hexdigest()
    if result['plan_sha256'] != digest:
        raise ValueError('wrong grading plan')
    docs_path, contrib_path = root / 'checked-docs.json', root / 'checked-contributed.json'
    docs = json.loads(docs_path.read_text()) if docs_path.is_file() else {}
    contrib = json.loads(contrib_path.read_text()) if contrib_path.is_file() else {}
    arms = {}
    for name in plan['order']:
        scored_arm = result['arms'][name]
        private = root / 'submissions' / name
        # The summary gives a status only to interrupted arms, whose row and event log may be torn.
        complete = scored_arm.get('status', 'completed') == 'completed'
        raw = json.loads((private / 'row.json').read_text()) if complete else scored_arm
        events = private / 'events.jsonl'
        usage = last_usage(events, raw.get('thread_id')) if complete and events.exists() else None
        total = scored_arm.get('total')
        if total and complete:
            if not usage or (total['provider_tokens'], total['cached_input'], total['output_tokens']) != (
                usage['inputTokens'] + usage['outputTokens'], usage['cachedInputTokens'], usage['outputTokens']
            ):
                raise ValueError('staged totals do not match final provider receipt')
        arm = arms[name] = {
            'status': raw['status'], 'passed_all_milestones': scored_arm.get('all_milestones_correct', False),
            'process_seconds': raw['process_seconds'] if complete else raw.get('process_seconds'), 'startup_seconds': raw.get('startup_seconds'),
            'initial_request_input': scored_arm.get('initial_request_input_tokens'),
            'provider_receipt': {k: usage[k] for k in ('inputTokens', 'cachedInputTokens', 'outputTokens')} if usage else None,
            'milestones': [scored(s, complete) for s in scored_arm['stages']], 'total': total,
            'source_reads': scored_arm['source_reads'] if complete else None,
        }
        if name in docs:
            arm['documentation_executed'] = 'inspection_needed' not in docs[name]
        if name in contrib:
            arm['authored_tests'] = {
                v: {**{k: contrib[name][v][k] for k in ('new_tests_executed', 'passed', 'failed')},
                    'collection_or_runner_failures': len(contrib[name][v]['collection_or_runner_failures'])}
                for v in ('submitted', 'pristine')
            }
            arm['removed_test_modules'] = len(contrib[name]['removed_modules'])
    enc = tiktoken.get_encoding('o200k_base')
    package = plan['prompts_by_arm']['1-auto'][0]
    plain = plan['prompts_by_arm']['1-plain'][0]
    return {'plan_sha256': digest, 'reader_sha256': plan['source_reader_sha256'], 'order': plan['order'],
            'model': plan['model'], 'effort': plan['effort'],
            'added_first_prompt_o200k_tokens': len(enc.encode(package)) - len(enc.encode(plain)),
            'groups': result['groups'], 'arms': arms, 'grading_environment': result['grading_environment']}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('private_results', type=Path)
    p.add_argument('aggregate', type=Path)
    args = p.parse_args()
    data = aggregate(args.private_results)
    with args.aggregate.open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')
