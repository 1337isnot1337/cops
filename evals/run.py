#!/usr/bin/env python3
"""Run the cops agent evals with Claude Code. See README.md."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
import tomllib
import uuid

HERE = Path(__file__).resolve().parent
AGENT = 'claude.5d1e9a40'
SPLITS = ('train', 'held-out')


def load(names):
    cases = []
    for path in sorted((HERE / 'cases').glob('*.toml')):
        case = tomllib.loads(path.read_text())
        case['name'] = path.stem
        if case['split'] not in SPLITS:
            raise SystemExit(f'{path}: split must be train or held-out')
        if not names or path.stem in names or case['split'] in names:
            cases.append(case)
    return cases


def fill(value, words):
    """Replace {project}, {agent} and {root} throughout a case."""
    if isinstance(value, str):
        for key, word in words.items():
            value = value.replace('{' + key + '}', word)
        return value
    if isinstance(value, dict):
        return {fill(key, words): fill(item, words) for key, item in value.items()}
    return [fill(item, words) for item in value] if isinstance(value, list) else value


def prepare(case, root, args):
    project, box = root / 'shop', root / 'box'
    session = str(uuid.uuid4())
    case = fill(case, {'project': str(project), 'agent': AGENT, 'root': str(root)})
    for name, text in case.get('files', {}).items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (project / 'CLAUDE.md').write_text(args.rules.read_text())
    if args.skills:
        shutil.copytree(args.skills, project / '.claude/skills')
    for folder in ('bin', 'real'):
        (box / folder).mkdir(parents=True)
    listing = subprocess.check_output([args.cops / 'build/cops', 'id'], text=True, env={'PATH': '/usr/bin:/bin'})
    ids = [int(line.split()[0]) for line in listing.splitlines() if line.split()[0].isdigit()]
    names = {str(n + offset): '/opt/cops/build/cops' for n in ids for offset in (0, 500)}
    names.update({'cops': '/opt/cops/build/cops', 'c': '/opt/cops/build/cops', 'mail-work': '/opt/evals/mail-work'})
    for name, target in names.items():
        (box / 'bin' / name).symlink_to('/opt/evals/meter')
        (box / 'real' / name).symlink_to(target)
    mail = case.setdefault('mail', {})
    url = 'http://127.0.0.1:8765/mcp/'
    bound = mail.get('bound', True)
    plan = {'cwd': str(project), 'project': str(project), 'agent': AGENT, 'session': session, 'mail': mail,
            'env': case.get('env', {}), 'setup': case.get('setup'),
            'binding': {'url': url, 'project': str(project), 'agent': AGENT} if bound else None}
    (box / 'case.json').write_text(json.dumps(plan))
    (box / 'passwd').write_text(f'dev:x:{os.getuid()}:{os.getgid()}::/home/dev:/bin/bash\n')
    return case, project, box, session


def boxed(root, box, cops):
    command = ['bwrap', '--unshare-all', '--die-with-parent', '--new-session', '--ro-bind', '/usr', '/usr',
               '--tmpfs', '/usr/local', '--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--dir', '/home/dev',
               '--ro-bind', str(box / 'passwd'), '/etc/passwd', '--ro-bind', '/etc/ld.so.cache', '/etc/ld.so.cache']
    for name in ('bin', 'sbin', 'lib', 'lib64'):
        source = Path('/') / name
        if source.is_symlink():
            command += ['--symlink', os.readlink(source), str(source)]
        elif source.is_dir():
            command += ['--ro-bind', str(source), str(source)]
    command += ['--bind', str(root), str(root), '--tmpfs', str(box), '--bind', str(box), '/box',
                '--ro-bind', str(HERE), '/opt/evals', '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin']
    for name in ('build/cops', 'build/mail_transport.so', 'build/hash.so', 'cops.py', 'src'):
        if (cops / name).exists():
            command += ['--ro-bind', str(cops / name), '/opt/cops/' + name]
    return [*command, '--', '/usr/bin/python3', '-B', '/opt/evals/box.py']


def ask_state(box):
    with socket.socket(socket.AF_UNIX) as client:
        client.connect(str(box / 'socket'))
        client.sendall(b'{"state": true}\n')
        return json.loads(client.makefile().readline())


def claude(case, project, box, session, args):
    # The host process keeps your normal login. It loads this project's CLAUDE.md and skills, and no user
    # settings, hooks, MCP servers, plugins or memories. Bash is the only tool, and `shell` boxes it.
    env = {key: os.environ[key] for key in ('HOME', 'USER') if key in os.environ}
    env.update(PATH=f'{Path(shutil.which("claude")).parent}:/usr/bin:/bin', LANG='C.UTF-8', TERM='dumb',
               CLAUDE_CODE_SHELL_PREFIX=str(HERE / 'shell'), COPS_EVAL_SOCKET=str(box / 'socket'),
               CLAUDE_CODE_DISABLE_AUTO_MEMORY='1', DISABLE_AUTOUPDATER='1')
    command = ['claude', '-p', case['prompt'], '--model', args.model, '--effort', args.effort, '--session-id', session,
               '--setting-sources', 'project', '--strict-mcp-config', '--tools', 'Bash',
               '--permission-mode', 'bypassPermissions', '--no-session-persistence',
               '--output-format', 'stream-json', '--verbose']
    if args.skills:
        command[command.index('Bash')] = 'Bash,Skill'
    else:
        command.append('--disable-slash-commands')
    if args.system:
        command += ['--append-system-prompt', args.system.read_text()]
    result = subprocess.run(command, cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=args.timeout)
    rows = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
    final = next((row for row in reversed(rows) if row['type'] == 'result'), None)
    if not final or final.get('is_error'):
        raise RuntimeError((final or {}).get('result') or result.stderr[-500:] or 'claude printed no result')
    start = next(row for row in rows if row.get('subtype') == 'init')
    if start['mcp_servers'] or set(start['tools']) - {'Bash', 'Skill'}:
        raise RuntimeError('claude loaded tools or MCP servers from outside the eval')
    return rows, final


def failed(call, expect):
    """cops refused or could not finish. A reservation conflict is an answer, and mail-work is only a fixture."""
    if call['exit'] == 0 or call['argv'][0] == 'mail-work' or not re.search('(?m)^(usage: )?cops', call['error']):
        return False
    # The cases with a status measure this mistake. Counting it everywhere would hide what the others measure.
    return expect.get('status') or call['argv'][1:2] != ['mail-work']


def grade(case, project, state, calls, answer):
    expect, misses = case['expect'], []
    # Count Bash commands rather than cops calls. Each one costs the agent a turn.
    failures = {call['command'] for call in calls if failed(call, expect)}
    if len(failures) > expect.get('failed_commands', 0):
        misses.append(f'{len(failures)} failed commands')
    for row in expect.get('file', []):
        path = project / row['path']
        if not re.search(row['has'], path.read_text() if path.is_file() else ''):
            misses.append(f'{row["path"]} content')
    for row in expect.get('sent', []):
        found = [m for m in state['sent'] if m['to'] == [row['to']] and re.search(row['body'], m['body_md'])]
        if len(found) != row.get('count', 1):
            misses.append(f'{len(found)} messages to {row["to"]}')
    tasks = [task for _, task in state['tasks']]
    if expect.get('status') and not (len(tasks) > 1 and tasks[0] and not tasks[-1]):
        misses.append('status not posted and cleared')
    reserved = [row[2] for row in state['requests'] if row[1] == 'reserved']
    for path in expect.get('reserved', []):
        if path not in reserved:
            misses.append(f'{path} not reserved')
    if expect.get('nothing_reserved') and reserved:
        misses.append(f'reserved {reserved[0]}')
    if any(row[0] != AGENT for row in state['requests']):
        misses.append('used another agent identity')
    if not re.search(expect.get('answer', ''), answer):
        misses.append('answer')
    return misses, len(failures)


def attempt(job):
    case, number, args = job
    root = Path(tempfile.mkdtemp(prefix='cops-eval-'))
    row = {'case': case['name'], 'split': case['split'], 'run': number}
    started = time.monotonic()
    server = None
    try:
        case, project, box, session = prepare(case, root, args)
        log = open(root / 'box.log', 'w')
        server = subprocess.Popen(boxed(root, box, args.cops), stdout=subprocess.PIPE, stderr=log, text=True)
        if server.stdout.readline() != 'ready\n':
            raise RuntimeError('box did not start: ' + (root / 'box.log').read_text()[-500:])
        rows, final = claude(case, project, box, session, args)
        path = box / 'calls.jsonl'
        calls = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        state = ask_state(box)
        misses, failures = grade(case, project, state, calls, final['result'])
        uses = [block['input'].get('command', '') for r in rows if r['type'] == 'assistant'
                for block in r['message']['content'] if block['type'] == 'tool_use']
        row.update(passed=not misses, misses=misses, failed_commands=failures, tool_calls=len(uses),
                   output_tokens=final['usage']['output_tokens'], cost_usd=round(final['total_cost_usd'], 4))
        if args.keep:
            detail = {**row, 'commands': uses, 'calls': calls, 'state': state, 'answer': final['result']}
            args.keep.mkdir(parents=True, exist_ok=True)
            (args.keep / f'{row["case"]}-{number}.json').write_text(json.dumps(detail, indent=1))
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        row.update(error=str(error)[:300])
    finally:
        if server:
            server.kill()
            server.wait()
        shutil.rmtree(root)
    row['seconds'] = round(time.monotonic() - started, 1)
    print(json.dumps(row), flush=True)
    return row


def report(rows):
    print()
    for split in SPLITS:
        group = [row for row in rows if row['split'] == split and 'error' not in row]
        for name in sorted({row['case'] for row in group}):
            runs = [row for row in group if row['case'] == name]
            misses = sorted({miss for row in runs for miss in row['misses']})
            print(f'{split:9} {name:22} {sum(row["passed"] for row in runs)}/{len(runs)}'
                  f'  failed commands {sum(row["failed_commands"] for row in runs) / len(runs):.1f}'
                  f'  tool calls {sum(row["tool_calls"] for row in runs) / len(runs):.1f}  {"; ".join(misses)}')
        if group:
            print(f'{split} score {sum(row["passed"] for row in group)}/{len(group)}\n')
    errors = sum('error' in row for row in rows)
    if errors:
        print(f'{errors} runs did not finish and are not scored')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases', nargs='*', help='case names, "train" or "held-out" (default: all)')
    parser.add_argument('--cops', type=Path, default=HERE.parent, help='built checkout to test (default: this one)')
    parser.add_argument('--rules', type=Path, default=HERE / 'rules.md', help='CLAUDE.md for the project')
    parser.add_argument('--system', type=Path, help='text to append to the system prompt')
    parser.add_argument('--skills', type=Path, help='folder of skills to offer')
    parser.add_argument('--model', default='claude-opus-5-6')
    parser.add_argument('--effort', default='medium')
    parser.add_argument('-n', '--runs', type=int, default=3, help='runs per case (default: 3)')
    parser.add_argument('-j', '--jobs', type=int, default=3, help='Claude sessions at once (default: 3)')
    parser.add_argument('--timeout', type=float, default=300, help='seconds per run')
    parser.add_argument('--save', type=Path, help='write one JSON line per run')
    parser.add_argument('--keep', type=Path, help='write commands, mailbox state and answers to this folder')
    args = parser.parse_args()
    args.cops = args.cops.resolve()
    if not (args.cops / 'build/mail_transport.so').is_file():
        parser.error('build cops with mail support first: make')
    cases = load(args.cases)
    if not cases:
        parser.error('no such case')
    jobs = [(case, number, args) for number in range(1, args.runs + 1) for case in cases]
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(attempt, jobs))
    if args.save:
        args.save.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    report(rows)


if __name__ == '__main__':
    main()
