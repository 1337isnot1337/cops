"""Identify consecutive result windows for already running packaging test processes."""
import argparse
import json
from pathlib import Path
import shlex


def scan(path):
    stages, stage, windows, processes = [], None, [], {}
    all_windows = 0
    for line in (path/'events.jsonl').open():
        event = json.loads(line)
        method, p = event.get('method'), event.get('params',{})
        if method == 'turn/started':
            stage = []
            stages.append(stage)
            start, end, edits, messages, other = [], [], [], [], []
        if stage is None:
            continue
        now = event.get('emittedAtMs')
        item = p.get('item',{})
        kind = item.get('type')
        if method == 'item/started' and kind == 'commandExecution':
            key = item['id']
            cmd = shlex.split(item['command'])[-1]
            processes[key] = dict(command=cmd, start=now)
            start.append(key)
        if method == 'item/completed' and kind == 'commandExecution':
            key = item['id']
            processes[key].update(end=now,exit=item['exitCode'],source=item.get('source'),output=item.get('aggregatedOutput') or '')
            end.append(key)
        if method in ('item/started','item/completed') and kind == 'fileChange':
            edits.append(now)
        if method in ('item/started','item/completed') and kind == 'agentMessage':
            messages.append(now)
        if method == 'thread/compacted' or (method == 'item/started' and kind not in ('agentMessage','reasoning','fileChange','commandExecution')):
            other.append(now)
        if method == 'thread/tokenUsage/updated':
            last = p['tokenUsage']['last']
            usage = {'total':last['totalTokens'],'cached':last['cachedInputTokens'],
                     'uncached':last['inputTokens']-last['cachedInputTokens'],'output':last['outputTokens']}
            assert usage['total'] == sum(usage[k] for k in ('cached','uncached','output'))
            stage.append(dict(starts=start,ends=end,edits=edits,messages=messages,other=other,at=now,usage=usage))
            start,end,edits,messages,other=[],[],[],[],[]
    for num,stage in enumerate(stages,1):
        for i in range(1,len(stage)-1):
            boundary, first, second = stage[i-1:i+2]
            if first['starts'] or first['edits'] or first['messages'] or first['other'] or len(first['ends']) != 1:
                continue
            a, = first['ends']
            live = {k for k,p in processes.items() if p['start']<=boundary['at']<p['end']}
            if len(live) != 2 or a not in live:
                continue
            b, = live-{a}
            if b not in second['ends']:
                continue
            both = [processes[k] for k in (a,b)]
            next_start = min([processes[k]['start'] for k in second['starts']]+second['edits']+second['messages']+second['other'],default=second['at'])
            if both[1]['end']>next_start:
                continue
            all_windows += 1
            # Check the frozen fixture's exact default and focused suites.
            scopes = ['PYTHONPATH=src python -m pytest -q',
                      'PYTHONPATH=src python -m pytest -q tests/test_marker_report.py tests/test_markers.py tests/test_requirements.py']
            if [p['command'] for p in both] != scopes or any(p['source']!='unifiedExecStartup' for p in both):
                continue
            windows.append({'stage':num,'active_after_request':i,'completion_requests':[i+1,i+2],
                            'observed_receipts':[first['usage'],second['usage']],
                            'completion_after_boundary_ms':[p['end']-boundary['at'] for p in both],
                            'exit':[p['exit'] for p in both], 'second_interval_shell_starts':len(second['starts'])})
    result = {'requests_by_stage':list(map(len,stages)), 'dual_terminal_windows_before_command_filter':all_windows,
              'joint_wait_candidates':windows}
    if path.name == '1-cops':
        first = stages[0]
        def commands(i):
            return [processes[k]['command'] for k in first[i]['starts']]
        discovered = {line for k in first[0]['ends'] for line in processes[k]['output'].splitlines()}
        assert {'docs/markers.rst','tests/test_markers.py'} <= discovered
        assert any('cat docs/markers.rst' in s.split('; ') for s in commands(1))
        assert any('head -30 tests/test_markers.py' in s.split('; ') for s in commands(2))
        assert any('117 90' in processes[k]['output'] for k in stages[1][4]['ends'])
        assert any('nl -ba tests/test_marker_report.py' in processes[k]['command'] for k in stages[1][5]['starts'])
        result['source_subreads'] = dict(names_discovered_in=1,original_read_requests=[2,3],whole_request_credit=0)
        result['reviewed_receipts'] = {str(n+1): [r['usage'] for r in stage] for n,stage in enumerate(stages)}
    if path.name == '1-shell':
        initial = [processes[k]['command'] for k in stages[0][1]['starts']]
        assert any('cat docs/markers.rst' in s.split('; ') for s in initial)
        assert any('head -65 tests/test_markers.py' in s.split('; ') for s in initial)
        result['same_response_stock_doc_and_test_prefix'] = 2
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('submissions',type=Path)
    root = ap.parse_args().submissions
    print(json.dumps({p.name:scan(p) for p in sorted(root.iterdir()) if (p/'events.jsonl').is_file()},indent=2))
