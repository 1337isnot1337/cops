"""Exercise the stateless native transport against a loopback MCP fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import socket
import shutil
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
#define _GNU_SOURCE
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static const char *mail_setting(const char *key) {
    return strcmp(key, "url") == 0 ? getenv("COPS_MAIL_URL") : NULL;
}
#include <jansson.h>
#include <unistd.h>
#include "plugin.inc"
#include "mail_loader.inc"

int main(int argc, char **argv) {
    if (argc != 3 && argc != 4) return 2;
    json_t *params = json_loads(argv[2], 0, NULL);
    if (!params) return 2;
    json_t *answer = mail_rpc(argv[1], params);
    if (answer && argc == 4) {
        json_decref(answer);
        if (unlink(argv[3])) return 2;
        answer = mail_rpc(argv[1], params);
    }
    json_decref(params);
    if (!answer) return 2;
    json_dumpf(answer, stdout, JSON_COMPACT | JSON_ENCODE_ANY);
    json_decref(answer);
    return 0;
}
'''


def rpc(result):
    return json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': result}).encode()


class Fixture(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers['Content-Length'])
        req = json.loads(self.rfile.read(size))
        self.server.requests.append((req, self.headers, self.path))
        status, content_type, body, extra = self.server.reply
        if status is None:
            self.connection.shutdown(socket.SHUT_RDWR)
            self.close_connection = True
            return
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        for key, value in extra.items():
            self.send_header(key, value)
        if not self.server.persistent:
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            if self.server.persistent:
                for byte in body:
                    self.wfile.write(bytes([byte]))
                self.server.finish_stream.wait(3)
                self.close_connection = True
            else:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


@unittest.skipUnless(shutil.which('cc') and shutil.which('pkg-config'), 'requires a C toolchain')
class MailTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        flags = subprocess.run(['pkg-config', '--libs', '--cflags', 'libcurl >= 7.63.0', 'jansson >= 2.14'],
                               capture_output=True, text=True)
        if flags.returncode:
            raise unittest.SkipTest('native mail build dependencies unavailable')
        storage = tempfile.TemporaryDirectory()
        cls.addClassCleanup(storage.cleanup)
        cls.binary = Path(storage.name) / 'transport'
        cc = ['cc', '-std=c17', '-Wall', '-Wextra', '-Werror']
        cls.plugin = cls.binary.with_name('mail_transport.so')
        subprocess.run([*cc, '-fPIC', '-shared', ROOT / 'native/mail_transport.c',
                        *shlex.split(flags.stdout), '-o', cls.plugin], check=True)
        core_flags = subprocess.check_output(['pkg-config', '--libs', '--cflags', 'jansson'], text=True)
        subprocess.run([*cc, '-I', str(ROOT / 'native'), '-x', 'c', '-',
                        *shlex.split(core_flags), '-ldl', '-o', cls.binary],
                       input=HARNESS, text=True, check=True)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.url = f'http://127.0.0.1:{cls.server.server_port}/mcp/'
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    def setUp(self):
        self.server.requests = []
        self.server.persistent = False
        self.server.finish_stream = threading.Event()
        self.addCleanup(self.server.finish_stream.set)

    def invoke(self, method='tools/call', params=None, *, token='fixture-token', url=None):
        env = {**os.environ, 'COPS_MAIL_URL': url or self.url, 'COPS_MAIL_TOKEN': token,
               'http_proxy': 'http://127.0.0.1:1', 'no_proxy': '', 'NO_PROXY': ''}
        return subprocess.run([self.binary, method, json.dumps(params or {})], env=env,
                              capture_output=True, timeout=2)

    def set_json(self, result):
        self.server.reply = (200, 'application/json; charset=utf-8', rpc(result), {})

    def test_json_tool_and_resource_shapes(self):
        params = {'name': 'fetch_inbox', 'arguments': {'limit': 2}}
        for result, value in (({'content': [{'type': 'text', 'text': '[{"id":7}]'}]}, [{'id': 7}]),
                              ({'structuredContent': {'items': []}}, {'items': []})):
            self.set_json(result)
            response = self.invoke(params=params)
            self.assertEqual((response.returncode, json.loads(response.stdout)), (0, value))
            req, headers, path = self.server.requests[-1]
            self.assertEqual((req['method'], req['id'], req['params'], path), ('tools/call', 1, params, '/mcp/'))
            self.assertEqual(headers.get('Authorization'), 'Bearer fixture-token')
            self.assertIn('text/event-stream', headers['Accept'])
        resource = {'contents': [{'uri': 'resource://agents/example', 'text': '[]'}]}
        self.set_json(resource)
        response = self.invoke('resources/read', {'uri': 'resource://agents/example'}, token='')
        self.assertEqual(json.loads(response.stdout), resource)
        self.assertIsNone(self.server.requests[-1][1].get('Authorization'))

    def test_embedded_nul_is_payload_data_but_protocol_tags_are_exact(self):
        value = {'body_md': 'before\0after'}
        for result in ({'content': [{'type': 'text', 'text': json.dumps(value)}]},
                       {'structuredContent': value}):
            for content_type in ('application/json', 'text/event-stream'):
                body = rpc(result)
                if content_type == 'text/event-stream':
                    body = b'data: ' + body + b'\n\n'
                self.server.reply = (200, content_type, body, {})
                response = self.invoke()
                self.assertEqual((response.returncode, json.loads(response.stdout)), (0, value))
        malformed = {'jsonrpc': '2.0\0extra', 'id': 1, 'result': {'structuredContent': value}}
        self.server.reply = (200, 'application/json', json.dumps(malformed).encode(), {})
        self.assertIn(b'invalid JSON-RPC', self.invoke().stderr)
        self.set_json({'content': [{'type': 'text\0extra', 'text': json.dumps(value)}]})
        self.assertIn(b'expected a JSON tool result', self.invoke().stderr)

    def test_sse_finishes_before_persistent_connection_closes(self):
        self.server.persistent = True
        body = (b': heartbeat\r\n\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\r\n\r\n'
                b'data: {"jsonrpc":"2.0","id":99,"result":{}}\n\n'
                b'event: message\rdata: {"jsonrpc":"2.0","id":1,\r'
                b'data: "result":{"content":[{"type":"text","text":"[42]"}]}}\r\r')
        self.server.reply = (200, 'text/event-stream', body, {})
        response = self.invoke()
        self.assertEqual((response.returncode, response.stdout, response.stderr), (0, b'[42]', b''))

    def test_denials_and_redirects_never_replay_mutation(self):
        rpc_error = json.dumps({'jsonrpc': '2.0', 'id': 1, 'error': {'code': -1, 'message': 'permission denied'}}).encode()
        tool_err = {'error': {'type': 'FORBIDDEN', 'message': 'contact blocked'}}
        mutation = {'name': 'send_message', 'arguments': {'body_md': 'fixture'}}
        for status, body, headers, expected in (
            (None, b'', {}, b'cops: mail:'),
            (307, b'', {'Location': self.url + 'moved'}, b'HTTP 307'),
            (401, b'fixture-token', {}, b'HTTP 401'),
            (200, rpc_error, {}, b'permission denied'),
            (200, rpc({'isError': True, 'content': [{'type': 'text', 'text': json.dumps(tool_err)}]}), {}, b'contact blocked'),
            (200, rpc({'content': [{'type': 'text', 'text': json.dumps(tool_err)}]}), {}, b'contact blocked'),
            (200, rpc({'isError': True, 'content': [{'type': 'text', 'text': 'Bearer fixture-token'}]}), {}, b'tool call failed'),
            (200, b'{"jsonrpc":"2.0","id":2,"result":{}}', {}, b'invalid JSON-RPC'),
            (200, b'not-json', {}, b'invalid JSON-RPC'),
        ):
            with self.subTest(expected=expected):
                self.server.reply = (status, 'application/json', body, headers)
                before = len(self.server.requests)
                response = self.invoke(params=mutation)
                self.assertEqual((response.returncode, response.stdout), (2, b''))
                self.assertIn(expected, response.stderr)
                self.assertNotIn(b'fixture-token', response.stderr)
                self.assertEqual(len(self.server.requests) - before, 1)

    def test_loader_uses_only_sibling_and_keeps_loaded_handle(self):
        self.set_json({'structuredContent': {'agents': []}})
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d) / 'probe'
            plugin = Path(d) / 'mail_transport.so'
            shutil.copy2(self.binary, binary)
            env = {**os.environ, 'COPS_MAIL_URL': self.url, 'LD_LIBRARY_PATH': str(self.plugin.parent)}
            cmd = [binary, 'tools/call', '{}', plugin]
            missing = subprocess.run(cmd, capture_output=True, env=env, timeout=2)
            self.assertEqual(missing.returncode, 2)
            self.assertIn(b'could not load sibling', missing.stderr)
            self.assertEqual(self.server.requests, [])
            shutil.copy2(self.plugin, plugin)
            found = subprocess.run(cmd, capture_output=True, env=env, timeout=2)
            self.assertEqual((found.returncode, json.loads(found.stdout)), (0, {'agents': []}))
            self.assertFalse(plugin.exists())
            self.assertEqual(len(self.server.requests), 2)

    @unittest.skipUnless(shutil.which('readelf'), 'requires readelf')
    def test_core_omits_libcurl_on_an_unrelated_command(self):
        core = ROOT / 'build/cops'
        plugin = core.with_name('mail_transport.so')
        if not core.is_file() or not plugin.is_file():
            self.skipTest('requires a native mail build')
        for binary, uses_curl in ((core, False), (plugin, True)):
            dynamic = subprocess.check_output(['readelf', '-d', binary])
            self.assertEqual(b'libcurl' in dynamic, uses_curl)
        env = {**os.environ, 'LD_DEBUG': 'libs'}
        result = subprocess.run([core, '124', ROOT / 'Makefile'], env=env, capture_output=True, check=True)
        self.assertEqual(int(result.stdout), (ROOT / 'Makefile').stat().st_size)
        self.assertNotIn(b'mail_transport.so', result.stderr)
        self.assertNotIn(b'libcurl', result.stderr)

    def test_compression_keeps_decoded_limit_and_does_not_replay(self):
        import gzip
        self.set_json({'structuredContent': {'ok': True}})
        self.assertEqual(self.invoke().returncode, 0)
        if 'gzip' not in self.server.requests[-1][1].get('Accept-Encoding', ''):
            self.skipTest('libcurl has no gzip support')
        def compressed(data):
            self.server.reply = (200, 'application/json', gzip.compress(data), {'Content-Encoding': 'gzip'})
            return self.invoke()
        self.assertEqual(json.loads(compressed(rpc({'structuredContent': {'ok': True}})).stdout), {'ok': True})
        response = compressed(b' ' * (8 * 1024 * 1024 + 1))
        self.assertEqual((response.returncode, response.stdout), (2, b''))
        self.assertIn(b'exceeds 8 MiB', response.stderr)
        self.assertEqual(len(self.server.requests), 3)

    def test_oversize_response_fails_without_a_second_request(self):
        self.server.reply = (200, 'application/json', b' ' * (8 * 1024 * 1024 + 1), {})
        response = self.invoke()
        self.assertEqual((response.returncode, response.stdout), (2, b''))
        self.assertIn(b'exceeds 8 MiB', response.stderr)
        self.assertEqual(len(self.server.requests), 1)

    def test_remote_bearer_requires_tls_before_any_http_request(self):
        # Any attempted cleartext POST would go through our loopback proxy fixture.
        self.set_json({'structuredContent': {'accepted': True}})
        env = {**os.environ, 'COPS_MAIL_URL': 'http://agent-mail.invalid/mcp',
               'COPS_MAIL_TOKEN': 'fixture-token', 'http_proxy': self.url, 'NO_PROXY': '', 'no_proxy': ''}
        response = subprocess.run([self.binary, 'tools/call', '{}'], env=env, capture_output=True, timeout=2)
        self.assertEqual((response.returncode, response.stdout), (2, b''))
        self.assertIn(b'requires HTTPS', response.stderr)
        self.assertNotIn(b'fixture-token', response.stderr)
        self.assertEqual(self.server.requests, [])

    def test_rejects_non_http_urls_embedded_credentials_and_header_injection(self):
        for url, token in (('file:///tmp/example', ''), (self.url.replace('127.', 'user:private@127.'), ''),
                           (self.url, 'secret\r\nInjected: true')):
            response = self.invoke(url=url, token=token)
            self.assertEqual((response.returncode, response.stdout), (2, b''))
            self.assertNotIn(b'private', response.stderr)
            self.assertNotIn(b'secret', response.stderr)
        self.assertEqual(self.server.requests, [])
