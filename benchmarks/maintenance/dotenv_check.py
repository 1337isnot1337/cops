"""Independent acceptance cases. Each group covers one successive request."""
import io
import json
import os
import traceback

from click.testing import CliRunner
import pytest

import dotenv as d
from dotenv.cli import cli


@pytest.fixture
def invoke(tmp_path):
    def call(contents, *args, schema=None):
        base = tmp_path / 'service.env'
        base.write_text(contents)
        if schema is not None:
            spec = tmp_path / 'schema.json'
            spec.write_text(schema if isinstance(schema, str) else json.dumps(schema))
            args = ('validate', str(spec), *args)
        result = CliRunner().invoke(cli, ['--file', str(base), *args])
        assert base.read_text() == contents
        return result
    return call


def test_1_exports():
    from dotenv import convert
    for name in ('as_int', 'as_list', 'as_bool'):
        assert getattr(d, name) is getattr(convert, name) and name in d.__all__
    assert d.as_list(None) == [] and d.as_list(None) is not d.as_list(' ')
    assert d.as_int('  ') == 0 and d.as_int(None, 84) == 84
    assert d.as_bool(None) is False and d.as_bool('  ', True) is True
    assert d.as_list(' ', ['a']) == ['a']


def test_1_conversion():
    for yes, no in [('1', '0'), (' True', 'FALSE'), ('ON ', 'Off'), ('yes', 'nO')]:
        assert d.as_bool(yes) is True and d.as_bool(no, True) is False
    assert d.as_int(' +007 ') == 7 and d.as_int('-004') == -4
    assert d.as_list(' a || || b || c ', sep='||') == ['a', 'b', 'c']
    for fn, arg in [(d.as_bool, 'yup'), (d.as_int, '1_3'), (d.as_int, '2.0'),
                    (d.as_int, '0x10'), (d.as_int, '1-')]:
        with pytest.raises(ValueError):
            fn(arg)
    with pytest.raises(ValueError):
        d.as_list('test', sep='')


def test_1_cli(invoke):
    for kind, value, expected in [('bool', 'On', True), ('list', '☕, tea,,', ['☕', 'tea']),
                                  ('int', '-04', -4)]:
        r = invoke('A=' + value, 'typed', 'A', '--type', kind)
        assert r.exit_code == 0 and json.loads(r.stdout) == expected
        if kind == 'bool':
            assert r.stdout.strip() == 'true'
    missing = invoke('A=1', 'typed', 'B', '--type', 'int')
    assert missing.exit_code == 1 and missing.stderr.strip() == 'Key not found: B'
    assert invoke('A=q', 'typed', 'A', '--type', 'int').exit_code == 1


def test_2_path_and_order(tmp_path):
    file = tmp_path / '.env'
    file.write_text('B=007\nA=${B}\nC=" hi "\nD\nZ=unused\n')
    old = os.environ.copy()
    result = d.typed_values({'C': 'str', 'A': 'int', 'D': 'bool'}, file, defaults={'D': True})
    assert list(result.items()) == [('C', ' hi '), ('A', 7), ('D', True)]
    assert old == os.environ


def test_2_stream():
    schema = {'X': 'bool', 'Y': 'list', 'Z': 'str', 'W': 'int'}
    assert d.typed_values(schema, stream=io.StringIO('Y=\nZ\n')) == dict(X=False, Y=[], Z='', W=0)
    defaults = dict(X=False, Y=['d'], Z='text', W=0)
    assert d.typed_values(schema, stream=io.StringIO('X=  \n'), defaults=defaults, strict=True) == defaults


def test_2_invalid():
    for kind, value, strict in [('int', 'secret66', False), ('float', 'secret66', False),
                                ('str', '', True)]:
        with pytest.raises(ValueError) as info:
            d.typed_values({'Q': kind}, stream=io.StringIO('Q=' + value), strict=strict)
        assert 'Q' in str(info.value) and 'secret66' not in str(info.value)


SCHEMA = {'A': 'int', 'B': 'bool', 'C': 'list'}


def test_3_batch():
    stream = io.StringIO('B=secret88\nA=secret66')
    with pytest.raises(d.TypedValueError) as info:
        d.typed_values(dict(SCHEMA, D='other'), stream=stream, strict=True)
    assert isinstance(info.value, ValueError)
    assert list(info.value.errors.items()) == [
        ('A', 'invalid'), ('B', 'invalid'), ('C', 'missing'), ('D', 'unknown type')]
    rendered = ''.join(traceback.format_exception(info.value))
    assert 'secret66' not in rendered and 'secret88' not in rendered


def test_3_cli(invoke):
    result = invoke('A=02\nB=yes\nC=12,34', schema=SCHEMA)
    assert result.exit_code == 0 and json.loads(result.stdout) == dict(A=2, B=True, C=['12', '34'])
    bad = invoke('A=secret77\nB=0', schema=SCHEMA)
    assert bad.exit_code == 1 and not bad.stdout
    assert json.loads(bad.stderr) == dict(A='invalid', C='missing')
    for invalid in ['{', '[]', '{"X":1}']:
        assert invoke('A=x', schema=invalid).exit_code == 2


def test_4_layers(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.write_text('A=x\nB=true\nC=1,3')
    b.write_text('A=03\nB\nC=\n')
    result = d.typed_layers(SCHEMA, [a, b], defaults={'B': False, 'C': ['d']}, strict=True)
    assert result == dict(A=3, B=False, C=['d'])
    with pytest.raises(ValueError):
        d.typed_layers(SCHEMA, [])
    with pytest.raises(FileNotFoundError):
        d.typed_layers(SCHEMA, [a, tmp_path / 'absent'])


def test_4_cli(invoke, tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.write_text('B=false\nC=x\nA=2')
    b.write_text('A=09')
    r = invoke('A=bad', '--overlay', str(a), '--overlay', str(b), schema=SCHEMA)
    assert r.exit_code == 0 and json.loads(r.stdout) == dict(A=9, B=False, C=['x'])
    assert invoke('', '--overlay', str(tmp_path / 'missing'), schema=SCHEMA).exit_code == 2


def test_5_redaction(invoke):
    data = 'A=-42\nB=no\nC=secret33,secret44'
    flags = ('--redact', 'C', '--redact', 'A', '--redact', 'X')
    r = invoke(data, *flags, schema=SCHEMA)
    assert r.exit_code == 0 and json.loads(r.stdout) == dict(A='***', B=False, C='***')
    assert 'secret' not in r.output
    r = invoke(data, '--check', *flags, schema=SCHEMA)
    assert r.exit_code == 0 and r.stdout.strip() == 'ok' and not r.stderr
    r = invoke('A=secret33', '--check', *flags, schema=SCHEMA)
    assert r.exit_code == 1 and not r.stdout
    assert json.loads(r.stderr) == dict(A='invalid', B='missing', C='missing')
