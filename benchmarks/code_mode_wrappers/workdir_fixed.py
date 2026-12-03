"""Compare directory-only and fixed-options helpers on identical nondefault requests."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import subprocess

from measure import command
from workdir import digest, rewrite, scan, simulate


def quote(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False)


class Matched:
    def __init__(self, encoders):
        self.encoders = encoders
        self.rows = [defaultdict(list), defaultdict(list)]
        self.blocked = set()
        self.classifier = subprocess.Popen(['node', Path(__file__).with_name('classify.js')],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def close(self):
        self.classifier.stdin.close()
        self.classifier.stdout.close()
        if self.classifier.wait():
            raise RuntimeError('projection classifier failed')

    def observe(self, session, turn, start, end, source, field, fixed):
        self.classifier.stdin.write(quote(source) + '\n')
        self.classifier.stdin.flush()
        shape = json.loads(self.classifier.stdout.readline()).get('shape')
        if not shape:
            return
        args = source[fixed['start']:fixed['end']]
        direct = command(shape, args)
        a, b, directory, _ = field
        offset = direct.index(args) - fixed['start']
        field_setup, field_reuse = rewrite(direct, [(a+offset,b+offset)], 0)
        fixed_args = '{cmd' + ''.join(','+k+':'+quote(v) for k,v in sorted(fixed['flags'].items())) + '}'
        body = 'async cmd=>' + command(shape, fixed_args)
        fixed_reuse = 'await eval(load("e"))('+fixed['cmd']+')'
        fixed_setup = 'store("e",'+quote(body)+');'+fixed_reuse
        baseline = [len(enc.encode_ordinary(direct)) for enc in self.encoders]
        for idx, (identity, setup, reuse) in enumerate([(directory,field_setup,field_reuse),(body,fixed_setup,fixed_reuse)]):
            costs = [[len(enc.encode_ordinary(setup))-raw, raw-len(enc.encode_ordinary(reuse))]
                     for enc, raw in zip(self.encoders, baseline)]
            self.rows[idx][session].append((start,end,turn,baseline,{digest(identity):(costs,1,0,False)}))


def compare(manifest, evidence):
    import tiktoken
    encs = [tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')]
    with closing(Matched(encs)) as matched:
        _, _, conflicts = scan(manifest, encs, default_evidence=evidence, matched=matched)
    blocked = matched.blocked | conflicts
    result = {'cells': sum(map(len,matched.rows[0].values())), 'threads':len(matched.rows[0]), 'encodings':{}}
    for i, enc in enumerate(encs):
        result['encodings'][enc.name] = {k:simulate(rows, blocked, i, second=True)['counts']
                                          for k, rows in zip(('workdir','fixed_options'), matched.rows)}
    return result


if __name__ == '__main__':
    import argparse
    from workdir_default import defaults
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    manifest = parser.parse_args().manifest
    print(json.dumps(compare(manifest, defaults(manifest)[0]),indent=2,sort_keys=True))
