"""One isolated Codex app-server and ephemeral conversation per benchmark arm."""

from contextlib import contextmanager
import json
import os
from queue import Empty, Queue
import signal
import subprocess
from threading import Thread
import time

import agent_adapter
from agents import save_json


class Session:
    def __init__(self, process, events, private):
        self.process = process
        self.events = events
        self.private = private
        self.sequence = 0
        self.thread = None
        self.total = dict(inputTokens=0, cachedInputTokens=0, outputTokens=0)

    def send(self, method, params, request=True):
        message = dict(method=method, params=params)
        if request:
            self.sequence += 1
            message['id'] = self.sequence
        self.process.stdin.write(json.dumps(message) + '\n')
        self.process.stdin.flush()
        return message.get('id')

    def event(self, deadline):
        try:
            event = self.events.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise TimeoutError('app-server deadline expired') from None
        if event is None:
            raise RuntimeError('app-server closed its event stream')
        if 'id' in event and 'method' in event:
            raise RuntimeError(f'unexpected server request: {event["method"]}')
        return event

    def reply(self, sequence, deadline):
        while True:
            event = self.event(deadline)
            if event.get('id') == sequence:
                if 'error' in event:
                    raise RuntimeError(str(event['error']))
                return event['result']

    def start(self, model, effort, *, raw_events=False):
        deadline = time.monotonic() + 60
        init = {'clientInfo': {'name': 'cops_benchmark', 'version': '1'}}
        params = dict(cwd='/work', model=model, ephemeral=True, config={'model_reasoning_effort': effort})
        if raw_events:
            init['capabilities'] = {'experimentalApi': True}
            params['experimentalRawEvents'] = True
        self.reply(self.send('initialize', init), deadline)
        self.send('initialized', {}, request=False)
        reply = self.reply(self.send('thread/start', params), deadline)
        if reply['model'] != model or reply.get('reasoningEffort') != effort:
            raise RuntimeError('thread model or effort differs from requested settings')
        self.thread = reply['thread']['id']

    def turn(self, prompt, timeout):
        begin_ns = time.monotonic_ns()
        begin = begin_ns / 1e9
        deadline = begin + timeout
        meter = self.private / 'dispatch-meter/count'
        count = meter.stat().st_size if meter.exists() else 0
        sequence = self.send(
            'turn/start', {'threadId': self.thread, 'input': [{'type': 'text', 'text': prompt}]}
        )
        turn = self.reply(sequence, deadline)['turn']['id']
        items = {}
        usage = None
        while True:
            e = self.event(deadline)
            p = e.get('params', {})
            if p.get('threadId') != self.thread:
                continue
            if e.get('method') == 'turn/completed' and p['turn']['id'] == turn:
                status = p['turn']['status']
                break
            if p.get('turnId') != turn:
                continue
            if e.get('method') == 'thread/tokenUsage/updated':
                usage = p['tokenUsage']['total']
            if e.get('method') == 'item/completed':
                item = p['item']
                items[item['id']] = item
        end_ns = time.monotonic_ns()
        elapsed = (end_ns - begin_ns) / 1e9
        metrics = {}
        if usage is not None:
            metrics = {key: usage[key] - self.total[key] for key in self.total}
            if min(metrics.values()) < 0 or metrics['cachedInputTokens'] > metrics['inputTokens']:
                raise ValueError('invalid cumulative provider usage')
            self.total = {key: usage[key] for key in self.total}
        elif status == 'completed':
            raise RuntimeError('completed turn has no token usage')
        calls = [
            i
            for i in items.values()
            if i['type']
            in ('commandExecution', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'webSearch', 'imageView')
        ]
        final = next((i.get('text', '') for i in reversed(items.values()) if i['type'] == 'agentMessage'), '')
        return (
            dict(
                status=status,
                turn_id=turn,
                begin_ns=begin_ns,
                end_ns=end_ns,
                seconds=elapsed,
                tool_calls=len(calls),
                shell_calls=sum(i['type'] == 'commandExecution' for i in calls),
                successful_shell_calls=sum(
                    i['type'] == 'commandExecution' and i.get('exitCode') == 0 for i in calls
                ),
                dispatches=(meter.stat().st_size - count if meter.exists() else 0),
                **metrics,
            ),
            final,
        )


@contextmanager
def session(arm, work, private, model, effort, options=(), *, context=None):
    # Use the recorded adapter's mounts, control preflight, credentials and shell permissions.
    args, env = agent_adapter.launch(arm, work, private, '', model, effort, context=context)
    if arm == 'treatment':
        shim = private / 'meter-cops'
        original = 'exec "/usr/local/cops-bin/${0##*/}" "$@"'
        text = shim.read_text()
        if text.count(original) != 1:
            raise RuntimeError('unexpected dispatch shim')
        shim.write_text(
            text.replace(
                original,
                '"/usr/local/cops-bin/${0##*/}" "$@"\nrc=$?\n'
                'printf "%s %d\\n" "${0##*/}" "$rc" >> /tmp/.cops-meter/operations\nexit "$rc"',
            )
        )
    args = args[: args.index('--no-daemon')] + [
        '--no-daemon',
        'app-server',
        '--listen',
        'stdio://',
        *agent_adapter._settings(arm, env),
        *options,
    ]
    queue = Queue()
    start = time.monotonic()
    with (private / 'stderr.log').open('w') as errors, (private / 'events.jsonl').open('w') as raw:
        proc = subprocess.Popen(
            args,
            cwd=work,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            start_new_session=True,
        )

        def read():
            try:
                for line in proc.stdout:
                    raw.write(line)
                    event = json.loads(line)
                    method = event.get('method')
                    durable = context and context.get('durable_events')
                    if durable or 'result' in event or method in {
                        'turn/started', 'turn/completed', 'item/completed', 'thread/tokenUsage/updated'
                    }:
                        raw.flush()
                    if durable and method in ('thread/tokenUsage/updated', 'turn/completed'):
                        os.fsync(raw.fileno())
                    queue.put(event)
            finally:
                queue.put(None)

        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            active = Session(proc, queue, private)
            active.start(model, effort, raw_events=bool(context and context.get("raw_events")))
            yield active, time.monotonic() - start
        finally:
            cleanup_requested = proc.poll() is None
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            exit_code = proc.wait()
            if context and context.get('durable_events'):
                save_json(private / 'process-exit.json', dict(exit_code=exit_code, cleanup_requested=cleanup_requested))
            reader.join()
            proc.stdout.close()
            proc.stdin.close()
