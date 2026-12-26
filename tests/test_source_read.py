import concurrent.futures
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / "build/cops-read"
HANDLE = re.compile(rb"@[1-9][0-9]*(?::[1-9][0-9]*-[1-9][0-9]*)?\n")


@unittest.skipUnless(sys.platform.startswith('linux'), 'build/cops-read requires Linux')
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

    def test_agent_alias_is_explicit_and_preserves_existing_names(self):
        bindir = self.root / "agent bin"
        command = ["make", "-s", "install-reader", f"BINDIR={bindir}"]
        for _ in range(2):
            subprocess.run(command, cwd=ROOT, capture_output=True, check=True)
        alias = bindir / "r"
        self.assertEqual(alias.resolve(), READER)
        alias.unlink()
        alias.symlink_to(self.root / "absent")
        self.assertNotEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
        self.assertEqual(alias.readlink(), self.root / "absent")
        alias.unlink()
        alias.write_bytes(b"unrelated")
        self.assertNotEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
        self.assertEqual(alias.read_bytes(), b"unrelated")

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

    def test_same_path_atomic_replacement_and_new_line(self):
        self.read(self.file)
        old = self.file.read_bytes()
        self.lines[4] = b"new source\n"
        new = self.root / "editor-temp"
        new.write_bytes(b"".join(self.lines))
        new.replace(self.file)
        projected = self.read(self.file)
        self.assertIn(b"@1:1-4\nnew source\n@1:6-20\n", projected)
        self.assertEqual(self.expand(projected), self.file.read_bytes())
        self.assertEqual(self.read("@1"), old)

    def test_literal_handles_in_nontext_ranges(self):
        before = self.read(self.file)
        for data in (b"@1\ncaf\xe9\n", b"@1:3-7\r\n\0"):
            self.file.write_bytes(data)
            result = self.invoke(self.file, 1, 1)
            self.assertEqual(result.stdout, data.splitlines(keepends=True)[0])
            self.assertEqual(result.stderr, b"cops-read: literal handles; raw stdout\n")
            self.assertEqual(self.invoke(self.file, 1, 1, session=False).stderr, b"")
        self.file.write_bytes(b"@1\0junk\n@1\n")
        result = self.invoke(self.file, 1, 1)
        self.assertEqual((result.stdout, result.stderr), (b"@1\0junk\n", b""))
        self.assertEqual(self.read("@1"), before)

    def test_literal_handles_accept_the_same_padding_as_lookups(self):
        original = self.read(self.file)
        padded = "@" + "0" * 78 + "1:" + "0" * 80 + "1-" + "0" * 80 + "2"
        self.assertEqual(self.read(padded), b"".join(original.splitlines(keepends=True)[:2]))
        data = (padded + "\n").encode()
        self.file.write_bytes(data)
        result = self.invoke(self.file)
        self.assertEqual((result.stdout, result.stderr), (data, b"cops-read: literal handles; raw stdout\n"))

    def test_streamed_literal_handles(self):
        warning = b"cops-read: literal handles; raw stdout\n"
        padded = b"@" + b"0" * 33000
        for data, bounds, want, expected in [
                (padded, [], padded, b""),
                (padded + b"1", [], padded + b"1", warning),
                (b"\0\n@1", [], b"\0\n@1", warning),
                (b"@1\n@1:3-7\r\n", [], b"@1\n@1:3-7\r\n", warning),
                (b"@1\nnormal\n", ["1", "1"], b"@1\n", warning),
                (b"@1\n@1\0junk\nprefix@1\n@1:7-3\n", ["2"], b"@1\0junk\nprefix@1\n@1:7-3\n", b"")]:
            result = subprocess.run([READER, "/dev/stdin", *bounds], input=data, capture_output=True,
                                    env=dict(os.environ, COPS_READ_SESSION=str(self.session)),
                                    check=True, timeout=5)
            self.assertEqual((result.stdout, result.stderr), (want, expected))
        # Split just after '@1' across the reader's 32 KiB buffers.
        for suffix, expected in [(b":3-7\r\n", warning), (b"more\n", b"")]:
            with self.file.open("wb") as f:
                f.write(b"x" * 32765 + b"\n@1" + suffix)
                f.truncate(1024 * 1024 + 1)
            result = self.invoke(self.file, 2, 2)
            self.assertEqual((result.stdout, result.stderr), (b"@1" + suffix, expected))
        self.assertFalse(list(self.session.iterdir()))

    def test_literal_handles_stay_raw_and_preserve_latest_change(self):
        before = self.file.read_bytes()
        self.read(self.file)
        for literal in (b"@1\n", b"@1:3-7\r\n", b"@2"):
            self.lines[-1] = literal
            self.file.write_bytes(b"".join(self.lines))
            result = self.invoke(self.file)
            self.assertEqual(result.stdout, self.file.read_bytes())
            self.assertIn(b"raw stdout", result.stderr)
        self.file.write_bytes(before)
        rendered = self.invoke(self.file)
        self.assertEqual(rendered.stderr, b"")
        self.assertIn(before.splitlines(keepends=True)[-1], rendered.stdout)
        self.assertEqual(self.expand(rendered.stdout), before)

    def test_shifted_partial_extent_uses_original_coordinates(self):
        self.assertEqual(self.read(self.file, 5, 19), b"".join(self.lines[4:19]))
        inserted = b"new first line\n" * 4
        self.file.write_bytes(inserted + b"".join(self.lines))
        self.assertEqual(self.read(self.file, 11, 20), b"@1:7-16\n")
        self.assertEqual(self.read("@1:7-16"), b"".join(self.lines[6:16]))
        self.lines[0] = b"unseen updated line\n"
        self.file.write_bytes(inserted + b"".join(self.lines))
        output = self.read(self.file)
        self.assertTrue(output.startswith(inserted + b"".join(self.lines[:4])))
        self.assertIn(self.lines[-1], output)
        self.assertEqual(self.expand(output), self.file.read_bytes())

    def test_dense_code_uses_short_references_without_whitespace(self):
        code = (b'call(api.jobs[1].task.result,client.get(index),logger.flush())\n'
                b'call(api.jobs[2].task.result,client.get(index),logger.flush())\n')
        self.file.write_bytes(code + b'end\n')
        self.assertEqual(self.read(self.file), code + b'end\n')
        repeated = self.read(self.file, 1, 2)
        self.assertEqual(repeated, b'@1:1-2\n')
        self.assertEqual(self.expand(repeated), code)

    def test_short_moved_function_and_changed_neighbors(self):
        fn = (b'def size(item):\n'
              b'    total = sum(p.width for p in item.parts)\n'
              b'    return max(total, item.min_width)\n')
        self.file.write_bytes(b'# old\n' + fn + b'# last\n')
        self.assertEqual(self.read(self.file, 2, 4), fn)
        updated = b'import sys\n# now\n' + fn + b'# changed\n'
        self.file.write_bytes(updated)
        moved = self.read(self.file)
        self.assertEqual(moved, b'import sys\n# now\n@1\n# changed\n')
        self.assertEqual(self.expand(moved), updated)

    def test_shifted_two_line_code_at_byte_floor(self):
        code = b'left = load(first, key)\nright = load(last, key)\n'
        self.assertEqual(len(code), 48)
        self.file.write_bytes(code)
        self.assertEqual(self.read(self.file), code)
        self.file.write_bytes(b'# added\n' + code)
        moved = self.read(self.file, 2, 3)
        self.assertEqual(moved, b'@1\n')
        self.assertEqual(self.expand(moved), code)

    def test_unique_dense_line_moves_but_a_repeated_line_stays_literal(self):
        line = b'result = solve(source, flags, env, retries=2, report=on_error)\n'
        self.file.write_bytes(line)
        self.assertEqual(self.read(self.file), line)
        self.file.write_bytes(b'# new\n' + line)
        moved = self.read(self.file, 2, 2)
        self.assertEqual(moved, b'@1\n')
        self.assertEqual(self.expand(moved), line)
        self.file.write_bytes(b'# new\n' + line * 2)
        self.assertEqual(self.read(self.file, 3, 3), line)

    def test_short_overlapping_move_does_not_split_the_longer_reference(self):
        block = (b'    for path, data in indexed:\n'
                 b'        if not data or (not short and data in seen):\n'
                 b'            continue\n')
        tail = b'        return this_particular_result_from_the_cache\n'
        original = block + b'        if missing:\n            continue\n' + tail
        self.file.write_bytes(original)
        self.read(self.file)
        changed = b'# header\n' + block + tail
        self.file.write_bytes(changed)
        moved = self.read(self.file)
        self.assertIn(b'@1:1-3\n', moved)
        self.assertEqual(self.expand(moved), changed)

    def test_moved_line_surrounded_by_changed_lines_does_not_split_a_reference(self):
        line = b'result = solve(source, flags, env, retries=2, report=on_error)\n'
        self.file.write_bytes(b'# old\n# first\n' + line + b'# last\n')
        self.read(self.file)
        updated = b'# new\n' + line + b'# end\n'
        self.file.write_bytes(updated)
        moved = self.read(self.file)
        self.assertEqual(moved, b'# new\n@1:3-3\n# end\n')
        self.assertEqual(self.expand(moved), updated)

    def test_shifted_short_ranges_stay_raw_when_ambiguous_or_cheap(self):
        code = b'left = load(first, key)\nright = load(last, key)\n'
        self.file.write_bytes(code * 2)
        self.assertEqual(self.read(self.file, 1, 2), code)
        self.file.write_bytes(b'# added\n' + code)
        self.assertEqual(self.read(self.file, 2, 3), code)
        self.file.write_bytes(b'# added\n' * 2 + code * 2)
        self.assertEqual(self.read(self.file, 3, 4), code)

        cheap = b'-' * 24 + b'\n' + b'=' * 24 + b'\n'
        self.file.write_bytes(cheap)
        self.assertEqual(self.read(self.file), cheap)
        self.file.write_bytes(b'# added\n' + cheap)
        self.assertEqual(self.read(self.file, 2, 3), cheap)

    def test_runs_of_punctuation_are_cheaper_as_source(self):
        data = (b'-' * 64 + b'\n') * 2
        self.file.write_bytes(data)
        self.assertEqual(self.read(self.file), data)
        self.assertEqual(self.read(self.file), data)

    def test_moved_range_can_join_many_smaller_reads(self):
        original = [f'source line {i} with several words and a distinct number\n'.encode() for i in range(320)]
        self.file.write_bytes(b''.join(original))
        self.read(self.file)
        lines = [b'# inserted\n', *original]
        self.file.write_bytes(b''.join(lines))
        for start in range(1, len(lines), 40):
            self.read(self.file, start, start + 39)
        lines[160] = b'# changed\n'
        self.file.write_bytes(b''.join(lines))
        result = self.read(self.file)
        self.assertEqual(self.expand(result), self.file.read_bytes())
        self.assertIn(lines[160], result)
        self.assertLessEqual(len(result.splitlines()), 4)

    def test_successive_edits_reference_only_the_newest_version(self):
        lines = [f"    value_{i} = compute_{i}(alpha, beta, gamma)  # step {i}\n".encode()
                 for i in range(1, 121)]
        self.file.write_bytes(b"".join(lines))
        self.assertEqual(self.read(self.file), b"".join(lines))
        # Each insertion shifts everything below it relative to all older versions.
        for version, at in enumerate((10, 40, 70, 100), 1):
            total = len(lines)
            inserted = f"    check_{version}(x)\n".encode()
            lines.insert(at, inserted)
            self.file.write_bytes(b"".join(lines))
            projected = self.read(self.file)
            self.assertEqual(projected, f"@{version}:1-{at}\n".encode() + inserted +
                             f"@{version}:{at + 1}-{total}\n".encode())
            self.assertEqual(self.expand(projected), b"".join(lines))
        lines[110] = b"    changed\n"
        self.file.write_bytes(b"".join(lines))
        self.assertEqual(self.read(self.file), b"@5:1-110\n    changed\n@5:112-124\n")
        del lines[60:65]
        self.file.write_bytes(b"".join(lines))
        projected = self.read(self.file)
        self.assertEqual(projected, b"@6:1-60\n@6:66-124\n")
        self.assertEqual(self.expand(projected), b"".join(lines))

    def test_older_version_supplies_lines_missing_from_the_newest(self):
        self.read(self.file)
        inserted = b"new first line\n" * 4
        self.file.write_bytes(inserted + b"".join(self.lines))
        self.assertEqual(self.read(self.file, 13, 20), b"@1:9-16\n")
        # The newest record covers just the middle of the older moved block.
        self.assertEqual(self.read(self.file), inserted + b"@1\n")
        # Remove nine lines, then restore them at another offset.
        self.file.write_bytes(b"".join(self.lines[:6] + self.lines[15:]))
        self.read(self.file)
        self.file.write_bytes(b"restored\n" + b"".join(self.lines))
        self.assertEqual(self.read(self.file), b"restored\n@3:5-24\n")

    def test_ambiguous_old_or_new_locations_never_supply_moved_lines(self):
        block = self.lines[:12]
        self.file.write_bytes(b"".join(block * 2))
        self.read(self.file, 1, 12)
        self.assertEqual(self.read(self.file, 13, 24), b"".join(block))
        # The earlier delivered block was duplicated in its full source.
        self.file.write_bytes(b"insert\n" * 25 + b"".join(block))
        self.assertEqual(self.read(self.file, 26, 37), b"".join(block))
        # It is now unique in the previous source, but duplicated again in the new one.
        self.file.write_bytes(b"insert\n" * 40 + b"".join(block * 2))
        self.assertEqual(self.read(self.file, 41, 52), b"".join(block))

    def test_repetitive_input_stays_raw_outside_requested_extent(self):
        self.file.write_bytes(b"x y\n" * 60000)
        self.read(self.file, 1, 25000)
        result = self.read(self.file, 35001, 50000)
        self.assertEqual(result, b"x y\n" * 15000)

    def test_private_session_inheriting_setgid(self):
        self.session.chmod(0o2700)
        if self.session.stat().st_mode & 0o2000 == 0:
            self.skipTest("filesystem clears setgid on this directory")
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        self.assertEqual(self.read(self.file), b"@1\n")
        history = self.session / "source-history-v1"
        self.assertEqual(history.stat().st_mode & 0o7777, 0o600)
        self.session.chmod(0o2750)
        self.assertEqual(self.read(self.file), self.file.read_bytes())
        self.assertNotEqual(self.invoke("@1", check=False).returncode, 0)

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

    def test_complete_line_required_at_end_of_prefix(self):
        self.read(self.file)
        partial = b"".join(self.lines[:9]) + self.lines[9][:-5]
        self.file.write_bytes(partial)
        changed = self.read(self.file, 1, 10)
        self.assertIn(self.lines[9][:-5], changed)
        self.assertEqual(self.expand(changed), partial)
        self.assertEqual(self.read(self.file), b"@2\n")
        self.assertEqual(self.read("@2"), partial)

    def test_unicode_and_controls_across_scan_boundaries(self):
        prefix = b"words words words\r\n\t\f" * 600
        valid = prefix + b"a" * (31 - len(prefix) % 32) + "🍂".encode() + b"z" * 129
        self.file.write_bytes(valid)
        self.assertEqual(self.read(self.file), valid)
        self.assertEqual(self.read(self.file), b"@1\n")
        for i, bad in enumerate((b"\x00", b"\x0b", b"\x7f", b"\x80", b"\xc0\xaf", b"\xed\xa0\x80",
                                 b"\xf4\x90\x80\x80", b"\xf0\x9f")):
            with self.subTest(bad=bad):
                body = prefix + b"a" * (31 + i - len(prefix) % 32) + bad + b"z" * 256
                self.file.write_bytes(body)
                self.assertEqual(self.read(self.file), body)
                self.assertEqual(self.read(self.file), body)
        self.assertNotEqual(self.invoke("@2", check=False).returncode, 0)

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
