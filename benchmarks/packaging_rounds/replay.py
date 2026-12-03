"""Run real, tracked shell processes through a scripted loopback Codex client."""
import argparse
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
from threading import Thread
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/'packaging_ordinary'), str(HERE.parent)]
from preflight import packaging_context
from warm_session import session

TESTS = 'tests/test_marker_report.py tests/test_markers.py tests/test_requirements.py'
FULL = 'PYTHONPATH=src python -m pytest -q'
BAD_HANDLE = 2147483647
CASES = {'packaging': [FULL, FULL + ' ' + TESTS],
         'rejected_control': ["sleep 2; printf 'full\\n'; exit 7", "sleep 1; exit 4"],
         'failure_control': ["sleep 2; printf 'full\\n'; exit 7", "sleep 1; printf 'focused\\n'; exit 4"]}


def spelling():
    import tiktoken
    ids = [12345,67890]
    separate = ['text(await tools.write_stdin({session_id:'+str(h)+',chars:"",yield_time_ms:10000}))' for h in ids]
    joint = 'text(await Promise.all([12345,67890].map(session_id=>tools.write_stdin({session_id,chars:"",yield_time_ms:10000}).catch(String))))'
    objects = [{'exit_code':0,'output':'26924 passed, 6 warnings\n'},{'exit_code':0,'output':'7514 passed\n'}]
    rendered = lambda o: json.dumps(o,separators=(',',':'))
    result = {}
    for name in ('o200k_base','cl100k_base'):
        enc = tiktoken.get_encoding(name).encode_ordinary
        result[name] = dict(separate_input=sum(len(enc(s)) for s in separate),grouped_input=len(enc(joint)),
                            separate_output=sum(len(enc(rendered(o))) for o in objects),grouped_output=len(enc(rendered(objects))))
    return result


def received(req, call):
    item, = [x for x in req.get('input',[]) if x.get('call_id') == call and x.get('type') == 'custom_tool_call_output']
    body = item['output']
    parts = [x.get('text','') for x in body] if isinstance(body,list) else [body]
    for part in reversed(parts):
        for pos, ch in enumerate(part):
            if ch in '[{':
                try:
                    return json.loads(part[pos:])
                except ValueError:
                    continue
    raise ValueError('missing structured Code Mode result')


def code(n, state, req):
    if n > 1:
        result = received(req,f'c{n-1}')
        if n <= 3:
            if type(result.get('session_id')) is not int or result.get('exit_code') is not None:
                raise ValueError('expected an active session after the launch')
            state.handles.append(result['session_id'])
            state.parts[result['session_id']] = [result['output']]
        else:
            values = result if state.joint or state.reject else [result]
            if len(values) != len(state.waiting):
                raise ValueError('wrong number of wait receipts')
            for h,terminal in zip(state.waiting,values):
                if isinstance(terminal,str):
                    if state.reject and h == state.handles[1] and str(BAD_HANDLE) in terminal:
                        state.terminals[h] = {'rejected':True}
                        continue
                    raise ValueError('unexpected tool rejection')
                state.parts.setdefault(h,[]).append(terminal['output'])
                if terminal.get('session_id') == h:
                    continue
                if type(terminal.get('exit_code')) is not int:
                    raise ValueError('no terminal status or resumable handle')
                state.terminals[h] = dict(exit=terminal['exit_code'], output=''.join(state.parts[h]))
    if n <= 2:
        args = json.dumps(dict(cmd=state.commands[n-1],yield_time_ms=50))
        return f'text(await tools.exec_command({args}))'
    if len(state.terminals) == 2:
        return None
    remaining = [h for h in state.handles if h not in state.terminals]
    state.waiting = remaining if state.joint else remaining[:1]
    if n > 8:
        raise ValueError('bounded replay did not finish')
    addresses = [BAD_HANDLE if state.reject and h == state.handles[1] else h for h in state.waiting]
    if state.joint:
        handles = json.dumps(addresses,separators=(',',':'))
        expression = 'Promise.all('+handles+'.map(session_id=>tools.write_stdin({session_id,chars:"",yield_time_ms:90000}).catch(String)))'
    else:
        expression = 'tools.write_stdin({session_id:'+str(addresses[0])+',chars:"",yield_time_ms:90000})'
        if state.reject:
            return '// @exec: {"yield_time_ms":110000}\ntext([await '+expression+'.catch(String)])'
    return '// @exec: {"yield_time_ms":110000}\ntext(await '+expression+')'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers.get('Content-Encoding') == 'gzip':
            raw = gzip.decompress(raw)
        n = self.server.requests = self.server.requests + 1
        try:
            src = code(n,self.server,json.loads(raw))
        except Exception as err:
            self.server.error = repr(err)
            src = None
        if src:
            item = dict(type='custom_tool_call',id=f'c{n}',call_id=f'c{n}',namespace='functions',name='exec',input=src)
        else:
            item = dict(type='message',id='m',role='assistant',status='completed',
                        content=[dict(type='output_text',text='done',annotations=[])])
        response = dict(id=f'r{n}',object='response',model='gpt-6.2-sol',status='in_progress',output=[])
        events = [dict(type='response.created',response=response.copy()),
                  dict(type='response.output_item.added',output_index=0,item=item),
                  dict(type='response.output_item.done',output_index=0,item=item)]
        response.update(status='completed',output=[item],usage=dict(input_tokens=100,output_tokens=8,total_tokens=108))
        events.append(dict(type='response.completed',response=response))
        body = ''.join(f'event: {v["type"]}\ndata: {json.dumps(v)}\n\n' for v in events).encode()
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(snapshot, runtime, out, cases=CASES):
    profile = out/'empty-profile'
    profile.mkdir()
    rows = {}
    with patch.dict(os.environ, CODEX_HOME=str(profile)):
        for case, commands in cases.items():
            rows[case] = {}
            for label in ('separate','joint'):
                dest = out/f'{case}-{label}'
                dest.mkdir()
                shutil.copytree(snapshot,dest/'work',symlinks=True)
                context = packaging_context(dest,runtime)
                with HTTPServer(('127.0.0.1',0),Handler) as server:
                    server.requests, server.handles, server.terminals, server.error = 0, [], {}, None
                    server.waiting, server.parts = [], {}
                    server.reject = case == 'rejected_control'
                    server.commands,server.joint = commands, label == 'joint'
                    thread = Thread(target=server.serve_forever,daemon=True)
                    thread.start()
                    settings = ['model_provider="fixture"', 'model_providers.fixture.name="Fixture"',
                                f'model_providers.fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
                                'model_providers.fixture.wire_api="responses"','model_providers.fixture.requires_openai_auth=false',
                                'model_providers.fixture.supports_websockets=false','model_providers.fixture.stream_max_retries=0']
                    try:
                        with session('control',dest/'work',dest,'gpt-6.2-sol','low',
                                     [x for s in settings for x in ('-c',s)],context=context) as (client,_):
                            result,_ = client.turn('Run the two checks and collect their individual exit statuses.',220)
                    finally:
                        server.shutdown()
                        thread.join()
                    if server.error or result['status'] != 'completed' or len(set(server.handles)) != 2:
                        raise RuntimeError(server.error or 'incomplete replay')
                    receipts = [json.loads(f.read_text()) for f in context['receipts'].iterdir()]
                    summary = []
                    for h in server.handles:
                        terminal = server.terminals[h]
                        if terminal.get('rejected'):
                            summary.append({'rejected':True})
                            continue
                        lines = terminal['output'].splitlines()
                        if case == 'packaging':
                            if len(lines) > 1 and not (len(lines) == 2 and lines[1].startswith('log /tmp/cops-pytest-')):
                                raise ValueError('unexpected reporter output')
                        summary.append({'exit':terminal['exit'], 'summary':lines[0], 'recovery_path_returned':len(lines)>1})
                    if case == 'packaging' and not (len(receipts) == 2 and all(r['compact'] for r in receipts)):
                        raise ValueError('missing automatic pytest receipts')
                    rows[case][label] = {'requests':server.requests,'terminal_results':summary,'wall_seconds':round(result['seconds'],2),
                          'collections':sorted([r['total'],r['failed'],r['status'],r['selection_sha256']] for r in receipts)}
            a,b = rows[case]['separate'],rows[case]['joint']
            if a['terminal_results'] != b['terminal_results'] or a['collections'] != b['collections']:
                raise ValueError('separate and joint outcomes differ')
            expected = {'packaging':[0,0], 'failure_control':[7,4], 'rejected_control':[7,None]}
            if [t.get('exit') for t in b['terminal_results']] != expected[case]:
                raise ValueError('wrong exits')
    rows['two_handle_example'] = spelling()
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('snapshot','runtime','out'):
        parser.add_argument('--'+arg,type=Path,required=True)
    a = parser.parse_args()
    a.out.mkdir(parents=True,mode=0o700)
    print(json.dumps(run(a.snapshot.resolve(),a.runtime.resolve(),a.out.resolve()),indent=2))
