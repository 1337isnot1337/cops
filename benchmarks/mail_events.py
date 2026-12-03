"""Measure known-tool inputs and delivered results on a synthetic 24-poll monitor."""
import argparse
from http.server import HTTPServer
import json
import os
from pathlib import Path
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from threading import Thread

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_native_mail import Fixture


def compact(obj):
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=False)


IDENTITY = {'project_key': '/example', 'agent_name': 'Agent'}


def monitor():
    tail = cursor = 100
    available = []
    arrivals = {3: [104, 109, 113], 10: [121], 22: [130, 137]}
    for step in range(25):
        for index in arrivals.get(step, []):
            available.append(dict(cursor=index, message_id=700 + index, kind='direct',
                                  delivered_ts='2026-01-02T03:04:05Z', subject=f'Review {index}',
                                  **{'from': 'Reviewer'}, importance='high' if index == 121 else 'normal',
                                  ack_required=index == 109))
            tail = index
        requested = {'position_now': True} if step == 0 else {'after': cursor}
        if step == 3:
            requested['limit'] = 2
        remaining = [e for e in available if e['cursor'] > cursor]
        page = remaining[:requested.get('limit', 20)]
        next_cursor = page[-1]['cursor'] if page else cursor
        payload = dict(events=page, next_cursor=next_cursor, has_more=len(page) < len(remaining),
                       oldest_available_cursor=10, tail_cursor=tail)
        yield requested, payload
        cursor = next_cursor


def header_result(opt, data):
    if opt.get('position_now'):
        return str(data['next_cursor']) + '\n'
    rows = []
    for e in data['events']:
        fields = [str(e['message_id']), e['from'], e['subject']]
        if e['importance'] in ('high', 'urgent'):
            fields.append(e['importance'])
        if e['ack_required']:
            fields.append('ACK')
        rows.append('\t'.join(fields))
    if rows or data['next_cursor'] != opt['after']:
        rows.append(str(data['next_cursor']) + ('+' if data['has_more'] else ''))
    return ''.join(row + '\n' for row in rows)


def numeric(server, links, code, opt, data):
    args = [str(code)]
    if 'after' in opt:
        args.append(str(opt['after']))
    if 'limit' in opt:
        args.append(str(opt['limit']))
    server.calls, server.replies = [], [data]
    env = dict(PATH=os.defpath, HOME='/nonexistent', COPS_MAIL_TOKEN='',
               COPS_MAIL_PROJECT=IDENTITY['project_key'], COPS_MAIL_AGENT=IDENTITY['agent_name'],
               COPS_MAIL_URL=f'http://127.0.0.1:{server.server_port}/mcp')
    start = time.perf_counter_ns()
    p = subprocess.run([links / args[0], *args[1:]], env=env, capture_output=True, text=True, timeout=8, check=True)
    millis = (time.perf_counter_ns() - start) / 1e6
    request, = server.calls
    assert not p.stderr and not server.replies
    assert request['params']['name'] == 'fetch_inbox_events'
    params = dict(request['params']['arguments'])
    assert params.pop('limit', 20) == opt.get('limit', 20)
    expected = {k: v for k, v in opt.items() if k != 'limit'}
    assert params == {**IDENTITY, **expected}, params
    if code == 679:
        assert json.loads(p.stdout) == data
    else:
        assert p.stdout == header_result(opt, data), repr(p.stdout)
    return shlex.join(args), p.stdout, millis


def direct(opt, data, cache):
    props = ','.join(f'{k}:{compact(v)}' for k, v in opt.items())
    identity = ','.join(f'{k}:{compact(v)}' for k, v in IDENTITY.items())
    setup = ''
    target = 'tools.mcp__agent_mail__fetch_inbox_events'
    if cache:
        if opt.get('position_now'):
            setup = 'store("m",{' + identity + '});'
        identity = '...load("m")'
    if cache == 'identity_tool':
        if opt.get('position_now'):
            setup += 'store("t","mcp__agent_mail__fetch_inbox_events");'
        target = 'tools[load("t")]'
    call = 'await ' + target + '({' + identity + ',' + props + '})'

    raw = setup + f'text(({call}).content[0].text)'
    prefix = setup + f'const p=JSON.parse(({call}).content[0].text);'
    if opt.get('position_now'):
        return (raw, compact(data)), (prefix + 'text(p.next_cursor)', str(data['next_cursor']))
    fields = '[e.message_id,e.from,e.subject,e.importance,e.ack_required]'
    projection = (prefix + f'if(p.events.length||p.next_cursor!={opt["after"]})'
                  + 'text([p.next_cursor,p.has_more,p.events.map(e=>' + fields + ')])')
    rows = [[e['message_id'],e['from'],e['subject'],e['importance'],e['ack_required']] for e in data['events']]
    body = compact([data['next_cursor'],data['has_more'],rows]) if rows or data['next_cursor'] != opt['after'] else ''
    return (raw, compact(data)), (projection, body)


def saved_call(helper, args, first):
    setup = 'store("f",' + compact(helper) + ');' if first else ''
    return setup + 'await eval(load("f"))(' + ','.join(map(compact, args)) + ')'


def direct_helper(opt, projected):
    target = 'await tools.mcp__agent_mail__fetch_inbox_events'
    identity = ','.join(f'{k}:{compact(v)}' for k, v in IDENTITY.items())
    options = '...a==null?{position_now:true}:{after:a},...n?{limit:n}:{}'
    call = f'({target}({{{identity},{options}}})).content[0].text'
    helper = f'async(a,n)=>text({call})'
    if projected:
        helper = (f'async(a,n)=>{{const p=JSON.parse({call});if(a==null)text(p.next_cursor);'
                  'else if(p.events.length||p.next_cursor!=a)text([p.next_cursor,p.has_more,'
                  'p.events.map(e=>[e.message_id,e.from,e.subject,e.importance,e.ack_required])])}')
    args = [opt[key] for key in ('after', 'limit') if key in opt]
    return saved_call(helper, args, 'position_now' in opt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, default=ROOT / 'build/cops')
    binary = parser.parse_args().binary.resolve(strict=True)
    records = {k: [] for k in ('shell_headers', 'shell_json', 'shell_headers_helper',
                               'shell_json_helper', 'shell_headers_op_helper', 'shell_json_op_helper',
                               'mcp_json_helper', 'mcp_projected_helper')}
    for suffix in ('', '_cached_identity', '_cached_identity_tool'):
        for arm in ('mcp_json', 'mcp_projected'):
            records[arm + suffix] = []
    js_checks = []
    elapsed = {'shell_headers': [], 'shell_json': []}
    with tempfile.TemporaryDirectory() as folder, HTTPServer(('127.0.0.1', 0), Fixture) as server:
        links = Path(folder)
        for code in ('179', '679'):
            (links / code).symlink_to(binary)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            numeric_arms = [(179, 'shell_headers'), (679, 'shell_json')]
            for i, (opt, data) in enumerate(monitor()):
                for code, key in (numeric_arms if i % 2 == 0 else reversed(numeric_arms)):
                    cmd, body, millis = numeric(server, links, code, opt, data)
                    if i:
                        elapsed[key].append(millis)
                    records[key].append((f'text((await tools.exec_command({{cmd:{compact(cmd)}}})).output)', body))
                    shell = saved_call('async c=>text((await tools.exec_command({cmd:c})).output)', [cmd], i == 0)
                    arm = key + '_helper'
                    records[arm].append((shell, body))
                    js_checks.append(dict(arm=arm, code=shell, expected=body, args={'cmd': cmd}, shell=True))
                    # As in the direct helper, bind the operation once and pass just the varying numbers.
                    helper = f'async(...p)=>text((await tools.exec_command({{cmd:[{code},...p].join(" ")}})).output)'
                    numbers = [opt[k] for k in ('after', 'limit') if k in opt]
                    shell = saved_call(helper, numbers, i == 0)
                    arm = key + '_op_helper'
                    records[arm].append((shell, body))
                    js_checks.append(dict(arm=arm, code=shell, expected=body, args={'cmd': cmd}, shell=True))
                for cache in ('', 'identity', 'identity_tool'):
                    raw, projected = direct(opt, data, cache)
                    suffix = '_cached_' + cache if cache else ''
                    records['mcp_json' + suffix].append(raw)
                    records['mcp_projected' + suffix].append(projected)
                    for arm, (code, expected) in [('mcp_json', raw), ('mcp_projected', projected)]:
                        js_checks.append(dict(arm=arm+suffix, code=code, expected=expected,
                                              args={**IDENTITY, **opt}, page=data))
                for arm, body in [('mcp_json_helper', raw[1]), ('mcp_projected_helper', projected[1])]:
                    code = direct_helper(opt, arm == 'mcp_projected_helper')
                    records[arm].append((code, body))
                    js_checks.append(dict(arm=arm, code=code, expected=body, args={**IDENTITY, **opt}, page=data))
        finally:
            server.shutdown()
            thread.join()
    # Execute the fixed projection JS against the same synthetic responses.
    checker = '''
        const fs = require("node:fs"), assert = require("node:assert/strict");
        const memories = {};
        const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
        (async () => {
            for (const row of JSON.parse(fs.readFileSync(0,"utf8"))) {
                let printed = "", calls = 0;
                const memory = memories[row.arm] ||= {};
                const store = (k,v) => memory[k]=v, load=k=>memory[k];
                const text = x => printed += typeof x === "string" ? x : JSON.stringify(x);
                const tools = {exec_command: async args => {
                    assert.equal(row.shell,true); assert.deepEqual(args,row.args); calls++;
                    return {output:row.expected,exit_code:0};
                }, mcp__agent_mail__fetch_inbox_events: async args => {
                    assert.deepEqual(args,row.args); calls++;
                    return {content:[{type:"text",text:JSON.stringify(row.page)}]};
                }};
                await new AsyncFunction("tools","text","store","load",row.code)(tools,text,store,load);
                assert.equal(calls,1); assert.equal(printed,row.expected);
            }
        })().catch(e=>{console.error(e);process.exitCode=1});
    '''
    subprocess.run(['node', '-e', checker], input=compact(js_checks), text=True, check=True)
    result = {'median_native_poll_ms': {k: round(statistics.median(v), 3) for k, v in elapsed.items()}}
    for name in ('o200k_base', 'cl100k_base'):
        encode = tiktoken.get_encoding(name).encode_ordinary
        guide = '179 starts a mail delivery cursor. 179 CURSOR [N] reads new headers. The last line is the next cursor, + means more. 679 returns JSON.'
        result[name] = {'optional_guide': len(encode(guide))}
        for arm, pairs in records.items():
            inp = sum(len(encode(call)) for call, _ in pairs)
            out = sum(len(encode(reply)) for _, reply in pairs)
            result[name][arm] = dict(calls=len(pairs), input=inp, output=out, total=inp+out)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
