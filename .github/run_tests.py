"""Run unittest files in parallel, a few tests to a process.

python .github/run_tests.py [-j N] [--shard I/N] FILE[:NAME,NAME] ...

FILE is a name or glob in tests/. NAME keeps tests whose ID contains it, like
unittest -k. Files start in the order given, so name the slow ones first. A file
runs once, even when several arguments match it.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'
BATCH = 6
# Import from the same absolute paths as python -m unittest discover -s tests.
PATHS = [str(TESTS), str(ROOT)]
CHILD = f'import sys, unittest; sys.path[:1] = {PATHS!r}; unittest.main(module=None)'


def test_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        else:
            yield test.id()


def batches(specs):
    """Split each file into runs of BATCH tests. Fail if a file cannot load or a filter matches nothing."""
    sys.path[:0] = PATHS
    seen = set()
    for spec in specs:
        pattern, _, names = spec.partition(':')
        files = [path for path in sorted(TESTS.glob(pattern)) if path not in seen]
        loader = unittest.TestLoader()
        if names:
            loader.testNamePatterns = [f'*{name}*' for name in names.split(',')]
        found = False
        for path in files:
            seen.add(path)
            ids = list(test_ids(loader.loadTestsFromName(path.stem)))
            if loader.errors:
                sys.exit('\n'.join(loader.errors))
            found = found or bool(ids)
            yield from (ids[i:i + BATCH] for i in range(0, len(ids), BATCH))
        if not found:
            sys.exit(f'no tests match {spec}')


def run(ids):
    start = time.monotonic()
    child = subprocess.run([sys.executable, '-c', CHILD, *ids], cwd=ROOT, capture_output=True,
                           text=True, encoding='utf-8', errors='replace')
    return ids, child, time.monotonic() - start


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('-j', '--jobs', type=int, default=os.cpu_count())
    parser.add_argument('--shard', default='1/1')
    parser.add_argument('files', nargs='+')
    args = parser.parse_args()
    start = time.monotonic()
    shard, shards = map(int, args.shard.split('/'))
    work = list(batches(args.files))[shard - 1::shards]
    ran = skipped = failed = 0
    with ThreadPoolExecutor(args.jobs) as pool:
        for done in as_completed([pool.submit(run, ids) for ids in work]):
            ids, child, seconds = done.result()
            # A test may print reports of its own. The real one ends stderr.
            report = re.findall(r'^Ran (\d+) tests? in [^\n]*\n\n(?:.*\bskipped=(\d+))?', child.stderr, re.M)
            count, skips = report[-1] if report else (0, 0)
            ran += int(count)
            skipped += int(skips or 0)
            # Python 3.12+ exits 5 when setUpClass skips every test in the batch.
            ok = report and child.returncode in (0, 5)
            failed += not ok
            print(f'{"ok  " if ok else "FAIL"} {seconds:6.1f}s {len(ids)} from {ids[0]}', flush=True)
            if not ok:
                print(f'exit {child.returncode}\n{child.stdout}{child.stderr}', flush=True)
    print(f'{"FAILED" if failed else "OK"}: {ran} tests ({skipped} skipped) in {time.monotonic() - start:.1f}s, '
          f'{len(work)} batches, {args.jobs} at a time')
    return bool(failed or not ran)


if __name__ == '__main__':
    sys.exit(main())
