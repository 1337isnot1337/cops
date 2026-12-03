"""Reproduce the two synthetic o200k_base grids against the original and candidate guards."""
import argparse
from collections import Counter
import itertools
import json
from pathlib import Path
import subprocess
import tempfile

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
REV = 'be5d00e279e9ef6704a1228a7676dfd26d263e2d'
MARKER = b'@BREAK@\n'
GRIDS = {
    'development': (
        ['src/module.py', 'src/long-module-name.py', 'foo/'+'a'*64, '_'*64+'/x.py',
         '-'*64, '='*30, '/'*32, ' '*35, '0'*30, 'aaaaaaaa', '.'*40,
         'fixtures/deeply/nested/source.py', '::'*20, 'abc'*20, 'a/'*32,
         'src/'+'a_b_'*8, ''],
        [1, 70, 1000, 7654321], [2, 3, 4, 8, 16], ['x', ' def code():', '']),
    'holdout': (
        ['pkg/v2/io_handler.go', 'lib/project_x/link.c', 'web/components/DirectoryIndex.tsx',
         'docs/_generated/'+'_'*45+'.rst', 'manifest/'+'7'*50, '/'*56, '─'*30, ' '*90,
         '@'*45, 'x'*23+'.txt', '|.'*32, 'fixtures/sample.json', 'data/'+'the_'*18,
         'a'*8+'/'+'b'*20, '....', '-', ''],
        [13, 260, 20300, 89349506], [2, 3, 5, 9, 20], ['    value = 17', '# section', 'fn sample() {}']),
}


def cases(grid):
    paths, starts, spans, bodies = grid
    for path, start, span, hits, body in itertools.product(paths, starts, spans, ('all', 'first', 'even'), bodies):
        rows = []
        for n in range(start, start + span):
            match = hits == 'all' or (n == start if hits == 'first' else n % 2 == 0)
            sep = ':' if match else '-'
            rows.append(f'{path + sep if path else ""}{n}{sep}{body}\n')
        yield ''.join(rows).encode()


def measure(binary, grid, enc):
    samples = list(cases(grid))
    source = MARKER.join(samples)
    packed = subprocess.check_output([binary, '--pack'], input=source)
    assert subprocess.check_output([binary, '--unpack'], input=packed) == source
    result = Counter()
    for before, after in zip(samples, packed.split(MARKER), strict=True):
        saving = len(enc.encode_ordinary(before.decode())) - len(enc.encode_ordinary(after.decode()))
        result['cases'] += 1
        result['expansions'] += saving < 0
        result['total_saving'] += saving
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cc', default='cc')
    args = ap.parse_args()
    enc = tiktoken.get_encoding('o200k_base')
    code = subprocess.check_output(['git', 'show', REV+':native/context_output.c'], cwd=ROOT, text=True)
    gate = 'bool packed = prefixes >= (size_t)len + 2 + first->path + 8;'
    assert code.count(gate) == 1
    discount = """size_t repeated = 0;
    for (size_t i = 2; i < first->path; ++i)
        if (first->data[i] == first->data[i-1] && first->data[i] == first->data[i-2]) ++repeated;
    if (g->size <= 2) prefixes -= repeated * (g->size - 1);
    """
    with tempfile.TemporaryDirectory() as tmp:
        result = {}
        src, binary = Path(tmp)/'source.c', Path(tmp)/'context'
        for name, text in [('original', code), ('candidate', code.replace(gate, discount+gate))]:
            src.write_text(text)
            subprocess.run([args.cc, '-std=c17', '-O2', src, '-o', binary], check=True)
            result[name] = {k: measure(binary, grid, enc) for k, grid in GRIDS.items()}
        print(json.dumps(result, indent=2))
