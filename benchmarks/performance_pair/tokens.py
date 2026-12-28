"""Price commands and reversible replies over pinned source trees. No model or network."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from context_pair import REV, run
from context_output_replay import emitted_blocks
from performance_pair import benchmark_env
sys.path.pop(0)
from workflows import encoding

PROJECTS = {
    'cops': (REV, 'src tests native',
             'return|TODO|raise|pytest|import|cache|self.assertEqual|json|def |error|args|main'),
    'click': ('fd183b2ced1cb5857784fe7fb22f4982f671f098', 'src tests',
             'Command|Context|Group|param|click.pass_context|envvar|callback|click.echo|invoke|assert|raise|def '),
    'wheel': ('7855525de4093257e7bfb434877265e227356566', 'src tests',
             'def |wheel|path|zipfile|build|dist_info|assert|expected|metadata|return|main|import'),
    'dotenv': ('d6c0b9638349a7dd605d60ee555ff60421c1a594', 'src tests',
             'as_bool|as_int|as_list|__all__|get_key|cli|click|KEY|dotenv|Key not found|default|value'),
    'packaging': ('d8e3b31b734926ebbcaff654279f6855a73e052f', 'src tests',
             'def |wheel|name|version|tag|marker|Requirement|Error|return|assert|path|Python'),
    'fmt': ('40626af88bd7df9a5fb80be7b25ac85b122d6c21', 'include src test',
             'format|ASSERT|throw|TEST|return|std::|constexpr|using |CHECK|error|arg|struct '),
    'yaml': ('f7320141120f720aecc4c32be25586e7da9eb978', 'include src test',
             'operator|Node|Error|TEST|throw|std::|struct |return|const |Scalar|yaml|Emitter'),
}
MODES = ('--files', '-l', '-c', '--files-without-match', '--count-matches', '-n', '-n -C2')


@contextmanager
def snapshot(repo, revision, dirs):
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as archive:
        subprocess.run(['git', '-C', repo, 'archive', revision, *dirs], stdout=archive, check=True)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as files:
            files.extractall(tmp, filter='data')
        yield Path(tmp)


def tokens(data):
    return len(encoding().encode_ordinary(data.decode(errors='replace')))


def formatter(root):
    subprocess.run(['make', '-q', 'build/cops-context'], cwd=root, check=True)
    return root / 'build/cops-context'


def search(tree, binaries, dirs, words, *, modes=MODES):
    env = benchmark_env(tree)
    env.pop('RIPGREP_CONFIG_PATH', None)
    env['LC_ALL'] = 'C'
    for mode in modes:
        for term in ([None] if mode == '--files' else words.split('|')):
            if mode == 'single':
                # Pick the file with the most matching lines. Break ties by path.
                lookup = ['rg', '-Hc', '--sort', 'path', '-F', term, *dirs]
                rc, counts, err = run(lookup, tree, env)
                if rc not in (0, 1) or err:
                    raise ValueError((lookup, rc, err))
                if rc == 1:
                    continue
                pairs = (line.rsplit(':', 1) for line in counts.decode().splitlines())
                _, path = max((int(n), path) for path, n in pairs)
                args = ['-n', '-F', term, path]
            else:
                args = ['--sort', 'path', *mode.split(), *(['-F', term] if term else []), *dirs]
            status, raw, err = run(['rg', *args], tree, env)
            if status not in (0, 1) or err:
                raise ValueError((args, status, err))
            command = shlex.join(['g', *args])
            row = dict(mode=mode, command=command, status=status, sha256=sha256(raw).hexdigest(),
                       raw=tokens(shlex.join(['rg', *args]).encode()) + tokens(raw))
            for name, binary in binaries.items():
                rc, packed, errors = run([binary, *args], tree, env)
                if (rc, errors) != (status, err):
                    raise ValueError(f'{name} changed status or stderr for {command}')
                for decoder in dict.fromkeys((binary, binaries['after'])):
                    if run([decoder, '--unpack'], tree, env, packed) != (0, raw, b''):
                        raise ValueError(f'{decoder} cannot restore {name} output for {command}')
                start = consumed = 0
                for source, frame in emitted_blocks(packed):
                    start = raw.find(source, start)
                    consumed = packed.find(frame, consumed)
                    if min(start, consumed) < 0:
                        raise ValueError(f'{name} frame disagrees with source for {command}')
                    start += len(source)
                    consumed += len(frame)
                row[name] = tokens(command.encode()) + tokens(packed)
            yield row


def total(rows):
    delta = [r['after'] - r['before'] for r in rows]
    return dict(calls=len(rows), shorter=sum(d < 0 for d in delta), same=delta.count(0),
                longer=sum(d > 0 for d in delta), **{k: sum(r[k] for r in rows) for k in ('raw', 'before', 'after')})


def long_listings(tree, binaries):
    """Use the exact same ls bytes for both filters, including . and .. metadata."""
    env = benchmark_env(tree)
    env.update(LC_ALL='C', TZ='UTC')
    env.pop('TIME_STYLE', None)
    for directory in (tree, *sorted(p for p in tree.rglob('*') if p.is_dir() and not p.is_symlink())):
        raw = subprocess.check_output(['ls', '-la'], cwd=directory, env=env)
        row = dict(raw=tokens(raw))
        for name, binary in binaries.items():
            packed = subprocess.check_output([binary, '--ls'], input=raw)
            for decoder in dict.fromkeys((binary, binaries['after'])):
                if subprocess.check_output([decoder, '--unpack'], input=packed) != raw:
                    raise ValueError(f'{decoder} cannot restore {name} listing')
            row[name] = tokens(packed)
        yield row


def diagnostics(binaries):
    """Two compiler diagnostics and two synthetic streams. Use seekable input to avoid pipe timing."""
    with tempfile.TemporaryDirectory() as tmp:
        program = b''.join(b'#include "project.h"\nint a%d;\n' % i for i in range(80))
        streams = []
        for kind, text in [('compiler', 'move this call to the new context-aware implementation before the next release'),
                           ('short_compiler', 'use api_v2()')]:
            (Path(tmp) / 'project.h').write_text(f'#warning "deprecated API: {text}"\n')
            cc = subprocess.run(['cc', '-fsyntax-only', '-fno-diagnostics-show-caret', '-x', 'c', '-'],
                                cwd=tmp, input=program, capture_output=True, check=True)
            if cc.stderr.count(b'deprecated API') != 80:
                raise ValueError('expected 80 GCC warnings')
            streams.append((kind, cc.stderr))
    result = {}
    for kind, raw in [*streams, ('waiting', b'waiting for a build slot\n' * 500),
                      ('distinct', b''.join(b'compiled unit %d\n' % i for i in range(500)))]:
        row = dict(sha256=sha256(raw).hexdigest(), raw=tokens(raw))
        with tempfile.TemporaryFile() as stream:
            stream.write(raw)
            for name, binary in binaries.items():
                stream.seek(0)
                packed = subprocess.check_output([binary, '--blocks'], stdin=stream)
                for decoder in dict.fromkeys((binary, binaries['after'])):
                    if subprocess.check_output([decoder, '--unpack'], input=packed) != raw:
                        raise ValueError(f'cannot recover {kind} from {name}')
                row[name] = tokens(b'g --blocks') + tokens(packed)
        result[kind] = row
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--fixtures', type=Path, help='optional directory of six other Git repositories')
    parser.add_argument('--rows', type=Path)
    parser.add_argument('--single', action='store_true', help='also search one high-hit file per term')
    parser.add_argument('--ls', action='store_true', help='also compare long listings in every directory')
    args = parser.parse_args()
    binaries = {k: formatter(getattr(args, k).resolve()) for k in ('before', 'after')}
    rows, listings = [], []
    modes = (*MODES, 'single') if args.single else MODES
    for project, (revision, dirs, words) in PROJECTS.items():
        if project != 'cops' and not args.fixtures:
            continue
        repo = args.repo if project == 'cops' else args.fixtures / project
        with snapshot(repo, revision, dirs.split()) as tree:
            rows.extend(dict(project=project, **r) for r in search(tree, binaries, dirs.split(), words, modes=modes))
            if args.ls:
                listings.extend(long_listings(tree, binaries))
    if args.rows:
        args.rows.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    print(json.dumps(dict(tiktoken=version('tiktoken'),
                          rg=subprocess.check_output(['rg', '--version'], text=True).splitlines()[0],
                          cc=subprocess.check_output(['cc', '--version'], text=True).splitlines()[0],
                          binaries={k: sha256(b.read_bytes()).hexdigest() for k, b in binaries.items()},
                          diagnostics=diagnostics(binaries),
                          **(dict(long_listings=total(listings)) if args.ls else {}),
                          modes={m: total([r for r in rows if r['mode'] == m]) for m in modes},
                          projects={p: total([r for r in rows if r['project'] == p and r['mode'] in MODES[:5]])
                                    for p in PROJECTS if args.fixtures or p == 'cops'},
                          listings=total([r for r in rows if r['mode'] in MODES[:5]]),
                          numbered=total([r for r in rows if r['mode'] in MODES[5:]])), indent=2))


if __name__ == '__main__':
    main()
