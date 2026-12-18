import contextlib
import gc
import gzip
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import weakref

import cops
import cops_tables

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


class TableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = subprocess.check_output([BINARY, '--native-ids'], text=True).split() if BINARY.is_file() else []

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.rows = [{'id': i, 'status': 'done' if i % 2 else 'pending', 'user': {'name': f'person {i}'}}
                     for i in range(1, 9)]
        Path('data.json').write_text(json.dumps({'records': self.rows, 'note': 'no leaked content', 'value': None}))

    def run_cli(self, *args, status=0, fast=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            actual = cops.main(list(args))
        self.assertEqual(actual, status, err.getvalue())
        if BINARY.is_file():
            use_native = fast and str(int(args[0]) % 500) in self.ids
            env = dict(os.environ, PATH='') if use_native else None
            proc = subprocess.run([BINARY, *args], capture_output=True, env=env, timeout=15)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                             (actual, out.getvalue().encode(), err.getvalue().encode()))
        return out.getvalue()

    def test_shape_has_types_and_lengths_without_scalar_values(self):
        self.assertEqual(self.run_cli('115', 'data.json', fast=True),
                         'object[3]\nrecords array[8]\nnote string[17]\nvalue null\n')
        sample = self.run_cli('615', 'data.json', 'records', '-n2', fast=True)
        self.assertNotIn('person', sample)
        self.assertNotIn('done', sample)
        data = json.loads(sample)
        self.assertEqual(data['length'], 8)
        self.assertEqual(data['sample'], {'type': 'object', 'length': 3})
        self.assertEqual(data['more'], 1)
        self.assertEqual(set(data['fields']), {'id', 'status'})
        summary = self.run_cli('115', 'data.json', 'records', '-t', '-n1', '--save', 'sample')
        self.assertIn('user object[1]\n+2', summary)
        self.assertEqual(len(json.loads(Path('sample').read_text())['fields']), 3)
        self.run_cli('115', 'data.json', 'absent', status=2)

    def test_projection_tail_filters_and_empty_inputs(self):
        args = ('-p', 'records', 'data.json', 'id', 'user.name', 'absent')
        self.assertEqual(self.run_cli('116', *args, '-n2', fast=True),
                         'id\tuser.name\tabsent\n1\tperson 1\t?\n2\tperson 2\t?\n...\n')
        self.assertEqual(self.run_cli('116', '-t', '-w', 'status=done', *args, '-n2', fast=True),
                         'id\tuser.name\tabsent\n...\n5\tperson 5\t?\n7\tperson 7\t?\n')
        data = json.loads(self.run_cli('616', '-w', 'id=2', *args, fast=True))
        self.assertFalse(data['more'])
        self.assertEqual(data['rows'], [{'id': 2, 'user.name': 'person 2'}])
        self.assertEqual(self.run_cli('116', *args, '-w', 'id=99', fast=True, status=1), '')
        self.run_cli('116', *args, '-w', 'bad', status=2)
        self.run_cli('116', 'data.json', 'id', status=2)

    def test_control_characters_missing_values_and_unclipped_save(self):
        Path('cells.json').write_text(json.dumps([{'a': None, 'b': 'null', 'c': 's\tt\n', 'd': False, 'e': '🎹'*300}]))
        self.assertEqual(self.run_cli('116', 'cells.json', 'a', 'b', 'c', 'd', 'z', fast=True),
                         'a\tb\tc\td\tz\nnull\t"null"\t"s\\tt\\n"\tfalse\t?\n')
        data = json.loads(self.run_cli('616', 'cells.json', 'e', '--chars', '8', '--save', 'out'))
        self.assertEqual(data['rows'][0]['e']['total_chars'], 302)
        self.assertEqual(json.loads(Path('out').read_bytes())['rows'][0]['e'], '🎹'*300)
        if os.name == 'posix':
            self.assertEqual(Path('out').stat().st_mode & 0o777, 0o600)
            Path('link').symlink_to('cells.json')
            self.run_cli('116', 'cells.json', 'a', '--save', 'link', status=2)
            self.assertTrue(Path('link').is_symlink())

    def test_bare_rows_omit_only_text_headings(self):
        Path('rows.jsonl').write_text('\n'.join(map(json.dumps, self.rows)))
        args = ('rows.jsonl', 'id', 'status')
        self.assertEqual(self.run_cli('116', '--bare', '-n1', *args, fast=True), '1\tdone\n...\n')
        tail = '8 rows\n...\n7\tdone\n8\tpending\n'
        self.assertEqual(self.run_cli('116', '-tcbn2', *args, fast=True), tail)
        data = self.run_cli('616', '-tcn2', *args, fast=True)
        self.assertEqual(self.run_cli('616', '-btcn2', *args, fast=True), data)
        dest = Path('saved')
        self.assertEqual(self.run_cli('116', '-btcn2', *args, '--save', str(dest)),
                         tail + f'Saved: {dest.absolute()}\n')
        self.assertEqual(json.loads(dest.read_text()), json.loads(data))
        self.assertEqual(self.run_cli('116', '-bc', '-w', 'id=0', *args, status=1, fast=True), '0 rows\n')

    def test_wide_jsonl_pages_quote_before_clipping_and_save_full_values(self):
        prefix = 'ab🎹cdefg' + 'x' * 65536
        endings = ('', ' ', '\u2009', '\u200b!', '\t!')
        rows = [{'id': i, 'body': prefix + endings[i % 5], 'tag': ('?', 'null', None, '', 'ok')[i % 5]}
                for i in range(20)]
        with Path('wide.jsonl').open('w', encoding='utf-8') as f:
            for row in rows:
                print('{"keep":false,"body":"skip"}', file=f)
                print(json.dumps(dict(row, keep=True), ensure_ascii=False), file=f)
        args = ('--chars', '8', 'wide.jsonl', 'id', 'body', 'tag')
        self.assertEqual(self.run_cli('116', '-n2', *args, fast=True),
                         'id\tbody\ttag\n?\tskip\t?\n0\tab🎹cdefg…\t"?"\n...\n')
        args = ('-n5', '-w', 'keep=true', *args)
        header = '20 rows\nid\tbody\ttag\n'
        for flag, start in (('-c', 0), ('-tc', 15)):
            page = (f'{start}\tab🎹cdefg…\t"?"\n{start+1}\t"ab🎹cdef…\t"null"\n'
                    f'{start+2}\t"ab🎹cdef…\tnull\n{start+3}\t"ab🎹cdef…\t""\n{start+4}\t"ab🎹cdef…\tok\n')
            text = header + ('...\n' + page if start else page + '...\n')
            self.assertEqual(self.run_cli('116', flag, *args, fast=True), text)
            data = json.loads(self.run_cli('616', flag, *args, fast=True))
            self.assertEqual((data['total'], data['more']), (20, True))
            selected = rows[start:start + 5]
            self.assertEqual(data['rows'], [
                dict(row, body={'truncated': True, 'preview': '"ab🎹cdef', 'total_chars': len(prefix) + extra})
                for row, extra in zip(selected, (2, 3, 3, 4, 5))])
            dest = Path('saved')
            if start:
                out = json.loads(self.run_cli('616', flag, *args, '--save-gz', str(dest)))
                self.assertEqual(out, dict(data, saved_to=str(dest.absolute())))
                raw = gzip.decompress(dest.read_bytes())
            else:
                out = self.run_cli('116', flag, *args, '--save', str(dest))
                self.assertEqual(out, text + f'Saved: {dest.absolute()}\n')
                raw = dest.read_bytes()
            self.assertEqual(json.loads(raw), dict(data, rows=selected))

    def test_quoted_previews_bound_serialization_even_when_clipping_an_escape(self):
        payload = 'x' * 65536
        Path('quoted.jsonl').write_text(json.dumps({'body': 'δ\x01' + payload, 'log': payload + '\n'}))
        compact = cops_tables.compact

        def encode(value):
            if isinstance(value, str):
                self.assertLessEqual(len(value), 6)
            return compact(value)

        with patch.object(cops_tables, 'compact', encode):
            self.assertEqual(self.run_cli('116', '--chars', '6', 'quoted.jsonl', 'body', 'log', fast=True),
                             'body\tlog\n"δ\\u00…\t"xxxxx…\n')

    def test_json_preview_counts_every_escape_and_unicode_across_blocks(self):
        value = ('\t🎹\n' + ''.join(map(chr, range(256))) + '\udfff') * 517
        text = json.dumps(value, ensure_ascii=False)
        for chars in (1, 3, 11, 65535):
            self.assertEqual(cops.bounded(value, chars),
                             dict(truncated=True, preview=text[:chars], total_chars=len(text)))

    def test_wide_jsonl_previews_release_earlier_values_during_scan(self):
        class Body(str):
            pass

        def records(path, tail):
            refs = []
            for _ in range(16):
                body = Body('x' * 65536)
                refs.append(weakref.ref(body))
                yield {'body': body}
            gc.collect()
            self.assertFalse(any(ref() is not None for ref in refs[:-2]))

        Path('wide.jsonl').touch()
        for mode in ('116', '616'):
            with self.subTest(mode=mode), patch.object(cops_tables, 'records', records):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cops.main([mode, '-cn16', '--chars', '8', 'wide.jsonl', 'body']), 0)

    def test_ndjson_recovers_split_utf8_records_and_tail_skips_earlier_data(self):
        rows = list(self.rows)
        rows[6]['body'] = 'α🎹' * 40000
        content = b'malformed and far from tail\n\n' + b'\r\n\n'.join(
            json.dumps(row, ensure_ascii=False).encode() for row in rows)
        Path('log.ndjson').write_bytes(content)
        self.assertEqual(self.run_cli('116', '-t', '-n2', 'log.ndjson', 'id', fast=True), 'id\n...\n7\n8\n')
        self.assertIn('last object[3]', self.run_cli('115', '-t', 'log.ndjson', fast=True))
        self.run_cli('116', 'log.ndjson', 'id', status=2)
        Path('log').write_bytes(b'{"x":0}\n  \n{"x":1}\r\n')
        data = json.loads(self.run_cli('616', '--jsonl', 'log', 'x', fast=True))
        self.assertEqual(data['rows'], [{'x': 0}, {'x': 1}])
        self.assertFalse(data['more'])

    def test_reverse_reader_yields_offsets_across_blocks(self):
        rng = random.Random(73)
        for n in (0, 1, 65535, 65536, 65537, 131072, 340000):
            data = b'x'*n + b'\n' + b'\n'.join(b'k' * rng.randrange(4000) for _ in range(90))
            expected, start = [], 0
            for line in data.split(b'\n'):
                expected.append((start, line))
                start += len(line) + 1
            self.assertEqual(list(cops_tables.reverse_lines(io.BytesIO(data))), expected[::-1])

    def test_log_rows_preserve_split_crlf_blanks_and_unterminated_blocks(self):
        first = b'a' * (65536 - 1) + b'\r'
        last = b'b' * (3 * 65536)
        data = first + b'\n\n \r\n' + last
        expected = [(0, first), (65537, b''), (65538, b' \r'), (65541, last)]
        self.assertEqual(list(cops_tables.log_rows(io.BytesIO(data), False)), expected)
        self.assertEqual(list(cops_tables.log_rows(io.BytesIO(data), True)), expected[::-1])

    def test_split_invalid_record_reports_start_byte_from_either_end(self):
        path = Path('broken.jsonl')
        prefix = '"🎹"\r\n\n'.encode()
        broken = b'{"body":"' + b'x' * (2 * 65536) + b'", "id":]}\r'
        path.write_bytes(prefix + broken + b'\n{}')
        with self.assertRaises(json.JSONDecodeError) as error:
            json.loads(broken)
        for tail in (False, True):
            with self.assertRaises(cops.CopsError) as caught:
                list(cops_tables.records(path, tail))
            self.assertEqual(str(caught.exception), f'{path} byte {len(prefix)}: {error.exception}')

    def test_split_record_limit_excludes_only_newline(self):
        path = Path('limit.jsonl')
        limit = 2 * 65536
        row = b'"' + b'x' * (limit - 2) + b'"'
        with patch.object(cops_tables, 'MAX_JSON_BYTES', limit):
            for tail in (False, True):
                path.write_bytes(row + b'\n')
                self.assertEqual(list(cops_tables.records(path, tail)), ['x' * (limit - 2)])
                path.write_bytes(row + b'\r\n')
                with self.assertRaisesRegex(cops.CopsError, 'byte 0: JSON Lines record exceeds 32 MiB'):
                    list(cops_tables.records(path, tail))

    def test_sparse_log_scans_from_both_ends_and_across_long_records(self):
        marker = b'{"tag":true,"owner":{"id":2},"name":"other"}'
        filler = b'{"tag":false,"name":"' + b'x' * 65516 + b'"}\r\n'
        large = b'{"tag":true,"name":"' + b'y' * 1200000 + b'","owner":{"id":1}}'
        log = Path('many.jsonl')
        log.write_bytes(b'\n'.join([marker, filler * 20, large, filler * 20, marker]))
        for mode in ((), ('-t',)):
            self.run_cli('116', *mode, '-n1', 'many.jsonl', 'owner.id', '-w', 'tag=true',
                         '-w', 'owner.id=1', fast=True)
            self.run_cli('616', *mode, 'many.jsonl', 'owner.id', '-w', 'tag=true', '-n2', fast=True)
            self.run_cli('116', *mode, 'many.jsonl', 'name', '-w', 'missing=1', status=1, fast=True)
        log.write_bytes(filler * 20 + b'{"broken":]\n' + filler * 20)
        for mode in ((), ('-t',)):
            self.run_cli('616', *mode, 'many.jsonl', 'name', '-w', 'tag=true', status=2)

    def test_log_lookahead_stops_before_unneeded_malformed_data(self):
        valid = b'{"visible":"one"}\n{"visible":"two"}'
        for size in (65535, 65536, 65537):
            gap = b' ' * size + b'\n'
            Path('head.jsonl').write_bytes(gap + valid + b'\nbad')
            Path('tail.jsonl').write_bytes(b'bad\n' + valid + b'\n' + gap)
            self.run_cli('616', '-n1', 'head.jsonl', 'visible', fast=True)
            self.run_cli('116', '-t', '-n1', 'tail.jsonl', 'visible', fast=True)

    def test_counted_pages_preserve_first_last_and_exact_filtered_totals(self):
        rows = self.rows * 300
        Path('long.json').write_text(json.dumps({'records': rows}))
        Path('many.jsonl').write_text('\n'.join(map(json.dumps, rows)))
        Path('short.jsonl').write_text('\n'.join(map(json.dumps, self.rows)))
        for files, matches in ((('data.json', '-p', 'records'), 4), (('short.jsonl',), 4),
                               (('long.json', '-p', 'records'), 1200), (('many.jsonl',), 1200)):
            args = [*files, '-n2', '-w', 'status=done']
            self.assertEqual(self.run_cli('116', *args, '-c', 'id', fast=True),
                             f'{matches} rows\nid\n1\n3\n...\n')
            self.assertEqual(self.run_cli('116', *args, '-tc', 'id', fast=True),
                             f'{matches} rows\nid\n...\n5\n7\n')
            result = json.loads(self.run_cli('616', *args, '--count', '-t', 'id', fast=True))
            self.assertTrue(result['more'])
            self.assertEqual(result['total'], matches)
            self.assertEqual(result['rows'], [{'id': 5}, {'id': 7}])
            self.assertEqual(self.run_cli('116', *files, '-ct', '-w', 'id=0', 'id', status=1, fast=True),
                             '0 rows\n')
        self.assertEqual(self.run_cli('116', 'short.jsonl', '-c', '-w', 'id=1', 'id', fast=True),
                         '1 row\nid\n1\n')

    def test_count_validates_all_input_while_a_preview_can_stop_early(self):
        good = '\n'.join(map(json.dumps, self.rows))
        for tail in (False, True):
            Path('bad.jsonl').write_text('invalid\n' + good if tail else good + '\ninvalid')
            args = ['bad.jsonl', '-n2', *(['-t'] if tail else []), 'id']
            self.assertTrue(self.run_cli('116', *args, fast=True))
            self.assertEqual(self.run_cli('116', '-c', *args, status=2), '')
        Path('empty.jsonl').touch()
        result = json.loads(self.run_cli('616', '-c', 'empty.jsonl', 'id', status=1, fast=True))
        self.assertEqual((result['total'], result['rows'], result['more']), (0, [], False))

    def test_empty_log_clean_failure_and_bad_nested_selection(self):
        Path('empty.jsonl').touch()
        self.run_cli('116', 'empty.jsonl', 'field', status=1, fast=True)
        self.run_cli('115', 'empty.jsonl', status=2)
        self.run_cli('116', '-p', 'data', 'empty.jsonl', 'x', status=2)

    def test_non_files_and_excessive_nesting_fail_cleanly(self):
        # CPython 3.14 can parse 100,000 levels on runners with larger stacks.
        depth = 1_000_000
        Path('deep.json').write_text('[' * depth + '0' + ']' * depth)
        self.run_cli('115', 'deep.json', status=2)
        self.run_cli('116', 'deep.json', 'item', status=2)
        if not hasattr(os, 'mkfifo'):
            Path('stream.jsonl').mkdir()
        else:
            os.mkfifo('stream.jsonl')
        for name in ('115', '116'):
            args = ['stream.jsonl'] + (['field'] if name == '116' else [])
            p = subprocess.run([sys.executable, BINARY.parent.parent / 'cops.py', name, *args],
                               capture_output=True, timeout=5)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b'regular file', p.stderr)
