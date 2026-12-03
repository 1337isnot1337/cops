"use strict";

const assert = require("node:assert/strict");
const readline = require("node:readline");
const { performance } = require("node:perf_hooks");
const mode = process.argv[2];
const acorn = mode === "replay" ? require(process.argv[3] || "acorn") : null;

function compact(result) {
  const {chunk_id, output, ...r} = result;
  return JSON.stringify(r) + "\n" + output;
}

function check(result, body) {
  const newline = body.indexOf("\n");
  assert.notEqual(newline, -1);
  const {chunk_id, output, ...metadata} = result;
  assert.deepEqual(JSON.parse(body.slice(0, newline)), metadata);
  assert.equal(body.slice(newline + 1), output);
}

function usesReservedName(node) {
  if (!node || typeof node !== "object") return false;
  if (node.type === "Identifier" && ["chunk_id", "output", "r"].includes(node.name)) return true;
  return Object.values(node).some(value =>
    Array.isArray(value) ? value.some(usesReservedName) : usesReservedName(value));
}

function replay({source, parts}) {
  let tree;
  try {
    tree = acorn.parse(source, {ecmaVersion: "latest", sourceType: "module"});
  } catch { return {status: "invalid_js"}; }
  const statement = tree.body[0];
  const print = statement?.expression;
  const awaited = print?.arguments?.[0];
  const call = awaited?.argument;
  if (tree.body.length !== 1 || print?.type !== "CallExpression" ||
      print.callee?.name !== "text" || print.arguments.length !== 1 ||
      awaited.type !== "AwaitExpression" || call?.type !== "CallExpression" ||
      call.callee?.object?.name !== "tools" || call.callee?.property?.name !== "exec_command" ||
      call.arguments.length !== 1) return {status: "other_source"};
  if (!Array.isArray(parts) || parts.length !== 2 || parts.some(x => x.type !== "input_text") ||
      !/^Script completed\nWall time .*\nOutput:\n$/.test(parts[0].text)) return {status: "outer_envelope"};
  let result;
  try { result = JSON.parse(parts[1].text); } catch { return {status: "partial_result"}; }
  if (!result || typeof result.chunk_id !== "string" || typeof result.output !== "string" ||
      typeof result.wall_time_seconds !== "number" ||
      !(typeof result.exit_code === "number" || typeof result.session_id === "number")) {
    return {status: "result_shape"};
  }
  const args = call.arguments[0];
  if (usesReservedName(args)) return {status: "name_collision"};
  const lowYield = args.type === "ObjectExpression" && args.properties.some(p =>
    (p.key?.name ?? p.key?.value) === "yield_time_ms" &&
    p.value?.type === "Literal" && typeof p.value.value === "number" && p.value.value <= 1000);
  const before = source.slice(0, statement.start);
  const after = (source[statement.end - 1] === ";" ? ";" : "") + source.slice(statement.end);
  const inner = source.slice(call.start, call.end);
  const body = compact(result);
  check(result, body);
  const {chunk_id, ...withOutput} = result;
  return {
    status: "matched", lowYield,
    source: before + "const{chunk_id,output,...r}=await " + inner +
      ';text(JSON.stringify(r)+"\\n"+output)' + after,
    dropSource: before + "const{chunk_id,...r}=await " + inner + ";text(r)" + after,
    body, dropBody: JSON.stringify(withOutput)
  };
}

const header = "Script completed\nWall time 0.1 seconds\nOutput:\n";
function fixture(label, output, status = {exit_code: 0}, extra = {}) {
  const result = {chunk_id: "90abcf", wall_time_seconds: 0.00001234,
    ...status, original_token_count: 7, ...extra, output};
  return {label, source: 'text(await tools.exec_command({cmd:"true"}))', parts: [
    {type: "input_text", text: header}, {type: "input_text", text: JSON.stringify(result)}]};
}

function fixtures() {
  const fixed = [
    fixture("empty_success", ""), fixture("small_success", "ok\n"),
    fixture("failure", "first error\nsecond line", {exit_code: 7}),
    fixture("timeout", "", {exit_code: 124}),
    fixture("background", "starting\n", {session_id: 37465}),
    fixture("delimiters", '\n{"exit_code":0}\r\n\n\0\t"status"\\tail\nΩ🙂'),
    fixture("unknown_fields", "\n", {exit_code: -15}, {timed_out: true, extra: {why: "\n", list: [1,null]}}),
    fixture("truncated", "Warning: truncated output (original token count: 1000)\n1\n…900 tokens truncated…\n999",
      {exit_code: 0}, {original_token_count: 1000})
  ];
  for (const repeats of [0,1,2,4,8,16,32,64]) {
    fixed.push(fixture("quoted_lines_" + repeats, 'print("example")\n'.repeat(repeats)));
    fixed.push(fixture("plain_text_" + repeats, "ordinary content ".repeat(repeats)));
  }
  return fixed;
}

if (mode === "fixtures") {
  console.log(JSON.stringify(fixtures()));
} else if (mode === "timing") {
  const cases = fixtures().map(f => JSON.parse(f.parts[1].text));
  const times = {raw: [], compact: []};
  let bytes = 0;
  for (let i = 0; i < 26; i++) {
    for (const method of (i % 2 ? ["raw", "compact"] : ["compact", "raw"])) {
      const start = performance.now();
      for (let step = 0; step < 1000; step++) {
        for (const result of cases) {
          const body = method === "raw" ? JSON.stringify(result) : compact(result);
          bytes += Buffer.byteLength(body);
        }
      }
      if (i >= 5) times[method].push(1000 * (performance.now() - start) / (cases.length * 1000));
    }
  }
  const median = a => [...a].sort((x,y) => x-y)[Math.floor(a.length / 2)];
  console.log(JSON.stringify({fixtures: cases.length, rounds: 21, receipts_per_round: 1000 * cases.length,
    raw_us_per_receipt: median(times.raw), compact_us_per_receipt: median(times.compact), verified_bytes: bytes}));
} else if (mode === "replay") {
  readline.createInterface({input: process.stdin}).on("line", line => {
    console.log(JSON.stringify(replay(JSON.parse(line))));
  });
} else {
  throw Error("Specify fixtures, timing or replay");
}
