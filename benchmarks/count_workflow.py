"""Preview an offline edit to both COPS search engines. No worker is started."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / 'benchmarks' / 'directory_totals'
EXCERPTS = [
    ('src/cops_reads.py', '1-69'),
    ('src/cops_reads.py', 'text_match'),
    ('native/text.inc', '1-43,210-275,317-320,667-772'),
    ('native/search_reads.inc', '1-145,628-690,836-875'),
    ('tests/test_match_context.py', '1-60,389-436'),
    ('docs/reference.md', '194-209'),
]


def brief():
    return (
        'Use only this checkout, with no external access, installations, other agents, mail, publishing '
        'or commits. Python 3.14, ripgrep 16, Git and a C17 toolchain are available. Leave no scratch. '
        'Change only Python sources under src, C sources under native, the new test module and the guide '
        'requested below. Include a regression that fails by assertion on the original implementation. '
        'Use repository-relative paths. The caller builds and runs your tests alongside the original '
        'test_match_context module and reviews Git changes. Leave verification to the caller. Collect '
        'any missing context together and batch related changes. Use the handoff format described below.'
        '\n\n' + (TASK / 'hints.txt').read_text(encoding='utf-8').rstrip() +
        '\n\n' + (TASK / 'brief.txt').read_text(encoding='utf-8').rstrip()
    ).encode()


def command(arm, runtime=ROOT):
    args = [sys.executable, runtime / 'tools' / 'checked_task.py', '--attempts', '2']
    if arm == 'shell':
        return args + ['--no-context']
    args.extend(['--proposal', '-n5', '-c50000'])
    for path, part in EXCERPTS:
        args.extend(['--excerpt', path, part])
    return args


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('arm', choices=['shell', 'cops'])
    args = parser.parse_args()
    subprocess.run(command(args.arm), cwd=args.fixture, input=brief(), check=True)
