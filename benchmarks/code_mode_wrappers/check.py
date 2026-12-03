"""Compare the generated direct, registration and reuse snippets with synthetic tool results."""
import json
import subprocess

from measure import SHAPES, alternatives

CHECK = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const records = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
async function run(source, saved, result) {
  let output, request, error;
  const context = vm.createContext({
    text: x => { output = typeof x === 'string' ? x : JSON.stringify(x); },
    store: (k, v) => saved.set(k, v), load: k => saved.get(k),
    tools: {exec_command: async args => {
      request = JSON.stringify(args);
      if (result === null) throw new Error('transport failed');
      return result;
    }},
  });
  try { await new vm.Script('(async()=>{' + source + '})()').runInContext(context); }
  catch (e) { error = e.message; }
  return {request, output, error};
}
(async () => {
  for (const [direct, setup, reuse] of records) {
    for (const result of [{output:'ok',exit_code:0}, {output:'',exit_code:2},
                          {output:'partial',session_id:7}, null]) {
      const saved = new Map();
      const expected = await run(direct, saved, result);
      assert.deepEqual(await run(setup, saved, result), expected);
      assert.deepEqual(await run(reuse, saved, result), expected);
    }
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
"""

if __name__ == '__main__':
    args = [{'cmd': 'true'}, {'cmd': 'printf "x"\nexit 2', 'workdir': 'a path'},
            {'cmd': 'echo λ', 'max_output_tokens': 17, 'tty': False}]
    records = [alternatives(shape, json.dumps(arg)) for shape in SHAPES for arg in args]
    subprocess.run(['node', '-e', CHECK], input=json.dumps(records), text=True, check=True)
    print(f'{len(records) * 8} synthetic equivalence checks passed')
