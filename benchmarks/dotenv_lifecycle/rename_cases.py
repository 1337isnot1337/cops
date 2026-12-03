"""Independent black-box checks for the frozen python-dotenv maintenance brief."""
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest


def api(path, pairs, **options):
    from dotenv import rename_keys
    return rename_keys(path, pairs, **options)


def run_cli(path, *args):
    return subprocess.run([sys.executable, '-m', 'dotenv', '-f', str(path), 'rename', *args],
                          capture_output=True, timeout=6)


def unchanged(path):
    s = path.stat()
    return path.read_bytes(), s.st_ino, s.st_mode, s.st_mtime_ns


@pytest.mark.parametrize('before,pairs,after,count', [
    (b'A=abc\nA=second\n', {'A':'B'}, b'B=abc\nB=second\n', 2),
    (b'A=first\nB=second\nA=third', {'A':'B','B':'A'}, b'B=first\nA=second\nB=third', 3),
    (b'L=first\nM=middle\nZ=last\n', {'L':'M','M':'N'}, b'M=first\nN=middle\nZ=last\n', 2),
    (b'AA=ok\naA=ok\nA=ref', {'A':'_a01'}, b'AA=ok\naA=ok\n_a01=ref', 1),
    (b'\n \t export \t FOO  =  "x"  # FOO\r\n\tFOO # bare\r\n', {'FOO':'BAR'},
     b'\n \t export \t BAR  =  "x"  # FOO\r\n\tBAR # bare\r\n', 2),
    (b"# ignored\r\nexport 'ABC' = 'ABC'\r\n'ABC'\r\nTAIL=ABC", {'ABC':'DEF'},
     b"# ignored\r\nexport 'DEF' = 'ABC'\r\n'DEF'\r\nTAIL=ABC", 2),
    (b'A="first\r\nA=not a binding\r\nlast"\r\nB=${A}\r\nA=end', {'A':'C'},
     b'C="first\r\nA=not a binding\r\nlast"\r\nB=${A}\r\nC=end', 2),
    (b'A=one\n# A=two\nA\n', {'A':'A'}, b'A=one\n# A=two\nA\n', 0),
    (b'A=one\nB=two', {'A':'A','B':'C'}, b'A=one\nC=two', 1),
], ids=['duplicates','swap','chain','identifier-boundaries','export-bare-trivia','quoted-key-crlf','multiline-literal','self-map','mixed-self-map'])
def test_api_content(tmp_path, before, pairs, after, count):
    f=tmp_path/'example.env'; f.write_bytes(before)
    value=api(f,pairs)
    assert type(value) is int and value==count
    assert f.read_bytes()==after


@pytest.mark.parametrize('pairs', [
    {'UNKNOWN':'Y'}, {'A':'TAKEN'}, {'A':'Y','B':'Y'}, {'3BAD':'Y'},
    {'A':'white space'}, {'A':'é'}, {'A':'X','UNKNOWN':'K'}, {'A':'X','B':'TAKEN'},
], ids=['missing-source','existing-destination','duplicate-destination','invalid-source','invalid-destination',
        'ascii-identifiers','missing-after-valid','collision-after-valid'])
def test_api_prevalidation(tmp_path,pairs):
    f=tmp_path/'env';f.write_bytes(b'A=value\nB=second\nTAKEN\n');initial=unchanged(f)
    with pytest.raises(ValueError):api(f,pairs)
    assert unchanged(f)==initial


def test_api_dry_run(tmp_path):
    f=tmp_path/'env';f.write_bytes(b'X=a\nY=b\nX=c');initial=unchanged(f)
    assert api(f,{'X':'Y','Y':'X'},dry_run=True)==3
    assert unchanged(f)==initial


def test_invalid_dry_run(tmp_path):
    f=tmp_path/'env';f.write_bytes(b'X=a\nY=b\n');initial=unchanged(f)
    with pytest.raises(ValueError):api(f,{'X':'Y'},dry_run=True)
    assert unchanged(f)==initial


def test_missing_input(tmp_path):
    f=tmp_path/'absent.env'
    with pytest.raises((FileNotFoundError,ValueError)):api(f,{'X':'Y'})
    assert not f.exists()


def test_requested_encoding(tmp_path):
    f=tmp_path/'env';f.write_bytes(b"KEY='caf\xe9'\r\nKEY=\xff")
    assert api(f,{'KEY':'OTHER'},encoding='latin-1')==2
    assert f.read_bytes()==b"OTHER='caf\xe9'\r\nOTHER=\xff"


def test_mode(tmp_path):
    f=tmp_path/'env';f.write_bytes(b'X=1');f.chmod(0o640)
    assert api(f,{'X':'Y'})==1
    assert stat.S_IMODE(f.stat().st_mode)==0o640


def test_atomic_replacement(tmp_path):
    f=tmp_path/'env';f.write_bytes(b'A=1\nB=2\n')
    # On Linux an already-open reader retains the old complete version through a path replacement.
    with f.open('rb',buffering=0) as old:
        assert api(f,{'A':'B','B':'A'})==2
        assert old.read()==b'A=1\nB=2\n'
        assert f.read_bytes()==b'B=1\nA=2\n'


@pytest.mark.parametrize('args,after,num',[
    (['A=B','B=A'],b'B=1\r\nA=2\r\nB=3',3),
    (['--dry-run','A=C'],b'A=1\r\nB=2\r\nA=3',2),
    (['A=A'],b'A=1\r\nB=2\r\nA=3',0),
],ids=['swap-count','dry-run','noop'])
def test_cli_success(tmp_path,args,after,num):
    f=tmp_path/'file with spaces';f.write_bytes(b'A=1\r\nB=2\r\nA=3');initial=unchanged(f)
    res=run_cli(f,*args)
    assert res.returncode==0 and res.stdout.splitlines()==[str(num).encode()]
    assert f.read_bytes()==after
    if '--dry-run' in args:assert unchanged(f)==initial


@pytest.mark.parametrize('args',[
    ['A=X','A=Y'],['A=X','B=X'],['A=B'],['GONE=X'],['A=X','broken'],
    ['A==X'],['=X'],['A='],['a-b=X'],['--dry-run','A=B'],[],
],ids=['repeated-source','duplicate-target','collision','missing-source','bad-tail','extra-equals','empty-source',
       'empty-target','invalid-identifier','dry-run-collision','no-mappings'])
def test_cli_error(tmp_path,args):
    f=tmp_path/'env';f.write_bytes(b'A=a\nB=b');initial=unchanged(f)
    res=run_cli(f,*args);msg=res.stderr+res.stdout
    assert res.returncode!=0 and msg.strip() and b'No such command' not in msg
    assert unchanged(f)==initial


def test_cli_missing_file(tmp_path):
    f=tmp_path/'absent';res=run_cli(f,'A=B')
    assert res.returncode!=0 and b'No such command' not in res.stderr and not f.exists()
