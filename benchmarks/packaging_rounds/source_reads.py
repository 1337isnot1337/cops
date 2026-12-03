"""Replay the two independently named source reads at the original upstream checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tiktoken


def check(checkout, binary):
    def run(argv):
        return subprocess.run(argv,cwd=checkout,capture_output=True,env={k:v for k,v in os.environ.items() if k!='COPS_READ_SESSION'})
    doc, tests = 'docs/markers.rst', 'tests/test_markers.py'
    one, two = run(['cat',doc]),run(['head','-30',tests])
    combined = run([binary,doc,tests,'1','30'])
    assert (one.returncode,two.returncode,combined.returncode) == (0,0,0)
    assert not (one.stderr or two.stderr or combined.stderr) and combined.stdout == one.stdout+two.stdout
    missing = 'file-that-is-absent-in-packaging-reader-control'
    if (checkout/missing).exists():
        raise ValueError('expected absent-file control')
    stop = run([binary,missing,tests,'1','30'])
    assert stop.returncode and stop.stderr and not stop.stdout
    cost = {}
    cmds = ['cat '+doc,'head -30 '+tests,'r '+doc+' '+tests+' 1 30']
    for enc in ('o200k_base','cl100k_base'):
        tokens = tiktoken.get_encoding(enc).encode_ordinary
        cost[enc] = {'command_separate':sum(len(tokens(s)) for s in cmds[:2]),'command_r':len(tokens(cmds[2])),
                     'output_separate':sum(len(tokens(r.stdout.decode())) for r in [one,two]),
                     'output_r':len(tokens(combined.stdout.decode()))}
    return dict(file_bytes=[len(one.stdout),len(two.stdout)],concatenated_bytes=len(combined.stdout),
                successful_exits=[one.returncode,two.returncode,combined.returncode],missing_first_exit=stop.returncode,
                missing_first_later_bytes=len(stop.stdout),tokens=cost)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkout',type=Path)
    p.add_argument('binary',type=Path)
    a=p.parse_args()
    print(json.dumps(check(a.checkout.resolve(),a.binary.resolve()),indent=2))
