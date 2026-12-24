"""Compare large structured reads to the CLI on ambiguous and malformed data."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import cops

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


@unittest.skipUnless(BINARY.exists(), 'make the native reader first')
class ProjectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.native = '116' in subprocess.check_output([BINARY, '--native-ids'], text=True).split()
        entries = [
            dict(id=i, owner={'name': f'anon 🌙 {i}', 'active': bool(i % 2)},
                 code=None if i % 3 == 0 else f'C{i % 5}', info=['one', i, {'x': 42}])
            for i in range(2600)
        ]
        Path('data').write_text(json.dumps({'items': entries, 'label': 'Résumé 中文', '': 7}))

    def compare(self, *args, direct=True, status=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            expected = cops.main(list(args))
        self.assertEqual(expected, status, err.getvalue())
        run = subprocess.run([BINARY, *args], capture_output=True, timeout=10,
                             env=dict(os.environ, PATH='') if direct and self.native else None)
        self.assertEqual((run.returncode, run.stdout, run.stderr),
                         (expected, out.getvalue().encode(), err.getvalue().encode()), args)

    def test_large_arrays_and_types(self):
        for n in ('3','503'):
            self.compare(n, 'data', 'items.0000.owner.name', 'items.2451.info', 'label', '')
            self.compare(n, 'data', 'absent', 'items.19', 'items.19', 'items.9900', status=1)
        for n in ('115','615'):
            self.compare(n, 'data')
            self.compare(n, 'data', '-t', '-n2', 'items')
            self.compare(n, 'data', 'items.2.info', '-t')
        for n in ('116','616'):
            self.compare(n, 'data', '-p', 'items', '-t', '-n5', '-w', 'code=C2',
                         '-w', 'owner.active=true', 'id', 'code', 'owner.name', 'unknown')
            self.compare(n, 'data', '-p', 'items', '-w', 'code=null', '-n3', 'info.2', 'owner')
            self.compare(n, 'data', '-p', 'items', '-w', 'unknown=null', 'id', status=1)

    def test_bundled_flags_and_attached_json_values_stay_native(self):
        self.compare('503', 'data', 'items', '--chars=96')
        self.compare('615', '-tn=3', 'data', 'items')
        self.compare('116', '-ctn5', '-pitems', '-wcode=C2', 'data', 'id', 'owner.name')
        self.compare('616', 'data', '-tcp=items', '-n=3', '-w=owner.active=true', 'code', 'id')
        self.compare('616', '--path=items', '--where=code=C1', '--limit=2', '--chars=4', 'data', 'info')
        self.compare('617', '-pitems', '--limit=3', '-wowner.active=true', 'data', 'code')

    def test_duplicate_keys_utf8_and_nested_selectors(self):
        Path('dup').write_text(' ' * 70000 + '{"k":0,"k":[{"a":1,"b":null,"a":2}],"s":"a\\u0000b"}')
        self.compare('503', 'dup', 'k.0', 'k.0.a')
        self.compare('115', 'dup', 'k')
        self.compare('615', 'dup')
        self.compare('616', 'dup', '-p', 'k', 'a', 'b')
        self.compare('3', 'dup', 's', direct=False)

    def test_malformed_unselected_data_is_rejected(self):
        Path('bad').write_text('{"ok":1,"tail":[' + '0,' * 50000 + ']}')
        for args in [('3', 'bad', 'ok'), ('115', 'bad'), ('616', 'bad', '-p', 'tail', 'x')]:
            self.compare(*args, status=2, direct=False)

    def test_array_pages_cross_buffers_and_preserve_types_and_order(self):
        rows = [dict(i=i, v='🧾 ,]} "\\' + 'x' * n, group=i % 3) for i, n in enumerate(
            [255, 1024, 4096, 16384, 65000, 1020, 310, 145] * 3)]
        data = json.dumps(rows, ensure_ascii=False)
        Path('sequence').write_text('\t\n' + data + '\r \n')
        for command in ('115', '615'):
            self.compare(command, 'sequence', '-t', '-n2')
        for command in ('116', '616'):
            self.compare(command, 'sequence', '-ct', '-n3', '-w', 'group=2', 'i', 'group')
            self.compare(command, 'sequence', '-c', '-n2', '-w', 'group=1', 'i', 'group')
            self.compare(command, 'sequence', '-t', '-n3', 'i', 'group')
        Path('wrapped').write_text('{"first":null,"\\u0072ows":' + data + ',"last":true}')
        self.compare('617', 'wrapped', '-p', 'rows', 'group')
        self.compare('616', 'wrapped', '-p', 'rows', '-ct', '-n4', 'i')
        Path('empty').write_text(' ' * 131072 + '[ \r\n ]')
        self.compare('615', 'empty')
        self.compare('116', 'empty', '-ct', 'k', status=1)
        self.compare('617', 'empty')

    def test_ambiguous_or_oversized_record_restarts_without_partial_counts(self):
        page = '[{"id":1},{"id":2},{"id":2}]'
        for doc in ('{"rows":' + page + ',"rows":[{"id":7}]}',
                    '{"rows":' + page[:-1] + ',{"id":3,"data":"' + 'x' * 66000 + '"}]}',
                    '{"rows":' + page + ',"other":"' + 'y' * 70000 + '"}'):
            Path('wrapped').write_text('\n' * 131072 + doc)
            self.compare('617', 'wrapped', '-p', 'rows', 'id')
            self.compare('616', 'wrapped', '-p', 'rows', '-c', '-n1', 'id')
            self.compare('616', 'wrapped', '-p', 'rows', '-ct', '-n1', 'id')

    def test_fields_in_multiple_array_batches_and_duplicate_requests(self):
        rows = [{'id': i, 'body': 'a"b,} 🧾\t ][ ', 'k': [i, i+1]} for i in range(3700)]
        data = json.dumps(rows, ensure_ascii=False)
        Path('seq').write_text(data)
        Path('report').write_text('{"a":[1,2],"meta":{"version":2},"b":' + data +
                                  ',"c":' + data + ',"tail":"fin","empty":[]}')
        for cmd in ('3', '503'):
            self.compare(cmd, 'seq', '0.body', '3089.id', '03699.k.1', '3699')
            self.compare(cmd, 'report', 'meta.version', 'b.3699.k', 'a', 'b.0200', 'c.1', 'tail')
            self.compare(cmd, 'report', 'a', 'a', 'b', 'c', 'b', 'empty', '--chars', '175')
            self.compare(cmd, 'report', 'c.4000', 'missing', 'b.1', status=1)
        for cmd in ('115', '615'):
            self.compare(cmd, 'report', '-t', '-n3')
            self.compare(cmd, 'report', '-n5')
        self.compare('616', 'report', '-p', 'b', '-ct', '-n2', 'id')
        self.compare('617', 'report', '-p', 'c', '-w', 'id=1024', 'body')

    def test_later_key_removes_earlier_selected_subfields(self):
        Path('dups').write_text(' ' * 132000 + '{"data":[{"k":9}],"data":[{"j":2}]}')
        self.compare('503', 'dups', 'data', 'data.0.k', 'data.0.j', status=1)
        self.compare('115', 'dups', direct=False)

    def test_page_fails_on_broken_trailing_data(self):
        prefix = b'{"rows":[{"id":1},{"id":2}' + b' ' * 140000
        for suffix in (b',]}', b' ,,0]}', b'],"x":01}', b']} trailing', b',"\xff"]}', b']}\0'):
            Path('bad').write_bytes(prefix + suffix)
            for args in [('115', 'bad', 'rows'), ('116', 'bad', '-n1', '-p', 'rows', 'id'),
                         ('617', 'bad', '-p', 'rows', 'id')]:
                self.compare(*args, status=2, direct=False)
        # A comma at the end of the buffer does not close the array.
        Path('bad').write_bytes(b'[{"x":true}' + b' ' * (65535 - len(b'[{"x":true}')) + b',' + b' ' * 65536)
        self.compare('615', 'bad', status=2, direct=False)

    def test_short_preview_counts_full_integer_widths_and_mixed_unicode(self):
        row = [0, -1, 2**63 - 1, -2**63, 2**64 - 1, 1.0, -0.0, True, False, None,
               'abc', 'é', '漢字', '🧾', '\n\x11\\"']
        Path('wide').write_text(json.dumps({'a': [row] * 1700}, ensure_ascii=False))
        for n in (1, 3, 14, 20, 84, 1015):
            self.compare('503', 'wide', 'a', '--chars', str(n), direct=False)

    def test_long_log_pages_match_python_beyond_the_first_window(self):
        # Unselected 64-bit integers past the first window need the selective reader.
        direct = b'libyyjson' in BINARY.read_bytes()
        extras = [',"wide":18446744073709551615', r',"id":"late\t","item":{"name":null}',
                  ',"deep":' + '[' * 200 + ']' * 200, r',"it\u0065m":[0.00000015,-0.0,"\ud83c\udf19"]', '']
        lines = []
        for i in range(1500):
            line = json.dumps({'id': i, 'item': {'name': f'job 🌙 {i}', 'took': i / 8}, 'pad': 'x' * 200},
                              ensure_ascii=i % 2 == 0)
            # Both ends hold more than one 64 KiB window of plain records.
            lines.append(line[:-1] + extras[i % 5] + '}' if 400 <= i < 1100 else line)
        Path('long.jsonl').write_text('\r\n\n'.join(lines))
        # Keep plain output below the preview limit, which would include a random log path.
        for flag in ('-n750', '-tn750'):
            self.compare('116', 'long.jsonl', 'id', flag, direct=direct)
        for flags in (['-n1200'], ['-tn1200'], ['-n5000', '--chars', '24'], ['-tn5000', '--chars', '24']):
            self.compare('616', 'long.jsonl', 'id', 'item.name', 'item', *flags, direct=direct)
        self.compare('616', 'long.jsonl', 'id', 'wide', '-n1200', direct=False)
        lines[700] = r'{"id":"a\u0000b","\u0000":1}'
        Path('long.jsonl').write_text('\n'.join(lines))
        self.compare('616', 'long.jsonl', 'id', 'item', '-tn1200', direct=False)
        lines[900] = '{"id":01}'
        Path('long.jsonl').write_text('\n'.join(lines))
        for number in ('116', '616'):
            self.compare(number, 'long.jsonl', 'id', '-n800', direct=False)
            self.compare(number, 'long.jsonl', 'id', '-n1200', status=2, direct=False)

    def test_large_previews_and_unicode_cell_limits(self):
        text = '\x0f\x1f\\u000F\naé🌙' + '資料da🎶' * 9000
        Path('long').write_text(json.dumps({'s': text, 'rows': [{'s': text}]}, ensure_ascii=False))
        for number in ('3', '503'):
            self.compare(number, 'data', 'items', 'items.100.info', '--chars', '70')
            for limit in (1, 5, 9, 16, 21, 37, 90):
                self.compare(number, 'long', 's', '--chars', str(limit))
        for number in ('116', '616'):
            self.compare(number, 'long', '-p', 'rows', 's', '--chars', '39')
            self.compare(number, 'data', '-p', 'items', 'owner.name', 'info', '--chars', '7')
            self.compare(number, 'data', '-p', 'items', 'owner.name', '--chars', '8', '-n1')

    def test_oversized_selected_objects_with_duplicate_keys_keep_the_last_value(self):
        Path('dups').write_text('{"v":[{"code":"stale","code":"right","pad":"' + 'z'*90000 + '"}]}')
        for number in ('3', '503'):
            self.compare(number, 'dups', 'v', '--chars', '32')

    def test_wide_preview_preserves_first_key_order_and_last_values_in_each_batch(self):
        row = json.dumps({f'key{i}': [i, 'é', i % 2 == 0] for i in range(72)}, ensure_ascii=False)
        # Escaped and literal spellings name the same field. Its shorter
        # replacement changes both the visible prefix and the full length.
        row = row[:-1] + r',"key\u0031":null,"key0":"🌙","key0":7,"key62":{"x":0,"x":3}}'
        Path('many').write_text('{"v":[' + ','.join([row] * 210) + '],"tail":123}')
        for number in ('3', '503'):
            self.compare(number, 'many', 'v', 'tail', '--chars', '109')
        self.compare('503', 'many', 'v', 'v.209.key62.x', 'v.155.key0', '--chars', '2105')

    def test_preview_truncation_tracks_changes_in_wide_row_layouts(self):
        def row(n, change=False):
            return json.dumps({('m\n🐚' if change and i == 14 else f'col{i}'): i for i in range(n)})

        group = [row(96), row(96), row(63), row(63, True), row(63, True), row(17), row(16),
                 row(97), row(96), row(96)[:-1] + ',"col2":true}', row(2)]
        Path('wide').write_text('{"rows":[' + ','.join(group * 60) + ']}')
        for n in ('1', '157', '3721'):
            self.compare('503', 'wide', 'rows', '--chars', n)

    def test_preview_length_follows_row_keys_and_escapes_across_batches(self):
        group = [
            r'{"a":1,"\u00e9":2,"\t":3}', r'{"a":-10,"é":true,"\t":"☃"}',
            r'{"a":1,"é":2,"a":3}', r'{"a":[],"é":0,"more":false}', r'{}',
            r'{"more":"🧶","a":null,"é":{"x":1}}', r'{"more":1,"a":[1,2],"é":"\\\""}',
        ]
        Path('events').write_text('{"rows":[' + ','.join(group * 1200) + ']}')
        self.compare('503', 'events', 'rows', '--chars', '11')
        self.compare('3', 'events', 'rows', '--chars', '82')

    def test_real_values_filters_and_grouping_follow_python(self):
        values = [-0.0, 0, 0.0, 1, 1.0, 0.0001, 0.00001, 1e-6, 1e-7,
                  1e15, 1e16, -1.2222222222222222e17, 1e21,
                  5e-324, 2.2250738585072014e-308, 1.7976931348623157e308]
        rows = [dict(n=k, v=v) for k, v in enumerate(values)]
        for pad in (0, 40000):
            Path('numbers').write_text(' ' * pad + json.dumps({'data': values, 'rows': rows}))
            self.compare('503', 'numbers', 'data', 'data.0', 'data.11', direct=False)
            self.compare('116', 'numbers', '-p', 'rows', '-n20', 'v', direct=False)
            self.compare('617', 'numbers', '-p', 'rows', 'v', direct=False)
            for wanted in ('-0.0', '1e-05', '1e+16', '5e-324'):
                self.compare('616', 'numbers', '-p', 'rows', '-w', 'v=' + wanted, 'n', 'v', direct=False)
        Path('log.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows) * 200)
        self.compare('117', 'log.jsonl', 'v', direct=False)
        self.compare('616', 'log.jsonl', '-ct', '-w', 'v=1e-05', 'n', 'v', direct=False)

    def test_preview_counts_control_characters_escapes_and_real_exponents(self):
        value = [{'🧭': '"\\資料' + ''.join(map(chr, range(32))),
                  'x': [0.00001, -0.0, 1e20, True, None]}] * 600
        Path('all').write_text(json.dumps({'rows': value}, ensure_ascii=False))
        for limit in (1, 4, 7, 10, 12, 18, 33, 99, 180, 199, 230, 5001):
            self.compare('503', 'all', 'rows', '--chars', str(limit), direct=False)
