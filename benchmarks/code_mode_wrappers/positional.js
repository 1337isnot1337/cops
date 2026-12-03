"use strict";
const assert = require("node:assert/strict");
const readline = require("node:readline");
const {performance} = require("node:perf_hooks");

let outputText;
const text = value => { outputText = typeof value === "string" ? value : JSON.stringify(value); };
// A transcript record is inert data. This local stub never starts a command.
const tools = {exec_command: async record => {
  if (record instanceof Error) throw record;
  return record;
}};

// Literal Code Mode recipes. Their exact source text is part of the input measurement.
const named = async a=>{const r=await tools.exec_command(a),{output,...m}=r;text(typeof output=="string"?JSON.stringify(m)+"\n"+output:r)};
const positional = async a=>{const r=await tools.exec_command(a),{output,...m}=r,k=Object.keys(m),v=Object.values(m),h=k.length==4&&k[0]=="chunk_id"&&k[1]=="wall_time_seconds"&&k[3]=="original_token_count"?(k[2]=="exit_code"?v:k[2]=="session_id"?[v]:m):m;text(typeof output=="string"?JSON.stringify(h)+"\n"+output:r)};
const decodeNamed = s=>{const i=s.indexOf("\n"),m=JSON.parse(s.slice(0,i));return {...m,output:s.slice(i+1)}};
const decodePositional = s=>{const i=s.indexOf("\n");let m=JSON.parse(s.slice(0,i));if(Array.isArray(m)){const run=m.length===1,[chunk_id,wall_time_seconds,status,original_token_count]=run?m[0]:m;m={chunk_id,wall_time_seconds,[run?"session_id":"exit_code"]:status,original_token_count}}return {...m,output:s.slice(i+1)}};

async function render(format, record) {
  await format(record);
  return outputText;
}

function restore(rendered, decode) {
  return rendered.includes("\n") ? decode(rendered) : JSON.parse(rendered);
}

async function stream() {
  for await (const line of readline.createInterface({input: process.stdin, crlfDelay: Infinity})) {
    const record = JSON.parse(line);
    const a = await render(named, record);
    const b = await render(positional, record);
    try {
      assert.deepEqual(restore(a, decodeNamed), record);
      assert.deepEqual(restore(b, decodePositional), record);
    } catch {
      throw new Error("record could not be reconstructed");
    }
    process.stdout.write(JSON.stringify([a.split("\n", 1)[0], b.split("\n", 1)[0]]) + "\n");
  }
}

async function check() {
  const base = {chunk_id: "001a", wall_time_seconds: 0, exit_code: 0, original_token_count: 99};
  const running = {chunk_id: "bc02", wall_time_seconds: 1e-9, session_id: 177, original_token_count: 0};
  const without = (obj, key) => Object.fromEntries(Object.entries(obj).filter(([k]) => k !== key));
  const shapes = [
    [base, true], [running, true], [{...base, exit_code: 127}, true], [{...base, exit_code: null}, true],
    [{...running, session_id: null}, true], [{...running, original_token_count: null}, true],
    [{...base, wall_time_seconds: null}, true], [{...base, exit_code: [1, 2]}, true],
    [{...base, original_token_count: {unexpected: 1}}, true], [{...running, session_id: [3, 5]}, true],
    [{...base, session_id: 12}, false], [{...base, signal: "SIGTERM"}, false],
    [{...base, truncated: true, timeout_ms: 16}, false], [without(base, "original_token_count"), false],
    [without(base, "wall_time_seconds"), false], [without(base, "exit_code"), false],
    [{wall_time_seconds: 0, chunk_id: "a", exit_code: 1, original_token_count: 0}, false],
    [{"chunk_id,wall_time_seconds": 1, exit_code: 2, original_token_count: 3}, false],
    [JSON.parse('{"__proto__":"preserve","exit_code":0}'), false],
  ];
  const outputs = ["", "\n\0😀\r\n{\"exit_code\":null}\n[[123]]\n\\n", "partial", "\ud800", null, 13, {a: "b"}];
  let cases = 0;
  for (const [header, usesArray] of shapes) {
    for (const output of outputs) {
      const record = {...header, output};
      const a = await render(named, record);
      const b = await render(positional, record);
      assert.deepEqual(restore(a, decodeNamed), record);
      assert.deepEqual(restore(b, decodePositional), record);
      if (typeof output === "string") assert.equal(b.startsWith("["), usesArray);
      else assert.equal(a, b);
      cases++;
    }
  }
  for (const record of [base, running, {}]) {
    assert.deepEqual(restore(await render(positional, record), decodePositional), record);
    cases++;
  }
  await assert.rejects(positional(new Error("transport failure")), /transport failure/);
  return cases;
}

async function timing() {
  const results = {};
  for (const kind of ["empty", "short", "multiline", "running", "unknown"]) {
    const record = {chunk_id: "8c632e", wall_time_seconds: .014};
    if (kind === "running") record.session_id = 178;
    else record.exit_code = 0;
    record.original_token_count = 2240;
    if (kind === "unknown") record.extra = {reason: "timeout", limit: 500};
    record.output = kind === "empty" ? "" : kind === "multiline" ? 'quoted "stdout"\\next\n'.repeat(450).slice(0, 8192) : "one\nline";
    const count = kind === "multiline" ? 700 : 5000;
    const samples = [[], [], [], []];
    const methods = [[named, decodeNamed], [positional, decodePositional]];
    let guard = 0;
    for (let round = 0; round < 11; round++) {
      for (const index of [round % 2, 1 - round % 2]) {
        const [encode, decode] = methods[index];
        let start = performance.now();
        for (let i = 0; i < count; i++) guard += Buffer.byteLength(await render(encode, record));
        if (round) samples[index].push((performance.now() - start) * 1000 / count);
        const framed = await render(encode, record);
        start = performance.now();
        for (let i = 0; i < count; i++) guard += decode(framed).output.length;
        if (round) samples[2 + index].push((performance.now() - start) * 1000 / count);
      }
    }
    assert.ok(guard > 0);
    results[kind] = samples.map(a => {
      a.sort((x, y) => x - y);
      return Number(((a[4] + a[5]) / 2).toFixed(3));
    });
  }
  return results;
}

async function main() {
  if (process.argv[2] === "--stream") return stream();
  if (process.argv[2] === "--recipes") {
    console.log(JSON.stringify([named, positional, decodeNamed, decodePositional].map(String)));
  } else if (process.argv[2] === "--check") {
    console.log(JSON.stringify({round_trips: await check(), propagated_errors: 1,
      timing_microseconds: await timing(), timing_order: ["named_encode", "positional_encode", "named_decode", "positional_decode"]}));
  } else throw new Error("expected --stream, --recipes or --check");
}
main().catch(error => {console.error(error.message); process.exitCode = 1;});
