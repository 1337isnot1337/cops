"""Token accounting reuses its JSON codecs without changing what it accepts or counts."""
from collections import Counter
import io
import json
import sys
import unittest
from unittest.mock import patch

import cops
from cops_tokens import read_log


def exec_log(turns, thread='thread', text='build log\n'):
    """A Codex exec export with two small events around one command per turn."""
    rows = [dict(type='thread.started', thread_id=thread)]
    for i in range(turns):
        item = dict(id=f'item_{i}', type='command_execution', command='11 src/app.py 1 20')
        rows += [dict(type='turn.started'), dict(type='item.started', item=dict(item, status='in_progress')),
                 dict(type='item.completed', item=dict(item, status='completed', exit_code=0, aggregated_output=text)),
                 dict(type='turn.completed', usage=dict(input_tokens=90, cached_input_tokens=50,
                                                        cache_write_input_tokens=5, output_tokens=10))]
    return b''.join(json.dumps(row).encode() + b'\n' for row in rows)


def read(data, seen=None):
    return read_log(io.BytesIO(data), 1, {}, set() if seen is None else seen, {}, {})


class TracePerfTests(unittest.TestCase):
    def test_codecs_are_not_rebuilt_for_each_event(self):
        def built(turns):
            with (patch.object(json, 'JSONDecoder', wraps=json.JSONDecoder) as decoder,
                  patch.object(json, 'JSONEncoder', wraps=json.JSONEncoder) as encoder):
                read(data[turns])
            return decoder.call_count, encoder.call_count

        data = {turns: exec_log(turns) for turns in (1, 50)}
        self.assertEqual(built(1), built(50))

    def test_totals_and_breakdown(self):
        counts = Counter(calls=40, command_execution=40, commands_with_text=40, **{'11': 40})
        self.assertEqual(read(exec_log(40)), ('codex-exec', (3600, 2000, 400, 200), False, counts))

    def test_repeated_invocation_matches_after_reordering_keys_and_escapes(self):
        # A lone surrogate is valid JSON but cannot be encoded as strict UTF-8.
        data = exec_log(3, text='caf\u00e9 \u2713 \ud800\n')
        other = b'\r\n \t\r\n'.join(json.dumps(json.loads(line), sort_keys=True, separators=(',', ':')).encode()
                                    for line in data.splitlines())
        seen = set()
        self.assertEqual(read(data, seen), read(exec_log(3), seen))
        with self.assertRaisesRegex(cops.CopsError, 'repeated Codex invocation'):
            read(other, seen)

    def test_malformed_line_after_valid_events(self):
        good = exec_log(2)
        line = good.count(b'\n') + 1
        for bad in (b'{"type":"note","type":"note"}', b'{"type":"note","x":[{"a":1,"a":1}]}',
                    b'\xef\xbb\xbf{"type":"note"}', b'{"type":"note"} {}', b'{"type":"note"',
                    b'{"type":"note","x":"\xff"}', b'\x00', b'\xc2\xa0'):
            with self.subTest(bad=bad), self.assertRaises(cops.CopsError) as error:
                read(good + bad + b'\n' + good)
            self.assertEqual(str(error.exception), f'input 1, line {line}: invalid or conflicting usage record')

    def test_blank_lines_keep_their_place_in_line_numbers(self):
        blank = b'\n \t\r\n\x0b\x0c\n'
        good = exec_log(1)
        self.assertEqual(read(blank + good + blank), read(good))
        with self.assertRaisesRegex(cops.CopsError, 'line 4: '):
            read(blank + b'{\n')


if __name__ == '__main__':
    # Write a fixture for timing: PYTHONPATH=. python tests/test_trace_perf.py TURNS > run.jsonl
    if len(sys.argv) == 2 and sys.argv[1].isdigit():
        sys.stdout.buffer.write(exec_log(int(sys.argv[1])))
    else:
        unittest.main()
