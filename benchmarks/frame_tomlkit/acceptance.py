"""Prospective source-only behavior controls for three TOMLKit release maintenance milestones."""

import json
import tomllib
import tomlkit
from tomlkit import dumps, parse


def splice_reorders_and_deletes():
    for key in ['services', 'rows']:
        source = ''.join(f'[[{key}]]\nid = "{i}"\n' for i in 'abcd')
        doc = parse(source)
        seq = doc[key]
        seq[1:3] = [{'id': 'x'}, {'id': 'y'}, {'id': 'z'}]
        assert seq == [{'id': i} for i in ('a', 'x', 'y', 'z', 'd')]
        del seq[2]
        assert [row['id'] for row in seq] == ['a', 'x', 'z', 'd']
        assert tomllib.loads(dumps(doc)) == doc.unwrap() == json.loads(json.dumps(doc))


def splice_rejects_wrong_extended_length():
    doc = parse('[[test]]\nid=1\n[[test]]\nid=2\n[[test]]\nid=3\n')
    before = dumps(doc)
    try:
        doc['test'][::2] = [{'id': 5}]
    except ValueError:
        pass
    else:
        raise AssertionError('expected standard extended-slice length rule')
    assert dumps(doc) == before and tomllib.loads(before) == doc.unwrap()


def sort_nested_without_mutation():
    for key in ['lib', 'projects']:
        raw = f'{key} = [{{z=1,a=2}}, {{y=3,b=4}}]\n'
        doc = parse(raw)
        result = dumps(doc, sort_keys=True)
        assert result == f'{key} = [{{a=2,z=1}}, {{b=4,y=3}}]\n'
        assert dumps(doc) == raw and tomllib.loads(result) == tomllib.loads(raw)


def sort_types_and_order():
    raw = 'z = ["last", {z = 1, a = 2}, 0]\na = [2, 1]\n'
    doc = parse(raw)
    wanted = 'a = [2, 1]\nz = ["last", {a = 2, z = 1}, 0]\n'
    assert dumps(doc, sort_keys=True) == wanted and dumps(doc) == raw


def late_header_preserves_source():
    for group, branch in [('config', 'profiles'), ('repo', 'nested')]:
        raw = f'[{group}]\n{branch}.one=1\n{branch}.two=2\n\n[other]\nkeep = 7\n\n[{group}.{branch}.child]\na = 3\n'
        doc = parse(raw)
        assert doc.unwrap() == tomllib.loads(raw) and dumps(doc) == raw
        doc[group][branch]['child']['a'] = 4
        assert tomllib.loads(dumps(doc))[group][branch]['child']['a'] == 4


def late_header_rejects_duplicate_and_scalar():
    prefix = '[a]\nb.x=1\nb.y=2\n[other]\nx=3\n'
    for bad in [
        prefix + '[a.b]\nx=5\n',
        prefix + '[a.b.x.child]\ny=4\n',
        '[service.profile.test]\ntries=2\n[service]\nprofile.test.color="blue"\n',
    ]:
        try:
            tomllib.loads(bad)
        except tomllib.TOMLDecodeError:
            pass
        else:
            raise AssertionError('negative control must be invalid TOML')
        try:
            parse(bad)
        except ValueError:
            continue
        raise AssertionError('invalid TOML accepted')


panels = [
    [splice_reorders_and_deletes, splice_rejects_wrong_extended_length],
    [sort_nested_without_mutation, sort_types_and_order],
    [late_header_preserves_source, late_header_rejects_duplicate_and_scalar],
]
if __name__ == '__main__':
    out = []
    for panel in panels:
        rr = []
        for case in panel:
            try:
                case()
            except Exception as err:
                rr.append(type(err).__name__)
            else:
                rr.append('pass')
        out.append(rr)
    print(json.dumps(out))
