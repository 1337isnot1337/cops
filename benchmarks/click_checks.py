"""Independent process-level checks for the Click maintenance brief; run outside the worktree."""
import io
import os
from pathlib import Path
import random
import stat
import sys
import tempfile
import tracemalloc
import unittest

sys.path.insert(0, sys.argv.pop(1))
SEED = sys.argv.pop(1)

import click
from click.testing import CliRunner


class AtomicOutput(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.rng = random.Random(f"click-atomic/{SEED}/{self.id()}")
        self.path = self.root / f"result-{self.rng.getrandbits(48):012x}"
        self.data = self.rng.randbytes(91)

    def regular(self, content):
        self.path.write_bytes(content)
        self.path.chmod(0o640)
        os.utime(self.path, ns=(1000000000000000000, 1000000000000000000))
        return self.path.stat()

    def signature(self):
        info = self.path.stat()
        return info.st_dev, info.st_ino, info.st_mtime_ns

    def writer(self, mode="wb", lazy=False, **kwargs):
        return click.open_file(self.path, mode, lazy=lazy, atomic="if-changed", **kwargs)

    def test_same_bytes_keep_identity_and_mtime(self):
        for lazy in (True, False):
            for mode in ("wb", "w"):
                with self.subTest(mode=mode, lazy=lazy):
                    text = f"café 雪 {self.data.hex()}"
                    encoded = text.encode("utf-16-le")
                    self.regular(encoded)
                    before = self.signature()
                    kwargs = {"encoding": "utf-16-le"} if mode == "w" else {}
                    with self.writer(mode, lazy, **kwargs) as stream:
                        stream.write(text if mode == "w" else encoded)
                    self.assertEqual(self.path.read_bytes(), encoded)
                    self.assertEqual(self.signature(), before)

    def test_changed_file_is_staged_and_replaced(self):
        before = self.regular(self.data)
        alias = self.root / "old-inode"
        os.link(self.path, alias)
        replacement = self.data[:-1] + bytes([self.data[-1] ^ 1])
        stream = self.writer()
        stream.write(replacement)
        stream.flush()
        self.assertEqual(self.path.read_bytes(), self.data)
        stream.close()
        stream.close()
        self.assertEqual(self.path.read_bytes(), replacement)
        self.assertEqual(alias.read_bytes(), self.data)
        self.assertNotEqual(self.path.stat().st_ino, before.st_ino)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        self.assertEqual(set(self.root.iterdir()), {self.path, alias})

    def test_empty_existing_and_missing(self):
        with self.writer() as stream:
            stream.write(b"")
            self.assertFalse(self.path.exists())
        self.assertEqual(self.path.read_bytes(), b"")
        before = self.signature()
        with self.writer() as stream:
            stream.write(b"")
        self.assertEqual(self.signature(), before)

    def test_unopened_lazy_writer(self):
        self.writer(lazy=True).close()
        with self.writer(lazy=True):
            pass
        self.assertEqual(list(self.root.iterdir()), [])

    def test_direct_exception_discards_existing_and_missing(self):
        for exists in (True, False):
            for lazy in (False, True):
                with self.subTest(exists=exists, lazy=lazy):
                    if exists:
                        self.regular(self.data)
                        before = self.signature()
                    else:
                        self.path.unlink(missing_ok=True)
                    with self.assertRaisesRegex(RuntimeError, "abort"):
                        with self.writer(lazy=lazy) as stream:
                            stream.write(b"new")
                            raise RuntimeError("abort")
                    stream.close()
                    if exists:
                        self.assertEqual(self.path.read_bytes(), self.data)
                        self.assertEqual(self.signature(), before)
                    self.assertEqual(list(self.root.iterdir()), [self.path] if exists else [])

    def test_command_parameter_completion(self):
        for lazy in (False, True):
            for outcome in ("return", "exit0", "exit2", "exception", "click-error"):
                with self.subTest(lazy=lazy, outcome=outcome):
                    self.regular(self.data)
                    before = self.signature()

                    @click.command()
                    @click.option("--out", type=click.File("w", lazy=lazy, atomic="if-changed", encoding="utf-8"))
                    @click.pass_context
                    def cmd(ctx, out):
                        out.write("café")
                        if outcome.startswith("exit"):
                            ctx.exit(int(outcome[-1]))
                        if outcome == "exception":
                            raise RuntimeError("user callback")
                        if outcome == "click-error":
                            raise click.ClickException("user callback")

                    result = CliRunner().invoke(cmd, ["--out", str(self.path)])
                    self.assertEqual(result.exit_code, {"exit2": 2, "exception": 1, "click-error": 1}.get(outcome, 0))
                    if outcome in ("return", "exit0"):
                        self.assertEqual(self.path.read_bytes(), "café".encode())
                    else:
                        self.assertEqual(self.path.read_bytes(), self.data)
                        self.assertEqual(self.signature(), before)
                    self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_reserved_stream_ownership(self):
        supplied = io.BytesIO()
        with click.Context(click.Command("owner")) as ctx:
            out = click.File("wb", atomic="if-changed").convert(supplied, None, ctx)
            out.write(self.data)
        self.assertEqual(supplied.getvalue(), self.data)

        @click.command()
        @click.argument("out", type=click.File("w", atomic="if-changed"))
        def cmd(out):
            out.write("first")
            with click.open_file("-", "w", atomic="if-changed") as standard:
                standard.write("second")
            click.echo("third", nl=False)

        result = CliRunner().invoke(cmd, ["-"])
        self.assertEqual((result.exit_code, result.stdout), (0, "firstsecondthird"))

    def test_symlink_preserves_target_conventions(self):
        dest = self.root / "real"
        self.regular(self.data)
        self.path.rename(dest)
        self.path.symlink_to(dest.name)
        with self.writer() as stream:
            stream.write(b"through link")
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(dest.read_bytes(), b"through link")
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o640)

    def test_publication_failure_cleans_staged_file(self):
        self.regular(self.data)
        stream = self.writer()
        stream.write(b"new bytes")
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(OSError):
            stream.close()
        stream.close()
        self.assertTrue(self.path.is_dir())
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_boolean_modes(self):
        before = self.regular(self.data)
        with click.open_file(self.path, "wb", atomic=True) as stream:
            stream.write(self.data)
        self.assertNotEqual(self.path.stat().st_ino, before.st_ino)
        with click.open_file(self.path, "wb", atomic=False) as stream:
            stream.write(b"immediate")
            stream.flush()
            self.assertEqual(self.path.read_bytes(), b"immediate")

    def test_memory_bounded_for_large_equal_and_late_difference(self):
        chunk = self.rng.randbytes(65536)
        # Compare two increasing sizes. Allow 3 MiB of interpreter/buffer variance.
        # A fixed-size streaming comparator may choose larger chunks and still qualify.
        def compare(blocks, different):
            with self.path.open("wb") as original:
                for _ in range(blocks):
                    original.write(chunk)
            before = self.signature()
            stream = self.writer()
            for _ in range(blocks - 1):
                stream.write(chunk)
            last = chunk[:-1] + bytes([chunk[-1] ^ 1]) if different else chunk
            stream.write(last)
            tracemalloc.start()
            try:
                stream.close()
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            with self.path.open("rb") as output:
                output.seek(-len(chunk), 2)
                self.assertEqual(output.read(), last)
            if not different:
                self.assertEqual(self.signature(), before)
            return peak
        for different in (False, True):
            small = compare(128, different)
            large = compare(512, different)
            self.assertLessEqual(large, small + (3 << 20))


if __name__ == "__main__":
    unittest.main()
