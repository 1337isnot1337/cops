"""Replay focused reads and checks against public COPS files and history.

Run with Python 3.14 on Linux in a full checkout with Git, Bash, sed, cut, jq, rg and gzip.
Charge the command spelling and each output separately. --check skips tokenization.
"""
import argparse
import gzip
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from workflow_tokens import ENCODINGS, ROOT, measure, tokenizers


HERE = ROOT / 'benchmarks/results'
OBS = '../rg_file_lists/observations.jsonl'
FILES = ['scale.jsonl', 'workloads.jsonl', 'json-previews.jsonl', 'quoted-previews.jsonl', 'long-workflows.csv', OBS]
DIGEST = '724df0d01b14f60717299dd9620f5075877d4760115a6aef99437de58d893e1a'
MARK = r"s/^(.{160}).+/\1…/"
VERIFY_LOG = '/home/user/.local/state/cops/output/verify-abcdefgh.log.gz'


def cases():
    data = [(HERE / path).read_bytes() for path in FILES]
    if hashlib.sha256(b'\0'.join(data)).hexdigest() != DIGEST:
        raise ValueError('expected public results from dc96823')
    scale, workloads, first, second, narrow, obs = [s.decode('ascii').splitlines() for s in data]
    # Both JSONL files with >8 rows. Sample the start and latest results in file order.
    shell = 'for f in scale.jsonl workloads.jsonl;do head -3 "$f";tail -5 "$f";done|'
    edges = scale[:3] + scale[-5:] + workloads[:3] + workloads[-5:]
    yield ('edges', 'scale.jsonl:1-3,-5 workloads.jsonl:1-3,-5', edges,
           shell + 'cut -c-160', shell + f"sed -E '{MARK}'")
    # Two short logs with overlapping ends. Reading each once is enough.
    pair = ' {json,quoted}-previews.jsonl'
    yield ('overlap', 'json-previews.jsonl:1-3,-5 quoted-previews.jsonl:1-3,-5', first + second,
           'cut -c-160' + pair, f"sed -E '{MARK}'" + pair)
    # A known interval. Give sed the exact rows. Only -p3 adds range labels.
    yield ('interval', OBS + ':1-3,-3', obs[:3] + obs[-3:],
           f"sed '4,100d' {OBS}|cut -c-160", f"sed -E '4,100d;{MARK}' {OBS}")
    # Control with narrow CSV records. Neither shell nor COPS needs clipping.
    short = 'f=long-workflows.csv;head -3 "$f";tail -5 "$f"'
    yield 'narrow', 'long-workflows.csv:1-3,-5', narrow[:3] + narrow[-5:], short, short


def run(command, encoders, expected=None, cwd=HERE):
    args = shlex.split(command)
    if args[0].isdigit():
        argv = [sys.executable, '-BS', ROOT / 'cops.py', *args]
    else:
        argv = ['bash', '-eo', 'pipefail', '-c', command]
    result = subprocess.run(argv, cwd=cwd, check=True, capture_output=True, timeout=30)
    stdout = result.stdout.decode()
    if result.stderr or (expected is not None and stdout != expected):
        raise ValueError(f'unexpected response to {command}')
    record = dict(command=command, stdout=stdout, stderr='')
    return dict(call=command, **measure([record], encoders)), stdout


def previews(encoders):
    report = {}
    for name, paths, rows, prefix, marked in cases():
        clipped = [s[:160] + ('…' if len(s) > 160 else '') for s in rows]
        methods = {'shell': (prefix, [s[:160] for s in rows]), 'shell_marked': (marked, clipped)}
        methods.update(bare=('114 -b ' + paths, rows), width=('114 -bW160 ' + paths, clipped))
        if name == 'interval':
            for key, flags, body in [('preview', '-p3', rows), ('preview_width', '-p3 -W160', clipped)]:
                labeled = ['@@1-3', *body[:3], '... 4-100', '@@101-103', *body[-3:]]
                methods[key] = (f'114 {flags} {OBS}:1-103', labeled)
        report[name] = {key: run(cmd, encoders, '\n'.join([*expected, '']))[0]
                        for key, (cmd, expected) in methods.items()}
    return report


def definition(rev, name, path, encoders, control=False):
    old, new = rev + '^:' + path, rev + ':' + path
    pair = (name, old, new)
    both = json.loads(run(shlex.join(('529', '-Gr0', *pair)), {}, cwd=ROOT)[1])['definitions']
    diff = json.loads(run(shlex.join(('529', '-Gd', *pair)), {}, cwd=ROOT)[1])
    # Reconstruct the exact new definition from the old lines and absolute hunk positions.
    before, after = [r['source'].split('\n') for r in both]
    out, cursor = [], 0
    for h in diff['hunks']:
        start = h['old_start'] - both[0]['start'] + (not h['deleted'])
        out.extend(before[cursor:start])
        if h['new_start'] != both[1]['start'] + len(out) - (not h['added']):
            raise ValueError('invalid new hunk position')
        cursor = start + len(h['deleted'])
        if before[start:cursor] != h['deleted']:
            raise ValueError('deletions do not match the original')
        out.extend(h['added'])
    if out + before[cursor:] != after or diff.get('more_hunks'):
        raise ValueError('hunks do not reproduce the new definition')
    span = rev + '^..' + rev
    calls = dict(git=('git', 'diff', '-U0', span, '--', path),
                 review=('51', '-U0', '--range', span, '-g', path), diff=('29', '-Gd', *pair))
    if not control:  # The long control's full definitions would spill.
        calls['bodies'] = ('29', '-Gr0', *pair)
    report = {}
    for key, args in calls.items():
        report[key], reply = run(shlex.join(args), encoders, cwd=ROOT)
        if len(reply) > 6000:
            raise ValueError('unexpected preview overflow')
    return report


def inputs(encoders):
    ledger = json.loads((HERE / 'verification-gate.json').read_bytes())
    pooled = f'"cops"\t{ledger["cops_tokens"]}\n"shell"\t{ledger["shell_tokens"]}\n'
    jq = "jq -sr '[.[].attempts[]]|group_by(.arm)[]|[.[0].arm,(map(.total_tokens)|add)]|@tsv' attempts-{auto,count}.json"
    cmd = '118 -sg arm -p attempts -f attempts-count.json attempts-auto.json total_tokens'
    results = {'jq': run(jq, encoders, pooled.replace('"', ''))[0],
               'sums': run(cmd, encoders, pooled)[0]}
    # Give the shell the exact file length for selecting the same first and last records.
    rows = (HERE / 'workloads.jsonl').read_bytes().decode('ascii').splitlines()
    edges = [*rows[:3], '... 8 more', *rows[-3:]]
    sample = '\n'.join([*(s[:160] + ('…' if len(s) > 160 else '') for s in edges), ''])
    results['peek'] = run('119 workloads.jsonl', encoders, sample)[0]
    script = "sed -E '4i... 8 more\n4,11d;" + MARK + "' workloads.jsonl"
    results['sed'] = run(script, encoders, sample)[0]
    # Validate syntax. A quiet shell success needs no reply at all.
    check = 'python3 -m json.tool verification-gate.json'
    results['verbose'], reply = run(check, encoders)
    if json.loads(reply) != ledger:
        raise ValueError('inconsistent ledger')
    results['redirect'] = run(check + ' >/dev/null', encoders, '')[0]
    results['verify'] = run('53 ' + check, encoders, 'ok\n')[0]
    return results


def keyword_windows(encoders):
    # First, middle and last case label in every pinned JSONL ledger of timings.
    report = {}
    for path in FILES[:4]:
        lines = (HERE / path).read_text(encoding='utf-8').splitlines()
        keys = [json.loads(lines[i])['case'] for i in (0, len(lines) // 2, -1)]
        hits = [[i for i, line in enumerate(lines, 1) if key in line] for key in keys]
        page = sorted({rows[0] for rows in hits})
        label = ' '.join(f'{key}={len(rows)}' for key, rows in zip(keys, hits))

        def expected(i, n):
            text = lines[i - 1]
            if n:
                keep = [False] * len(text)
                for term in keys:
                    j = text.find(term)
                    if j >= 0:
                        for k in range(max(0, j - n), min(len(text), j + len(term) + n)):
                            keep[k] = True
                text = ''.join(c if keep[j] else '…' if not j or keep[j - 1] else ''
                               for j, c in enumerate(text))
            return f'{i}:{text}\n'

        args = ','.join(keys) + ' ' + path
        report[path] = {name: run('54 ' + flags + args, encoders, label + '\n'
                                  + ''.join(expected(i, width) for i in page))[0]
                        for name, flags, width in [('rows', '', 0), ('windows', '-W24 ', 24)]}
    return report


def builds(encoders):
    """Find the location and cause of a compiler error buried under warnings."""
    cli = ROOT / 'build/cops'
    results = {}
    for cc in ('gcc', 'g++', 'clang', 'clang++'):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, XDG_STATE_HOME=tmp, LC_ALL='C', GCC_COLORS='', COPS_OUTPUT_DAYS='')
            source = 'demo.cpp' if cc.endswith('++') else 'demo.c'
            (root / source).write_text('int fail_here(void) { return MISSING_CONSTANT; }\n'
                                       + ''.join(f'#warning noisy-{n}\n' for n in range(25)))
            (root / 'Makefile').write_text(f'all:\n\t$(CC) -Wall -pedantic -c {source}\n')
            cmd = ['make', 'CC=' + cc]

            def failed(*args):
                p = subprocess.run([*args, *cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   cwd=root, env=env, timeout=20)
                if p.returncode != 2:
                    raise ValueError(f'{cc} returned {p.returncode}')
                return p.stdout

            raw = failed()
            error = next(row for row in raw.decode().splitlines() if ': error:' in row)
            if 'MISSING_CONSTANT' not in error:
                raise ValueError(error)

            def preview(*options):
                *rows, log = failed(cli, '53', *options).decode().splitlines()
                if gzip.decompress(Path(log).read_bytes()) != raw:
                    raise ValueError(f'{cc} archive mismatch')
                return rows, log

            old, path = preview('-n8')
            new, _ = preview()
            if new != (old if error in old else [old[0], error, *old[1:]]):
                raise ValueError(f'{cc} did not yield the expected diagnostic and tail')

            def step(command, reply):
                return dict(command=command, stdout=reply, stderr='')

            command = ' '.join(cmd)
            first = step('53 ' + command, '\n'.join([*old, VERIFY_LOG, '']))
            steps = [first]
            if error not in old:
                recovered = subprocess.check_output([cli, '19', '-C0', '-n1', path, 'error:'], env=env,
                                                    cwd=root, timeout=20).decode()
                if error not in recovered:
                    raise ValueError(f'{cc} lookup failed to recover the error')
                steps.append(step(f'19 -C0 -n1 {VERIFY_LOG} error:', recovered))
            current = step('53 ' + command, '\n'.join([*new, VERIFY_LOG, '']))
            results[cc] = dict(direct=measure([step(command, raw.decode())], encoders),
                               calls=len(steps), tail=measure([first], encoders), recovered=measure(steps, encoders),
                               current=measure([current], encoders))
    return results


def sampling(encoders):
    """Charge the recovery filename consistently across machines and temporary directories."""
    path = VERIFY_LOG
    cli = [sys.executable, '-BS', ROOT / 'cops.py']

    def cost(command, reply):
        return measure([dict(command=command, stdout=reply, stderr='')], encoders)

    results = {}
    for name, command in [('search', 'rg --no-config total_tokens attempts-auto.json'),
                          ('history', 'git log -30 --format=%s 6e15872'),
                          ('short', 'git rev-parse 6e15872')]:
        args = shlex.split(command)
        raw = subprocess.check_output(args, cwd=HERE, timeout=15)
        full = raw.decode()
        rows = full.splitlines()
        group = dict(raw=cost(command, full))
        views = {}
        for option, n, key, pipe in [('-p', 3, 'pipe', '119'), ('-e1', 1, 'pipe1', '119 -n1 -t1')]:
            gap = len(rows) - 2 * n
            expected = rows if gap <= 0 else [*rows[:n], f'... {gap} more', *rows[-n:]]
            piped = subprocess.check_output([*cli, *pipe.split()], cwd=HERE, input=raw, timeout=15).decode()
            if piped.splitlines() != expected:
                raise ValueError(f'{name}: {pipe} mismatch')
            group[key] = cost(command + '|' + pipe, piped)
            views[option] = expected, gap > 0
        views['-kn6'] = (['...', *rows[-6:]] if len(rows) > 6 else rows), True
        for option, (expected, saved) in views.items():
            with tempfile.TemporaryDirectory() as state:
                env = dict(os.environ, XDG_STATE_HOME=state)
                output = subprocess.check_output([*cli, '53', option, *args], cwd=HERE, env=env, timeout=15)
                lines = output.decode().splitlines()
                if saved:
                    log = Path(lines.pop())
                    if log.parent != Path(state) / 'cops/output' or subprocess.check_output(['gzip', '-dc', log]) != raw:
                        raise ValueError(f'{name}: failed to recover exact output')
                    if option != '-kn6' and len(rows) > 6:
                        reply = subprocess.check_output([*cli, '114', '-b', f'{log}:4'], cwd=HERE, timeout=15).decode()
                        if reply != rows[3] + '\n':
                            raise ValueError(f'{name}: {option} failed to recover line 4')
                        group['one_line'] = cost(f'114 -b {path}:4', reply)
                if lines != ['ok', *expected]:
                    raise ValueError(f'{name}: {option} mismatch')
                if saved:
                    lines.append(path)
                group[option] = cost(f'53 {option} {command}', '\n'.join(lines) + '\n')
        if len(rows) > 6:
            group['reopen'] = cost('gzip -dc ' + path, full)
        results[name] = group
    return results


def selection(encoders):
    # Isolate the original index selection from later edits or local changes.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        path = 'src/cops_brief.py'
        data = subprocess.check_output(['git', 'show', '6e15872:' + path], cwd=ROOT)
        (root / 'src').mkdir()
        (root / path).write_bytes(data)
        for args in (['init', '-q'], ['add', path],
                     ['-c', 'user.name=Replay', '-c', 'user.email=replay@example.invalid', 'commit', '-qm', 'index']):
            subprocess.run(['git', *args], cwd=root, check=True)
        query = ' --excerpt src/cops_brief.py task_context task_context'
        full, body = run('52 --prompt --compact' + query, encoders, cwd=root)
        brief, summary = run('52 --summary' + query, encoders, cwd=root)
        if not (summary.startswith(f'{len(body.encode())} bytes ') and '  clean\n' in summary
                and summary.endswith(' ' + path + '\n') and 'def task_context(' in body):
            raise ValueError('selection mismatch')
        return dict(prompt=full, summary=brief)


def check_costs(report, encoders):
    for encoding in encoders:
        for group, before, after in [('diffs', 'bodies', 'diff'), ('widths', 'bare', 'width'),
                                     ('keywords', 'rows', 'windows')]:
            rows = report[group].values()
            baseline = sum(row[before][encoding]['total'] for row in rows)
            current = sum(row[after][encoding]['total'] for row in rows)
            if current * 100 > baseline * 60:
                raise ValueError(f'{encoding}: {group} saved less than 40% on the fixed sample')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='validate answers without tiktoken')
    parser.add_argument('--builds', action='store_true', help='only run the GCC and Clang check replay (make build/cops)')
    args = parser.parse_args()
    check = args.check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        sys.exit('cache both tiktoken rank files or run with --check')
    if args.builds:
        print(json.dumps(builds(encoders), indent=2))
        return
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_NO_LAZY_FETCH='1',
                      GIT_OPTIONAL_LOCKS='0', COPS_SOURCE_CACHE='0', PYTHONUTF8='1')
    tasks = [('d12c2ad', 'render', 'src/cops_source.py'), ('ec84735', 'review_blobs', 'src/cops_review.py'),
             ('41da3e3', 'compact_prompt', 'src/cops_brief.py'), ('1da63cc', 'bounded', 'src/cops_core.py')]
    diffs = {name: definition(rev, name, path, encoders) for rev, name, path in tasks}
    single = definition('049f5b3', 'task_context', 'src/cops_brief.py', encoders, control=True)
    report = dict(diffs=diffs, single=single, widths=previews(encoders),
                  inputs=inputs(encoders), sampling=sampling(encoders), selection=selection(encoders),
                  keywords=keyword_windows(encoders))
    check_costs(report, encoders)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
