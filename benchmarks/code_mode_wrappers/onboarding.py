"""Compare two shell guides on a fixed real-client trajectory using an isolated loopback provider."""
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

import frame_chain as chain
from onboarding_recipes import guide_and_setup

HERE = Path(__file__).resolve().parent
PROMPT = 'Inspect this fixed set of 32 tracked source files using the shell.'


def actions(files, regime, mode, version, placement):
    guide, setup = guide_and_setup(mode, version)
    code = [chain.call_source(regime, mode, path, i, setup) for i, path in enumerate(files)]
    if placement == 'cold':
        cmd = '9' if mode == 'frame' else '9 p'
        code.insert(0, 'text((await tools.exec_command({cmd:' + json.dumps(cmd) + '})).output)')
    return guide, code


def inside(regime, mode, version, placement):
    import probe
    files = json.loads(Path('/trusted/files').read_text())
    guide, code = actions(files, regime, mode, version, placement)
    probe.PROMPT = PROMPT + (' ' + guide if placement == 'enrolled' else '')
    schedule = [f'op{i}' for i in range(len(code))]
    probe.JS.update(zip(schedule, code))
    with ThreadingHTTPServer(('127.0.0.1', 0), probe.Provider) as server:
        server.client, server.schedule, server.requests = 'codex', schedule + ['done'], []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cmd, env = probe.client_args('codex', f'http://127.0.0.1:{server.server_port}', False)
        try:
            subprocess.run(cmd, env=env, cwd='/work', capture_output=True, timeout=220, check=True)
        finally:
            server.shutdown()
            thread.join()
        assert len(server.requests) == len(server.schedule)
        Path('/work/wire.json').write_text(chain.compact(server.requests))


def score(root, files, regime, mode, version, placement):
    import tiktoken
    from score import message_inputs

    guide, code = actions(files, regime, mode, version, placement)
    requests = json.loads((root / 'work/wire.json').read_text())
    matches = [chain.reference_text(root / 'work' / path, regime) for path in files]
    offset = int(placement == 'cold')
    result = {}
    for name in ('o200k_base', 'cl100k_base'):
        encode = tiktoken.get_encoding(name).encode_ordinary
        cumulative = Counter()
        invariant_hash = hashlib.sha256()
        prefixes = {}
        for j, req in enumerate(requests):
            actual = message_inputs(req)
            normalized = copy.deepcopy(message_inputs(req, stable=True))
            for item in normalized['input']:
                if re.fullmatch(r'ctco_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', item.get('id', '')):
                    item['id'] = 'id'
            invariant = copy.deepcopy(normalized)
            calls, replies, guides = set(), set(), 0
            for item, standard, reference in zip(actual['input'], normalized['input'], invariant['input']):
                if item['type'] == 'message' and item.get('role') == 'user':
                    for value, ref in zip(item['content'], reference['content']):
                        text = value.get('text', '')
                        if guide in text:
                            ref['text'] = text.replace(' ' + guide, '')
                            guides += 1
                if item['type'] not in ('custom_tool_call', 'custom_tool_call_output'):
                    continue
                index = int(item['call_id'].split('_')[-1]) - 1
                if item['type'] == 'custom_tool_call':
                    assert item['input'] == code[index] and index not in calls
                    calls.add(index)
                    reference['input'] = 'same-call'
                    continue
                blocks = item['output']
                assert len(blocks) == 2 and blocks[0]['text'].startswith('Script completed') and index not in replies
                replies.add(index)
                for target in (standard, reference):
                    outer = target['output'][0]
                    outer['text'] = re.sub(r'Wall time [\d.]+ seconds', 'Wall time 0.0 seconds', outer['text'])
                body = blocks[1]['text']
                if offset and index == 0:
                    assert body == guide + '\n'
                    guides += 1
                    fixed = body
                else:
                    fixed = chain.normalized_reply(body, mode, matches[index - offset])
                standard['output'][1]['text'] = fixed
                reference['output'][1]['text'] = 'same-result'
            assert calls == replies == set(range(j))
            assert guides == (j > 0 if offset else True)
            generated = len(encode(code[j - 1])) if j else 0
            cumulative['actual'] += len(encode(chain.compact(actual))) + generated
            cumulative['fixed'] += len(encode(chain.compact(normalized))) + generated
            invariant_hash.update(chain.compact(invariant).encode() + b'\n')
            if j - offset in chain.PREFIXES:
                prefixes[str(j - offset)] = {**cumulative, 'hash': invariant_hash.hexdigest()}
        result[name] = dict(prefixes=prefixes, steps=len(requests), guide=len(encode(guide)),
                            setup_first=len(encode(code[offset])))
    return result


def capture(release, regime, mode, version, placement):
    from frame_probe import isolated_command

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in ('home/.codex', 'work', 'trusted'):
            (root / name).mkdir(parents=True)
        tracked = subprocess.check_output(['git', '-C', chain.REPO, 'ls-tree', '-r', '--name-only', chain.PIN], text=True)
        files = [path for path in tracked.splitlines() if re.fullmatch(r'cops[^/]*\.py|native/[^/]+\.(?:c|inc)', path)][:32]
        assert len(files) == 32
        for path in files:
            destination = root / 'work' / path
            destination.parent.mkdir(exist_ok=True)
            destination.write_bytes(subprocess.check_output(['git', '-C', chain.REPO, 'show', chain.PIN + ':' + path]))
        trusted = root / 'trusted'
        (trusted / 'files').write_text(chain.compact(files))
        common = {'probe.py': HERE.parent / 'dispatcher_cost/probe.py',
                  'envelopes.py': chain.REPO / 'tests/test_edit_feedback_clients.py'}
        for filename, source in common.items():
            shutil.copyfile(source, trusted / filename)
        for filename in ('onboarding.py', 'onboarding_recipes.py', 'frame_chain.py'):
            shutil.copyfile(HERE / filename, trusted / filename)
        # Only the returned trusted tip varies in the cold control. The sandbox's
        # Code Mode function source always comes from the fixed provider schedule.
        for case in ('frame', 'positional'):
            (trusted / case).write_text(guide_and_setup(case, version)[0] + '\n')
        lookup = trusted / '9'
        lookup.write_text('#!/bin/sh\ncase "$#" in\n0) exec cat /trusted/frame;;\n'
                          '1) [ "$1" = p ] && exec cat /trusted/positional;;\nesac\nexit 2\n')
        lookup.chmod(0o755)
        cmd = isolated_command(release, root, 'onboarding.py', regime, mode, version, placement)
        start = time.monotonic()
        subprocess.run(cmd, check=True, timeout=240)
        elapsed = time.monotonic() - start
        return dict(wall_s=round(elapsed, 3), data=score(root, files, regime, mode, version, placement))


def compare(original, compact):
    result = {}
    for encoding, first in original['data'].items():
        second = compact['data'][encoding]
        assert first['steps'] == second['steps']
        a, b = first['prefixes'], second['prefixes']
        assert set(a) == set(b) and all(a[k]['hash'] == b[k]['hash'] for k in a)
        result[encoding] = {
            'requests': first['steps'],
            'per_prefix_saved': {k: a[k]['fixed'] - b[k]['fixed'] for k in a},
            'normalized_totals': [a['32']['fixed'], b['32']['fixed']],
            'raw_totals': [a['32']['actual'], b['32']['actual']],
            'invariant_sha256': a['32']['hash'],
        }
    return result


if __name__ == '__main__':
    if sys.argv[1:2] == ['--inside']:
        inside(*sys.argv[2:])
    elif sys.argv[1:2] == ['--compare']:
        if len(sys.argv) != 4:
            raise SystemExit('usage: onboarding.py --compare ORIGINAL.json COMPACT.json')
        data = compare(*(json.loads(Path(name).read_text()) for name in sys.argv[2:]))
        print(json.dumps(data, indent=2))
    else:
        sys.path.insert(0, str(HERE.parent / 'dispatcher_cost'))
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('release', type=Path)
        parser.add_argument('regime', choices=('count', 'read'))
        parser.add_argument('mode', choices=('frame', 'positional'))
        parser.add_argument('version', choices=('original', 'compact'))
        parser.add_argument('placement', choices=('enrolled', 'cold'))
        args = parser.parse_args()
        print(json.dumps(capture(args.release, args.regime, args.mode, args.version, args.placement), indent=2))
