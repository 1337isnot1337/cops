import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / 'build/cops-after-edit'
PATCH_OK = 'Exit code: 0\nWall time: 0 seconds\nOutput:\nSuccess. Updated the following files:\n'


class EditFeedback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('pkg-config') or subprocess.run(
            ['pkg-config', '--atleast-version=2.14', 'jansson']
        ).returncode:
            raise unittest.SkipTest('requires jansson >= 2.14')
        subprocess.run(['make', '-s', 'build/cops-after-edit'], cwd=ROOT, check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'repo'
        self.src = self.root / 'src'
        self.src.mkdir(parents=True)
        (self.src / 'a.py').write_text('x = 1\n')
        self.check = Path(temp.name) / 'trusted'
        self.program('echo pass')

    def program(self, body):
        self.check.write_text('#!/bin/sh\n' + body + '\n')
        self.check.chmod(0o700)

    def invoke(self, event, *extra, arguments=()):
        proc = subprocess.run([HOOK, '--root', self.root, '--glob', 'src/*.py', '--label', 'test',
                               *extra, '--', self.check, *arguments], input=json.dumps(event).encode(),
                              capture_output=True, timeout=4, check=True)
        self.assertEqual(proc.stderr, b'')
        if not proc.stdout:
            return None
        output = json.loads(proc.stdout)
        self.assertEqual(set(output), {'hookSpecificOutput'})
        payload = output['hookSpecificOutput']
        self.assertEqual(set(payload), {'hookEventName', 'additionalContext'})
        self.assertEqual(payload['hookEventName'], 'PostToolUse')
        return payload['additionalContext']

    def patch(self, result, **kw):
        return dict(cwd=str(self.root), hook_event_name='PostToolUse', tool_name='apply_patch',
                    tool_input={'command': '*** Begin Patch'}, tool_response=result) | kw

    def test_patch_absolute_relative_once_and_check_cwd(self):
        self.program('pwd >> run.log; echo "9 passed in 0.03s"')
        result = PATCH_OK + 'M a.py\nA ' + str(self.src / 'b.py') + '\n'
        self.assertEqual(self.invoke(self.patch(result, cwd=str(self.src))), 'test ok 9')
        self.assertEqual((self.root / 'run.log').read_text().splitlines(), [str(self.root)])
        self.assertEqual(self.invoke(self.patch(PATCH_OK + 'D src/deleted.py\n')), 'test ok 9')
        moved = self.patch(PATCH_OK + 'M docs.txt\n', tool_input={
            'command': '*** Begin Patch\n*** Update File: src/a.py\n*** Move to: docs.txt\n@@\n-old\n+new\n*** End Patch'
        })
        self.assertEqual(self.invoke(moved), 'test ok 9')

    def test_skips_unsuccessful_tools_escapes_and_other_projects(self):
        self.program('touch ran')
        (self.src / 'outside.py').symlink_to(self.check)
        for event in [self.patch('Exit code: 1\n' + PATCH_OK), self.patch(PATCH_OK + 'M README.md\n'),
                      self.patch(PATCH_OK + 'M src/outside.py\n'),
                      self.patch(PATCH_OK + 'M src/a.py\n', cwd=str(self.root.parent)),
                      self.patch(PATCH_OK + 'M src/a.py\n', hook_event_name='PostToolUseFailure'),
                      self.patch(PATCH_OK + 'M src/a.py\n', tool_name='Bash'), {}]:
            self.assertIsNone(self.invoke(event))
        self.assertFalse((self.root / 'ran').exists())

    def test_claude_write_edit_failure_and_noop(self):
        path = str(self.src / 'a.py')
        base = dict(cwd=str(self.root), hook_event_name='PostToolUse', tool_input={'file_path': path})
        write = dict(filePath=path, type='create', content='x', originalFile=None)
        edit = dict(filePath=path, structuredPatch=[{'oldStart': 1}], oldString='x', newString='y')
        for tool, reply, want in [('Write', write, 'test ok'), ('Edit', edit, 'test ok'),
                                  ('Write', write | {'originalFile': 'x'}, None),
                                  ('Edit', edit | {'structuredPatch': []}, None),
                                  ('Edit', 'tool failed', None), ('Write', {'error': 'missing'}, None)]:
            self.assertEqual(self.invoke(base | dict(tool_name=tool, tool_response=reply)), want)

    def test_bounded_diagnostic_and_timeout_cleans_up_check_group(self):
        self.program('yes some-output | head -c 30000; echo useful-error >&2; exit 7')
        edit = self.patch(PATCH_OK + 'M src/a.py\n')
        msg = self.invoke(edit)
        self.assertTrue(msg.startswith('test 7: '))
        self.assertTrue(msg.endswith('useful-error'))
        self.assertLessEqual(len(msg), 522)
        self.program('(sleep 1.2; touch escaped) & wait')
        self.assertEqual(self.invoke(edit, '--timeout', '1'), 'test timeout')
        time.sleep(.3)
        self.assertFalse((self.root / 'escaped').exists())

    def test_invalid_payload_fails_open_without_running_project_executable(self):
        self.program('touch ran')
        local = self.root / 'local'
        local.write_bytes(self.check.read_bytes())
        local.chmod(0o700)
        self.check = local
        self.assertIsNone(self.invoke(self.patch(PATCH_OK + 'M src/a.py\n')))
        self.assertFalse((self.root / 'ran').exists())
        cmd = [HOOK, '--root', self.root, '--glob', '*.py', '--', '/usr/bin/false']
        for body in (b'bad', b'{}', b'x' * (4 * 1024 * 1024 + 5)):
            result = subprocess.run(cmd, input=body, capture_output=True, check=True)
            self.assertEqual(result.stdout, b'')
            self.assertEqual(result.stderr, b'')

    def test_preserves_operator_executable_name_for_symlinked_checks(self):
        self.check = self.check.parent / 'named-shell'
        self.check.symlink_to('/bin/bash')
        message = self.invoke(self.patch(PATCH_OK + 'M src/a.py\n'),
                              arguments=['-c', 'printf "%s" "$0"; exit 3'])
        self.assertEqual(message, 'test 3: ' + str(self.check))


if __name__ == '__main__':
    unittest.main()
