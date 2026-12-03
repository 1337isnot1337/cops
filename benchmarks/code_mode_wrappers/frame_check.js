// Exercise the exact recipe with synthetic shell objects. No transcript code runs.
const assert = require("node:assert/strict");
const {performance} = require("node:perf_hooks");
let result, rendered, received;
const text = (value) => { rendered = typeof value === "string" ? value : JSON.stringify(value); };
const tools = {exec_command: async (args) => {
  received = args;
  if (result instanceof Error) throw result;
  return result;
}};
const run = eval(process.argv[2]); // the static recipe supplied by frame.py
const args = {cmd: "fixture", max_output_tokens: 512};
const header = {chunk_id: "00feed", wall_time_seconds: 0.0012345, original_token_count: 17};
const decode = (s) => {
  const index = s.indexOf("\n");
  if (index === -1) return JSON.parse(s);
  return {...JSON.parse(s.slice(0, index)), output: s.slice(index + 1)};
};
async function check() {
  let cases = 0;
  for (const status of [{exit_code: 0}, {exit_code: 7}, {session_id: 183}]) {
    for (const output of ["", "abc", "\n", "\r\n", '" \\ \n \t \0 λ😀\r', '{"exit_code":3}\nline\n']) {
      result = {...header, ...status, extra: ["future\nfield", false, null], output};
      await run(args);
      assert.deepEqual(decode(rendered), result);
      assert.equal(received, args);
      cases++;
    }
  }
  for (result of [{}, {output: null}, {output: [2, 3]}]) {
    await run(args);
    assert.deepEqual(decode(rendered), result);
    cases++;
  }
  result = new Error("fixture transport failure");
  await assert.rejects(() => run(args), /fixture transport failure/);
  console.log(JSON.stringify({round_trips: cases, transport_errors: 1}));
}
async function timing() {
  const line = '    field = "quoted value"\n';
  for (const size of [0, 4096, 65536]) {
    result = {...header, exit_code: 0, output: line.repeat(Math.ceil(size / line.length)).slice(0, size)};
    const methods = [async () => text(await tools.exec_command(args)), () => run(args)];
    const times = [[], []];
    const repetitions = size > 4096 ? 150 : 1200;
    for (let cycle = 0; cycle < 13; cycle++) {
      for (const index of [cycle % 2, 1 - cycle % 2]) {
        const start = performance.now();
        let total = 0;
        for (let i = 0; i < repetitions; i++) {
          await methods[index]();
          total += Buffer.from(rendered, "utf8").length;
        }
        assert.ok(total);
        if (cycle) times[index].push((performance.now() - start) * 1000 / repetitions);
      }
    }
    const medians = times.map(samples => {
      samples.sort((a, b) => a - b);
      return Number(((samples[5] + samples[6]) / 2).toFixed(3));
    });
    console.log(JSON.stringify({output_bytes: size, ordinary_us: medians[0], raw_us: medians[1]}));
  }
}
check().then(timing).catch(e => { console.error(e); process.exitCode = 1; });
