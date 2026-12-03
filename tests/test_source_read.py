import concurrent.futures
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / "build/cops-read"
HANDLE = re.compile(rb"@[1-9][0-9]*(?::[1-9][0-9]*-[1-9][0-9]*)?\n")


class SourceReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["make", "-s", "build/cops-read"], cwd=ROOT, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.session = self.root / "session"
        self.session.mkdir(mode=0o700)
        self.file = self.root / "source File"
        self.lines = [f"{i} these distinct words verify the exact content of a source line\r\n".encode()
                      for i in range(20)]
        self.lines[-1] = self.lines[-1].rstrip()
        self.file.write_bytes(b"".join(self.lines))

    def invoke(self, *args, session=True, check=True, stdout=subprocess.PIPE):
        env = {k: v for k, v in os.environ.items() if k != "COPS_READ_SESSION"}
        if session:
            env["COPS_READ_SESSION"] = str(self.session)
        return subprocess.run([READER, *map(str, args)], env=env, stdout=stdout,
                              stderr=subprocess.PIPE, check=check)

    def read(self, *args, **kw):
        return self.invoke(*args, **kw).stdout

    def expand(self, projection):
        return b"".join(self.read(line.rstrip().decode()) if HANDLE.fullmatch(line) else line
                        for line in projection.splitlines(keepends=True))

    def test_no_memory_and_range_boundaries(self):
        for bounds, want in [((), self.lines), ((1, 1), self.lines[:1]), ((18,), self.lines[17:]),
                             ((6, 9), self.lines[5:9]), ((20, 22), self.lines[-1:]), ((21,), [])]:
            self.assertEqual(self.read(self.file, *bounds, session=False), b"".join(want))
        for bounds in [(0,), ("2oops",), ("-1",), (2, 1), ("18446744073709551616",)]:
            self.assertEqual(self.invoke(self.file, *bounds, check=False).returncode, 2)
        self.assertNotEqual(self.invoke(self.root / "missing", check=False).returncode, 0)
        self.assertFalse(list(self.session.iterdir()))

    def test_roundtrip_same_size_changes_and_reverts(self):
        before = self.file.read_bytes()
        self.assertEqual(self.read(self.file), before)
        first_handle = self.read(self.file)
        self.assertRegex(first_handle, rb"^@1\n$")
        mtime = self.file.stat().st_mtime_ns
        self.lines[10] = self.lines[10].replace(b"these", b"THOSE")
        self.file.write_bytes(b"".join(self.lines))
        os.utime(self.file, ns=(mtime, mtime))
        changed = self.read(self.file)
        self.assertIn(self.lines[10], changed)
        self.assertEqual(self.expand(changed), self.file.read_bytes())
        self.file.write_bytes(before)
        reverted = self.read(self.file)
        self.assertIn(before.splitlines(keepends=True)[10], reverted)
        self.assertEqual(self.expand(reverted), before)
        self.file.unlink()
        self.assertEqual(self.read("@1"), before)
        self.assertNotEqual(self.invoke("@1:2-99", check=False).returncode, 0)

    def test_intersecting_reads_original_line_offsets(self):
        self.assertEqual(self.read(self.file, 3, 13), b"".join(self.lines[2:13]))
        self.assertEqual(self.read(self.file, 3, 13), b"@1\n")
        extended = self.read(self.file, 9, 17)
        self.assertTrue(extended.startswith(b"@1:9-13\n"))
        self.assertEqual(extended.splitlines(keepends=True)[1:], self.lines[13:17])
        self.assertEqual(self.expand(extended), b"".join(self.lines[8:17]))
        self.assertEqual(self.read(self.file, 1, 2), b"".join(self.lines[:2]))
        self.assertEqual(self.read(self.file, 18), b"".join(self.lines[17:]))

    def test_other_files_or_session_never_supply_context(self):
        self.read(self.file)
        other = self.root / "other"
        other.write_bytes(self.file.read_bytes())
        self.assertEqual(self.read(other), self.file.read_bytes())
        self.session = self.root / "new-session"
        self.session.mkdir(mode=0o700)
        self.assertEqual(self.read(self.file), self.file.read_bytes())

    def test_private_cache_and_fail_open(self):
        self.session.chmod(0o750)
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        self.assertFalse(list(self.session.iterdir()))
        self.session.chmod(0o700)
        real = self.session
        self.session = self.root / "alias"
        self.session.symlink_to(real, target_is_directory=True)
        self.read(self.file)
        self.assertFalse(list(real.iterdir()))
        self.session = real
        target = self.root / "unrelated"
        target.write_text("preserve")
        (real / "source-history-v1").symlink_to(target)
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        self.assertEqual(target.read_text(), "preserve")

    def test_failed_stdout_or_truncated_history(self):
        with open("/dev/full", "wb") as full:
            self.assertNotEqual(self.invoke(self.file, stdout=full, check=False).returncode, 0)
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        with (self.session / "source-history-v1").open("ab") as history:
            history.write(b"partial header")
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        self.assertEqual(self.read("@1"), self.file.read_bytes())

    def test_concurrent_reads_publish_once(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: self.read(self.file), range(12)))
        self.assertEqual(responses.count(self.file.read_bytes()), 1)
        self.assertEqual(responses.count(b"@1\n"), 11)
        self.assertEqual(self.read("@1"), self.file.read_bytes())

    def test_raw_for_binary_large_or_cheap_text(self):
        for body in [b"\0", b"\xff", b"\x1b", b"\xed\xa0\x80", b" " * 160, b"a", b"",
                     b"z" * (2 << 20)]:
            self.file.write_bytes(body)
            self.assertEqual(self.read(self.file), body)
            self.assertEqual(self.read(self.file), body)
        self.file.write_bytes(b"\xff\n" + b"hello\r\n" * 2)
        self.assertEqual(self.read(self.file, 2, 3), b"hello\r\n" * 2)


if __name__ == "__main__":
    unittest.main()
