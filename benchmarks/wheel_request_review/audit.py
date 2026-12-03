"""Count empirically observable continuations after pytest and discovery on saved wheel releases."""

import argparse
import json
from pathlib import Path
import re
import shlex
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from agents import save_json
from warm_workflows import file_sha


def literal_reads(commands):
    paths = []
    for cmd in commands:
        words = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        words.whitespace_split = True
        group = []
        for token in [*words, ';']:
            if token not in (';', '&&'):
                group.append(token)
                continue
            if (
                len(group) < 2
                or group[0] != 'cat'
                or not all(re.fullmatch(r'(?:docs|tests)/[\w./-]+', x) for x in group[1:])
            ):
                return []
            paths.extend(group[1:])
            group = []
    return paths


def inspect(folder):
    events = folder / 'events.jsonl'
    rounds = []
    stage = 0
    started = {}
    buf = None

    def blank():
        return dict(start=[], done=[], spanning=[], edits=0, messages=0, outputs=[])

    for e in map(json.loads, events.open()):
        typ = e.get('method', '')
        p = e.get('params', {})
        item = p.get('item', {})
        kind = item.get('type')
        if typ == 'turn/started':
            stage += 1
            buf = blank()
        if typ == 'item/started' and kind == 'commandExecution':
            cmd = shlex.split(item['command'])[2]
            buf['start'].append(cmd)
            started[item['id']] = len(rounds)
        if typ == 'item/completed' and kind == 'fileChange':
            buf['edits'] += 1
        if typ == 'item/completed' and kind == 'agentMessage':
            buf['messages'] += 1
        if typ == 'item/completed' and kind == 'commandExecution':
            cmd = shlex.split(item['command'])[2]
            buf['done'].append(cmd)
            buf['outputs'].append(item['aggregatedOutput'] or '')
            if started[item['id']] < len(rounds):
                buf['spanning'].append(
                    dict(
                        duration_ms=item['durationMs'],
                        exit=item['exitCode'],
                        pytest=bool(re.search(r'\bpython\s+-m\s+pytest\b', cmd)),
                    )
                )
        if typ == 'thread/tokenUsage/updated':
            usage = p['tokenUsage']['last']
            buf.update(
                request=len(rounds) + 1,
                stage=stage,
                provider_tokens=usage['inputTokens'] + usage['outputTokens'],
            )
            rounds.append(buf)
            buf = blank()
    attempts = json.loads((folder / 'row.json').read_text())['turns']
    assert len(attempts) == 3 and all(
        sum(r['provider_tokens'] for r in rounds if r['stage'] == s) == p['inputTokens'] + p['outputTokens']
        for s, p in enumerate(attempts, 1)
    )
    waits = []
    reads = []
    mixed = 0
    for pos, r in enumerate(rounds):
        sp = [s for s in r['spanning'] if s['pytest']]
        if sp:
            if not r['start'] and not r['edits']:
                waits.append(
                    dict(
                        stage=r['stage'],
                        request=r['request'],
                        provider_tokens=r['provider_tokens'],
                        progress_message=bool(r['messages']),
                        completed=sp,
                    )
                )
            else:
                mixed += 1
        if not pos or r['edits'] or not r['start'] or r['spanning'] or rounds[pos - 1]['stage'] != r['stage']:
            continue
        prev = rounds[pos - 1]
        paths = literal_reads(r['start'])
        if not paths or prev['edits']:
            continue
        lines = '\n'.join(prev['outputs']).splitlines()

        # A basename listing counts only when the parent directory was named in the preceding action.
        def visible(path):
            return any(
                line.strip() in (path, '?? ' + path)
                or (line.strip() == Path(path).name and str(Path(path).parent) in '\n'.join(prev['start']))
                for line in lines
            )

        if all(map(visible, paths)):
            reads.append(
                dict(stage=r['stage'], request=r['request'], provider_tokens=r['provider_tokens'], paths=paths)
            )
    return dict(
        arm=folder.name,
        events_sha256=file_sha(events),
        stages=[
            {
                'stage': s,
                'requests': sum(r['stage'] == s for r in rounds),
                'provider_tokens': sum(r['provider_tokens'] for r in rounds if r['stage'] == s),
            }
            for s in range(1, 4)
        ],
        completion_only=waits,
        mixed_completion_intervals=mixed,
        discovery_then_only_literal_reads=reads,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('ordinary', 'prior', 'mock', 'fixture_checks', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    a = p.parse_args()
    groups = {}
    for label, folder in [('ordinary', a.ordinary), ('prior', a.prior)]:
        groups[label] = [inspect(d) for d in sorted((folder / 'submissions').iterdir())]
    save_json(
        a.out,
        dict(
            cohorts=groups,
            real_client_offline=json.loads(a.mock.read_text()),
            fixture_controls=json.loads(a.fixture_checks.read_text()),
        ),
    )


if __name__ == '__main__':
    main()
