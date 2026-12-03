"""Count repeated inputs from actual Codex requests in a fixed 32-shell-call loopback task."""
import argparse
from collections import Counter
import copy
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PIN = '4d8ad4f4e45316210498abcdb9a6a767ada5814d'
ARMS = ('stock', 'frame', 'positional')
PREFIXES = (1, 4, 8, 16, 32)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def guide_and_setup(arm):
    from cops_frame import GUIDE, SETUP, POSITIONAL_GUIDE, POSITIONAL_HELPER
    if arm == 'stock':
        return '', ''
    if arm == 'frame':
        return GUIDE, SETUP
    return POSITIONAL_GUIDE, 'store("x",' + json.dumps(POSITIONAL_HELPER) + ');'


def call_source(regime, arm, path, index, setup):
    cmd = ('wc -l < ' if regime == 'count' else 'head -32 ') + path
    args = compact({'cmd': cmd})
    if arm == 'stock':
        return 'text(await tools.exec_command(' + args + '))'
    return (setup if index == 0 else '') + 'await eval(load("x"))(' + args + ')'


def inside(regime, arm):
    import probe
    files = json.loads(Path('/trusted/files').read_text())
    guide, setup = guide_and_setup(arm)
    probe.PROMPT = 'Inspect this fixed set of 32 tracked source files using the shell.' + (' ' + guide if guide else '')
    schedule = []
    for i, path in enumerate(files):
        action = f'op{i}'
        probe.JS[action] = call_source(regime, arm, path, i, setup)
        schedule.append(action)
    schedule.append('done')
    with ThreadingHTTPServer(('127.0.0.1', 0), probe.Provider) as server:
        server.client, server.schedule, server.requests = 'codex', schedule, []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cmd, env = probe.client_args('codex', f'http://127.0.0.1:{server.server_port}', False)
        try:
            subprocess.run(cmd, check=True, env=env, cwd='/work', capture_output=True, timeout=210)
        finally:
            server.shutdown()
            thread.join()
        if len(server.requests) != len(schedule):
            raise ValueError('unexpected number of provider requests')
        Path('/work/wire.json').write_text(compact(server.requests))


def reference_text(path, regime):
    data = path.read_bytes()
    if regime == 'count':
        return str(data.count(b'\n')) + '\n'
    lines = data.split(b'\n')
    return (b'\n'.join(lines[:32]) + (b'\n' if len(lines) > 32 else b'')).decode()


def normalized_reply(text, arm, expected):
    if arm == 'stock':
        metadata = json.loads(text)
        body = metadata.pop('output')
    else:
        header, body = text.split('\n', 1)
        metadata = json.loads(header)
        if arm == 'positional':
            assert isinstance(metadata, list) and len(metadata) == 4
            metadata = dict(zip(('chunk_id', 'wall_time_seconds', 'exit_code', 'original_token_count'), metadata))
    assert body == expected and metadata.get('exit_code') == 0 and metadata.get('session_id') is None
    metadata['chunk_id'], metadata['wall_time_seconds'] = 'abcdef', 0.001
    if arm == 'stock':
        return compact(dict(metadata, output=body))
    return compact(list(metadata.values()) if arm == 'positional' else metadata) + '\n' + body


def score(root, files, regime, arm):
    import tiktoken
    from score import message_inputs
    enc = tiktoken.get_encoding('o200k_base')
    def tokens(text):
        return len(enc.encode_ordinary(text))

    guide, setup = guide_and_setup(arm)
    references = [reference_text(root / 'work' / file, regime) for file in files]
    sources = [call_source(regime, arm, path, i, setup) for i, path in enumerate(files)]
    cumulative = Counter()
    prefixes = {}
    invariant_hash = hashlib.sha256()
    for j, req in enumerate(json.loads((root / 'work/wire.json').read_text())):
        actual = message_inputs(req)
        normalized = copy.deepcopy(message_inputs(req, stable=True))
        for item in normalized['input']:
            if re.fullmatch(r'ctco_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', item.get('id', '')):
                item['id'] = 'id'
        invariant = copy.deepcopy(normalized)
        counts = Counter()
        replies = set()
        calls = set()
        guides = 0
        for k, item in enumerate(actual['input']):
            standard = normalized['input'][k]
            reference = invariant['input'][k]
            if item['type'] == 'message' and item.get('role') == 'user' and guide:
                for a, b in zip(item['content'], reference['content']):
                    text = a.get('text', '')
                    if guide in text:
                        b['text'] = text.replace(' ' + guide, '')
                        counts['guide'] += tokens(text) - tokens(b['text'])
                        guides += text.count(guide)
            if item['type'] not in ('custom_tool_call', 'custom_tool_call_output'):
                continue
            index = int(item['call_id'].split('_')[-1]) - 1
            if item['type'] == 'custom_tool_call':
                assert item['input'] == sources[index] and index not in calls
                calls.add(index)
                counts['js'] += tokens(item['input'])
                reference['input'] = 'same-shell-call'
                continue
            blocks = item['output']
            assert len(blocks) == 2 and index not in replies
            replies.add(index)
            fixed = normalized_reply(blocks[1]['text'], arm, references[index])
            counts['output'] += tokens(fixed)
            for target in (standard, reference):
                b = target['output'][0]
                b['text'] = re.sub(r'Wall time [\d.]+ seconds', 'Wall time 0.0 seconds', b['text'])
            standard['output'][1]['text'] = fixed
            reference['output'][1]['text'] = 'same-shell-result'
        assert calls == replies == set(range(j)) and guides == bool(guide)
        generated = tokens(sources[j-1]) if j else 0
        cumulative['actual_wire'] += tokens(compact(actual)) + generated
        cumulative['fixed_wire'] += tokens(compact(normalized)) + generated
        cumulative['changing_fields'] += sum(counts.values()) + generated
        invariant_hash.update(compact(invariant).encode() + b'\n')
        if j in PREFIXES:
            prefixes[j] = {**cumulative, 'invariant_sha256': invariant_hash.hexdigest()}
    return prefixes


def capture(release, regime, arm):
    from frame_probe import isolated_command
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in ('home/.codex', 'work', 'trusted'):
            (root / name).mkdir(parents=True)
        pool = subprocess.check_output(['git', '-C', REPO, 'ls-tree', '-r', '--name-only', PIN], text=True).splitlines()
        files = [f for f in pool if re.fullmatch(r'cops[^/]*\.py|native/[^/]+\.(?:c|inc)', f)][:32]
        assert len(files) == 32
        for name in files:
            dest = root / 'work' / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(subprocess.check_output(['git', '-C', REPO, 'show', PIN + ':' + name]))
        (root / 'trusted/files').write_text(compact(files))
        sources = {'frame_chain.py': Path(__file__), 'probe.py': HERE.parent/'dispatcher_cost/probe.py',
                   'envelopes.py': REPO/'tests/test_edit_feedback_clients.py', 'cops_frame.py': REPO/'cops_frame.py'}
        for name, source in sources.items():
            shutil.copyfile(source, root/'trusted'/name)
        cmd = isolated_command(release, root, 'frame_chain.py', regime, arm)
        start = time.monotonic()
        subprocess.run(cmd, check=True, timeout=230)
        elapsed = time.monotonic() - start
        guide, setup = guide_and_setup(arm)
        return {'seconds': round(elapsed, 3), 'guide_sha256': hashlib.sha256(guide.encode()).hexdigest(),
                'setup_sha256': hashlib.sha256(setup.encode()).hexdigest(),
                'prefixes': score(root, files, regime, arm)}


if __name__ == '__main__':
    if sys.argv[1:2] == ['--inside']:
        inside(*sys.argv[2:])
    else:
        sys.path[:0] = [str(REPO), str(HERE.parent/'dispatcher_cost')]
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument('release', type=Path)
        p.add_argument('regime', choices=('count', 'read'))
        p.add_argument('arm', choices=ARMS)
        args = p.parse_args()
        print(json.dumps(capture(args.release, args.regime, args.arm), indent=2))
