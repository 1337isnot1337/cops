"""Exercise the exact measured transformation with fresh JS isolates and controlled shell inputs."""
import json
from pathlib import Path
import subprocess
import tempfile

from workdir import digest, omit_default, rewrite
from workdir_default import defaults
from workdir_fixed import Matched
from workdir import simulate
import tiktoken

HERE = Path(__file__).resolve().parent
TARGET = '/example/linked worktree/λ'
OTHER = '/example/other'

VERIFY = r"""
const vm = require('node:vm'), assert = require('node:assert/strict');
const tests = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
async function run(code, state, model) {
  const requests = [], texts = [];
  const ctx = vm.createContext({
    tools:{exec_command:async (args) => {
      args = {...args, workdir:args.workdir ?? '/example/linked worktree/λ'};
      requests.push(Object.keys(args).sort().map(k=>[k,args[k]]));
      if (model === 'throw') throw Error('tool failed');
      const answer = model === 'ongoing' ? {session_id: 4} : {exit_code: model === 'success' ? 0 : 17};
      return {...answer, output:args.workdir + '/' + args.cmd};
    }},
    store:(key,value)=>state.set(key,value), load:key=>state.get(key),
    text:value=>texts.push(typeof value === 'string' ? value : JSON.stringify(value))
  });
  let error;
  try { await new vm.Script('(async()=>{\n' + code + '\n})()').runInContext(ctx); }
  catch (e) { error = e.message; }
  return {requests,texts,error};
}
(async()=>{
  for(const [original, setup, reuse, target, omitted] of tests)
    for (const model of ['success','failure','ongoing','throw']) {
      const state = new Map(), reference=await run(original,new Map(),model);
      assert.deepEqual(await run(setup,state,model), reference);
      assert.equal(state.get('d'),target);
      assert.deepEqual(await run(reuse,state,model), reference);
      if(omitted !== null) assert.deepEqual(await run(omitted,new Map(),model), reference);
    }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


def check_evidence():
    rows = []
    def add(t, **payload):
        rows.append({'timestamp': f'{len(rows):04}', 'type': t, 'payload': payload})
    def shell(id, effective, source='text(await tools.exec_command({cmd:"pwd"}))', completed=True):
        add('response_item', type='custom_tool_call', name='exec', call_id=id, input=source)
        add('event_msg',type='item_completed',item=dict(type='CommandExecution',command=['bash','-lc','pwd'],cwd=effective,exit_code=0))
        if completed:
            add('response_item',type='custom_tool_call_output',call_id=id,output='Script completed\n...')
    add('session_meta', id='x')
    add('turn_context',turn_id='match',cwd='/tmp/logical')
    shell('a','file:///tmp/logical')
    add('turn_context',turn_id='logical',cwd='/tmp/logical')
    shell('b','/tmp/physical')
    add('turn_context',turn_id='multiple',cwd='/tmp/a')
    shell('c','/tmp/a')
    shell('d','/tmp/b')
    add('turn_context',turn_id='no-proof',cwd='/tmp/logical')
    shell('e','/tmp/logical','text(await tools.exec_command({cmd:"pwd",workdir:"/tmp/logical"}))')
    add('turn_context',turn_id='overlap',cwd='/tmp/logical')
    shell('f','/tmp/logical',completed=False)
    shell('g','/tmp/logical')
    add('response_item',type='custom_tool_call_output',call_id='f',output='Script completed')
    add('turn_context',turn_id='later',cwd='/tmp/logical')
    shell('h','/tmp/logical')
    with tempfile.TemporaryDirectory() as tmp:
        trace, manifest = Path(tmp)/'events', Path(tmp)/'manifest'
        trace.write_text(''.join(json.dumps(row,separators=(',',':'))+'\n' for row in rows))
        manifest.write_text(json.dumps(dict(path=str(trace),format='codex')))
        valid, counts = defaults(manifest)
    assert set(valid) == {('x','match'),('x','later')} and counts['scopes_with_concordant_default'] == 2
    assert all(cwd == digest('/tmp/logical') for cwd, _ in valid.values())


def check_fixed_options():
    lines = [f'text(await tools.exec_command({{cmd:"{i}",workdir:"/repo/linked/example",max_output_tokens:{size}}}))'
             for i, size in enumerate([100, 200, 100, 100])]
    proc = subprocess.run(['node', HERE/'workdir.js'], input='\n'.join(map(json.dumps,lines))+'\n',
                          text=True, capture_output=True, check=True)
    matched = Matched([tiktoken.get_encoding('o200k_base')])
    try:
        for i, (source, result) in enumerate(zip(lines, map(json.loads,proc.stdout.splitlines()),strict=True)):
            matched.observe('mock','turn',str(i),str(i),source,result['fields'][0],result['fixed'])
    finally:
        matched.close()
    a, b = [simulate(rows,set(),0,second=True)['counts'] for rows in matched.rows]
    assert a['submitted_tokens'] == b['submitted_tokens'] and a['changed_fields'] == 3 and b['changed_fields'] == 2


def check_aggregate():
    data = json.loads((HERE/'workdir_results.json').read_text())
    for split in data.values():
        primary, controlled, matched = (split[key] for key in ('primary','default_control','matched_fixed'))
        c = controlled['counts']
        assert c['unknown_default_fields'] + c['same_as_default_fields'] + c['distinct_from_default_fields'] == primary['counts']['confirmed_fields']
        for enc in ('o200k_base','cl100k_base'):
            ctrl = controlled['encodings'][enc]
            first = ctrl['first_nondefault']['counts']
            assert c['original_verified_field_tokens_' + enc] == first['submitted_tokens'] + c['omission_savings_' + enc]
            guides = ctrl['guide_cost']
            reg = ctrl['first_long_nondefault']['counts']['registrations']
            assert guides['repo_root_lookup']['net_once_per_selected'] == ctrl['first_long_nondefault']['counts']['saved'] - reg * guides['repo_root_lookup']['tokens']
            rows = [v['counts'] for k,v in primary['encodings'][enc].items() if k != 'teaching']
            rows.extend([first,ctrl['first_long_nondefault']['counts'],*matched['encodings'][enc].values()])
            for row in rows:
                assert row['submitted_tokens'] == row['transformed_tokens'] + row['saved']
                assert row['saved'] == row.get('registration_net',0) + row.get('later_net',0)
            a,b = matched['encodings'][enc].values()
            assert a['submitted_tokens'] == b['submitted_tokens']


def main():
    check_aggregate()
    check_evidence()
    check_fixed_options()
    def call(command, directory):
        return f'tools.exec_command({{cmd:{json.dumps(command)},workdir:{json.dumps(directory, ensure_ascii=False)}}})'
    a, b = call('a', TARGET), call('b', OTHER)
    positives = [f'text(await {a})', f'const r=await {a};text(r.output)',
                 f'// @exec: {{"max_output_tokens": 300}}\ntext(await {a})',
                 f'"use strict"\ntext(await {a})', f'const desc="🌿";text(await Promise.allSettled([{a},{b},{a}]))',
                 f'text(await tools.exec_command({{workdir:{json.dumps(TARGET)},cmd:"q",max_output_tokens:123,}}))',
                 f'text(await tools.exec_command({{cmd:"q",workdir:{json.dumps(TARGET)},}}))',
                 f'text(await tools.exec_command({{cmd:"q",/* keep */workdir:{json.dumps(TARGET)}}}))']
    negatives = ['text(await tools.exec_command({cmd:"x",workdir:"relative"}))',
                 f'if (false) text(await {a})', f'function run(){{return {a}}}',
                 f'const load=x=>x;text(await {a})', 'text(await tools.exec_command({cmd:"x",workdir:dynamic}))']
    lines = '\n'.join(json.dumps(s) for s in positives + negatives) + '\n'
    proc = subprocess.run(['node', HERE / 'workdir.js'], input=lines, text=True, capture_output=True, check=True)
    cases = []
    for source, row in zip(positives + negatives, map(json.loads, proc.stdout.splitlines()), strict=True):
        matched = [(a, b) for a, b, d, _ in row['fields'] if d == TARGET]
        if source in negatives:
            assert not matched
            continue
        assert len(matched) == (2 if 'allSettled' in source else 1)
        setup, reuse = rewrite(source, matched, row['prefix'])
        if source.startswith('// @exec:'):
            assert setup.splitlines()[0] == source.splitlines()[0]
        omitted = omit_default(source,row['fields'],row['removals'],digest(TARGET))
        if '/* keep */' in source:
            assert omitted is None
        else:
            assert omitted is not None
            changed, others = omitted
            assert all(s[2] != TARGET and json.loads(changed[s[0]:s[1]]) == s[2] for s in others)
        assert omit_default(source,row['fields'],row['removals'],digest(TARGET + "/."))[0] == source
        cases.append([source, setup, reuse, TARGET, omitted[0] if omitted else None])
    subprocess.run(['node', '-e', VERIFY], input=json.dumps(cases), text=True, check=True)
    print(f'{len(cases) * 8 + 4 * sum(c[-1] is not None for c in cases)} output/status checks and {len(negatives)} exclusions, scope/control cases and aggregate checks passed')


if __name__ == '__main__':
    main()
