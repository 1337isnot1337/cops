"""Integration checks for child capture, watch continuation and numeric dispatch."""
import json
import os
from pathlib import Path
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / 'build/cops'

# Expose the internal result separately from the real child's exit status. A small
# test deadline exercises the same capture code as a 30-second CLI operation.
DRIVER = r'''
#define main cops_main
#include "cops.c"
#undef main
int main(int argc, char **argv) {
    if (argc < 3) return 2;
    struct capture c;
    bool git = getenv("TEST_COPS_GIT") != NULL;
    if (getenv("TEST_COPS_CLOSE_IN")) close(STDIN_FILENO);
    int rc = capture_argv((const char *const *)&argv[2], NULL, git, atoi(argv[1]), &c);
    if (git && (!getenv("GIT_OPTIONAL_LOCKS") || strcmp(getenv("GIT_OPTIONAL_LOCKS"), "1"))) return 3;
    printf("%d %d\n", rc, rc ? 0 : c.status);
    if (fflush(stdout) || rc) return 0;
    int fds[] = {c.out_fd, c.err_fd};
    for (size_t i = 0; i < COUNT(fds); ++i) {
        char chunk[8192];
        ssize_t n;
        while ((n = read(fds[i], chunk, sizeof(chunk))) > 0)
            if (!capture_block(i ? STDERR_FILENO : STDOUT_FILENO, chunk, (size_t)n)) return 2;
        if (n < 0) return 2;
    }
    capture_close(&c);
    return 0;
}
'''


@unittest.skipUnless(BINARY.is_file(), 'build the native CLI with make')
class NativeRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.driver = cls.base / 'capture'
        subprocess.run([*shlex.split(os.environ.get('CC') or 'cc'), '-std=c17', '-I', str(ROOT / 'native'),
                        '-I', str(ROOT / 'build'), '-x', 'c', '-', str(ROOT / 'build/commands.c'),
                        '-o', str(cls.driver)],
                       input=DRIVER.encode(), check=True, capture_output=True)
        cls.python = cls.base / 'python'
        cls.native = cls.base / 'native'
        for path, flags in ((cls.python, []), (cls.native, ['--native'])):
            subprocess.run([ROOT / 'cops.py', 'link', path, *flags], check=True, capture_output=True)

    def capture(self, *args, timeout=2500, **kwargs):
        p = subprocess.run([self.driver, str(timeout), *args], capture_output=True,
                           check=True, timeout=5, **kwargs)
        status, body = p.stdout.split(b'\n', 1)
        return tuple(map(int, status.split())), body, p.stderr

    def test_capture_distinguishes_timeout_and_actual_child_codes(self):
        for code in (0, 2, 124, 127):
            with self.subTest(code=code):
                self.assertEqual(self.capture('/bin/sh', '-c', 'exit "$1"', 'sh', str(code)),
                                 ((0, code), b'', b''))
        self.assertEqual(self.capture(str(self.base / 'missing')), ((256, 0), b'', b''))
        self.assertEqual(self.capture('/bin/sleep', '3', timeout=60), ((124, 0), b'', b''))

    def test_capture_drains_both_streams_and_waits_for_inherited_writers(self):
        script = """import os
for i in range(32):
    os.write(1, b'x\\x00' * 4096)
    os.write(2, b'y\\xff' * 4096)
"""
        self.assertEqual(self.capture(sys.executable, '-c', script, timeout=-1),
                         ((0, 0), b'x\0' * 131072, b'y\xff' * 131072))
        cmd = ['/bin/sh', '-c', '(sleep .15; printf late; printf error >&2) & exit 0']
        self.assertEqual(self.capture(*cmd), ((0, 0), b'late', b'error'))
        self.assertEqual(self.capture(*cmd, timeout=30), ((124, 0), b'', b''))

    def test_capture_matches_python_child_setup(self):
        with tempfile.TemporaryFile() as extra:
            fd = extra.fileno()
            script = """import os, sys
try:
    os.fstat(int(sys.argv[1]))
except OSError:
    print('closed')
else:
    print('open')
"""
            child = [sys.executable, '-c', script, str(fd)]
            expected = subprocess.check_output(child)
            self.assertEqual(self.capture(*child, pass_fds=(fd,)), ((0, 0), expected, b''))
        child = ['/bin/sh', '-c', 'kill -PIPE $$; exit 9']
        expected = subprocess.run(child).returncode
        self.assertEqual(expected, -signal.SIGPIPE)
        self.assertEqual(self.capture(*child, restore_signals=False), ((0, expected), b'', b''))

    def test_capture_defers_unrecognized_executable_format(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'data'
            file.write_bytes(b'ordinary text file\n')
            file.chmod(0o700)
            with self.assertRaises(OSError):
                subprocess.run([file], capture_output=True)
            self.assertEqual(self.capture(file), ((256, 0), b'', b''))
            second = file.parent / 'second'
            second.mkdir()
            (second / 'data').write_text('#!/bin/sh\necho "$@"\n')
            (second / 'data').chmod(0o700)
            env = {**os.environ, 'PATH': os.pathsep.join([temp, str(second)])}
            self.assertEqual(self.capture('data', 'found', env=env),
                             ((0, 0), subprocess.check_output(['data', 'found'], env=env), b''))

    def test_child_environment_is_isolated_with_closed_stdin(self):
        env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '1', 'TEST_COPS_GIT': '1', 'TEST_COPS_CLOSE_IN': '1'}
        result = self.capture('/bin/sh', '-c', 'echo "$GIT_OPTIONAL_LOCKS"; echo message >&2', env=env)
        self.assertEqual(result, ((0, 0), b'0\n', b'message\n'))

    def test_cli_distinguishes_real_git_127_from_missing_git(self):
        with tempfile.TemporaryDirectory() as folder:
            deps = Path(folder)
            git = deps / 'git'
            env = {**os.environ, 'PATH': folder}
            git.write_text('#!/bin/sh\nprintf "fixture exited\\n" >&2\nexit 127\n')
            git.chmod(0o700)
            expected = subprocess.run([sys.executable, self.python / '33'], env=env, capture_output=True)
            actual = subprocess.run([self.native / '33'], env=env, capture_output=True)
            self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                             (2, expected.stdout, expected.stderr))
            git.unlink()
            (deps / 'python3').symlink_to(sys.executable)
            expected = subprocess.run([self.python / '33'], env=env, capture_output=True)
            actual = subprocess.run([self.native / '33'], env=env, capture_output=True)
            self.assertEqual((actual.returncode, actual.stdout, actual.stderr),
                             (2, expected.stdout, expected.stderr))
            self.assertIn(b'No such file', actual.stderr)

    def test_numeric_dispatch_fallback_uses_the_original_arguments(self):
        for name, args in [('c', ['--json', '124', 'missing']), ('c', ['0124', 'missing']),
                           ('c', ['999']), ('124', ['--', '--json']), ('624', ['--', '--json']),
                           ('24', ['--help']), ('c', ['id', 'job', 'watch', '--until', 'change'])]:
            with self.subTest(name=name, args=args):
                runs = [subprocess.run([links / name, *args], cwd=self.base, capture_output=True)
                        for links in (self.python, self.native)]
                self.assertEqual((runs[0].returncode, runs[0].stdout, runs[0].stderr),
                                 (runs[1].returncode, runs[1].stdout, runs[1].stderr))

    def test_numeric_change_watch_resumes_when_pid_appears(self):
        if '154' not in subprocess.check_output([BINARY, '--native-ids'], text=True).split():
            self.skipTest('build the native CLI with Jansson')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'job.json'
            path.write_text('{"status":"running","progress":1}')
            with subprocess.Popen([self.native / '654', path, '--interval', '.02', '--timeout', '3'],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 2)[0])
                    first = json.loads(proc.stdout.readline())
                    pending = path.with_suffix('.tmp')
                    pending.write_text(json.dumps({**first['summary'], 'pid': os.getpid()}))
                    pending.replace(path)
                    out, err = proc.communicate(timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
            self.assertEqual((proc.returncode, err, first['event']), (0, b'', 'initial'))
            changed = json.loads(out)
            self.assertEqual((changed['event'], changed['summary'], changed['process']['pid']),
                             ('change', first['summary'], os.getpid()))
