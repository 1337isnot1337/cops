"""Faster warm index reads must accept and reject exactly the same slots."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import cops_index
sys.path.pop(0)


class IndexReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp.name, COPS_SOURCE_CACHE='1'))
        self.enterContext(patch.object(sys, 'warnoptions', []))

    def shared_slot(self, count):
        """Documents whose digests share one slot, oldest first."""
        found = []
        i = 0
        while len(found) < count:
            data = f'def shared_{i}(): pass\n'.encode()
            if cops_index.sha256(data).digest()[0] == 0:
                cops_index.write(cops_index.location(data), [(f'shared_{i}', 1, 1, '')])
                found.append((data, [(f'shared_{i}', 1, 1, None)]))
            i += 1
        return found

    def test_every_position_in_a_shared_slot_is_found(self):
        documents = self.shared_slot(6)
        for batch in (None, cops_index.Batch()):
            for data, expected in documents:
                self.assertEqual(cops_index.read(cops_index.location(data, batch=batch), 1), expected)
        # An unpublished batch slot is a bytearray rather than bytes.
        extra = b'def extra(): pass\n'
        path, key, current, batch = cops_index.location(documents[0][0], batch=batch)
        key = key[:1] + cops_index.sha256(extra).digest()[1:]
        cops_index.write((path, key, current, batch), [('extra', 1, 1, '')])
        batch.slots[path] = bytearray(batch.slots[path])
        for data, expected in documents:
            self.assertEqual(cops_index.read(cops_index.location(data, batch=batch), 1), expected)

    def test_entry_behind_a_damaged_size_is_a_miss_until_the_next_write(self):
        documents = self.shared_slot(3)
        oldest, expected = documents[0]
        slot = Path(cops_index.location(oldest)[0])
        intact = slot.read_bytes()
        first = int.from_bytes(intact[:2], 'little')
        for size in (0, 65, first - 1, first + 1, len(intact), 65535):
            with self.subTest(size=size):
                slot.write_bytes(size.to_bytes(2, 'little') + intact[2:])
                self.assertIsNone(cops_index.read(cops_index.location(oldest), 1))
                cops_index.write(cops_index.location(oldest), [(expected[0][0], 1, 1, '')])
                self.assertEqual(cops_index.read(cops_index.location(oldest), 1), expected)

    def test_truncated_final_entry_is_a_miss(self):
        oldest = self.shared_slot(3)[0][0]
        slot = Path(cops_index.location(oldest)[0])
        intact = slot.read_bytes()
        start = intact.index(cops_index.sha256(oldest).digest()) - 2
        for end in (len(intact) - 1, start + 66, start + 34):
            slot.write_bytes(intact[:end])
            self.assertIsNone(cops_index.read(cops_index.location(oldest), 1))

    def test_names_and_rows_keep_the_same_validation(self):
        data = b'source'
        cases = {
            b'2 3 plain\n': [('plain', 2, 4, None)],
            b'2 3 Outer.inner f2:9:3\n': [('Outer.inner', 2, 4, b'f2:9:3')],
            '2 1 Café.été\n'.encode(): [('Café.été', 2, 2, None)],
            b'2 1 $state.a$b\n': [('$state.a$b', 2, 2, None)],
            b'1 1 a\n2 1 b v\n': [('a', 1, 1, None), ('b', 2, 2, b'v')],
        }
        for name in (b'', b'.', b'a.', b'.a', b'a..b', b'1a', b'a.1b', b'a-b', b'a\xff'):
            cases[b'2 1 ' + name + b'\n'] = None
        for row in (b'2 1\n', b'x 1 a\n', b'0 1 a\n', b'2 0 a\n', b'9 3 a\n', b'1 1 a\n9 3 b\n'):
            cases[row] = None
        for body, expected in cases.items():
            with self.subTest(body=body):
                cops_index.put(cops_index.location(data), body)
                self.assertEqual(cops_index.read(cops_index.location(data), 10), expected)


if __name__ == '__main__':
    unittest.main()
