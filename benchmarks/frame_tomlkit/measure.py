"""Count private raw app-server notifications. Emit only numeric aggregates."""

from collections import Counter
import json
from pathlib import Path
import re

from fixture import SETUP


def measure(path):
    total = Counter()
    stages = {}
    usage = None
    pending = {}
    signature = re.compile(r"""\beval\s*\(\s*load\s*\(\s*(["'])x\1\s*\)\s*\)\s*\(""")
    started = set()
    finished = set()
    if not path.exists():
        return {'usage': None, 'counts': {}, 'stages': []}
    with path.open() as records:
        for line in records:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if records.read(1) or line.endswith('\n'):
                    raise
                total['partial_final_record'] += 1
                break
            kind = event.get('method')
            p = event.get('params', {})
            turn = p.get('turnId')
            if kind == 'turn/started':
                turn = p['turn']['id']
                stages.setdefault(turn, Counter())
            counters = stages.get(turn)

            def inc(name, amount=1):
                total[name] += amount
                if counters is not None:
                    counters[name] += amount

            item = p.get('item', {})
            if kind in ('item/started', 'item/completed') and item.get('type') == 'commandExecution':
                seen = started if kind == 'item/started' else finished
                if item['id'] not in seen:
                    seen.add(item['id'])
                    inc('shell_started' if kind == 'item/started' else 'shell_completed')
            if kind == 'rawResponse/completed':
                inc('raw_responses')
            if kind == 'rawResponseItem/completed' and item.get('type') == 'custom_tool_call':
                inc('outer_calls')
                source = item.get('input', '')
                setups = int(SETUP in source)
                matches = len(signature.findall(source))
                inc('literal_setup_calls', setups)
                inc('literal_reuse_sites', matches)
                if matches:
                    pending[item.get('call_id')] = True
            if kind == 'rawResponseItem/completed' and item.get('type') == 'custom_tool_call_output':
                if pending.pop(item.get('call_id'), False):
                    inc('reuse_replies')
                    output = item.get('output', '')
                    if not isinstance(output, str):
                        output = '\n'.join(x.get('text', '') for x in output if isinstance(x, dict))
                    rendered = re.search(r'^\{[^\n]*"chunk_id"[^\n]*\}\n', output, flags=re.M)
                    if rendered:
                        inc('framed_replies_observed')
            if kind == 'thread/tokenUsage/updated':
                current = p['tokenUsage']['total']
                if usage is None or any(current[k] != usage[k] for k in ('inputTokens', 'outputTokens')):
                    inc('usage_updates')
                    for k in ('inputTokens', 'cachedInputTokens', 'outputTokens'):
                        delta = current[k] - (usage[k] if usage else 0)
                        if delta < 0:
                            raise ValueError('usage decreased')
                        if counters is not None:
                            counters[k] += delta
                    usage = current
    return {'usage': usage, 'counts': dict(total), 'stages': [dict(v) for v in stages.values()]}


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('events', type=Path)
    print(json.dumps(measure(parser.parse_args().events), indent=2))
