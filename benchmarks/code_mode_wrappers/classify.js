// Read private tool inputs on stdin. The Python driver retains only aggregate measurements.
const acorn = require("acorn");
const {createHash} = require("node:crypto");
const {createInterface} = require("node:readline");

function member(node, name) {
  return node?.type === "MemberExpression" && !node.computed && node.property.name === name;
}

function shellCall(node) {
  return node?.type === "CallExpression" && member(node.callee, "exec_command") &&
    node.callee.object.type === "Identifier" && node.callee.object.name === "tools";
}

function classify(source) {
  if (source.length > 300000) return {};
  const comments = [];
  const tree = acorn.parse(source, {ecmaVersion: "latest", sourceType: "module", onComment: comments});
  const result = {execs: 0, stores: []};
  function visit(node) {
    if (!node || typeof node !== "object") return;
    if (shellCall(node)) result.execs++;
    if (node.type === "CallExpression" && ["load", "store"].includes(node.callee.name)) {
      const slot = node.arguments[0]?.value;
      result.stores.push([node.callee.name, typeof slot === "string" ? slot : null]);
    }
    Object.values(node).forEach(child => Array.isArray(child) ? child.forEach(visit) : visit(child));
  }
  visit(tree);
  const body = tree.body;
  if (comments.length || result.execs !== 1 || ![1, 2].includes(body.length)) return result;
  const emit = body.at(-1).expression;
  if (emit?.type !== "CallExpression" || emit.callee.name !== "text" || emit.arguments.length !== 1) return result;

  let binding, call;
  if (body.length === 2) {
    const declaration = body[0];
    if (declaration.type !== "VariableDeclaration" || declaration.declarations.length !== 1) return result;
    const {id, init} = declaration.declarations[0];
    if (id.type !== "Identifier" || init?.type !== "AwaitExpression" || !shellCall(init.argument)) return result;
    binding = id.name;
    call = init.argument;
  }
  function isResult(node) {
    if (binding) return node?.type === "Identifier" && node.name === binding;
    if (node?.type !== "AwaitExpression" || !shellCall(node.argument)) return false;
    call = node.argument;
    return true;
  }
  const out = emit.arguments[0];
  let shape;
  if (isResult(out)) shape = "full";
  else if (member(out, "output") && isResult(out.object)) shape = "stdout";
  else if (out.type === "CallExpression" && member(out.callee, "stringify") &&
    out.callee.object.name === "JSON" && out.arguments.length === 1 && isResult(out.arguments[0])) shape = "stringify";
  if (!shape || call.arguments.length !== 1) return result;
  const params = call.arguments[0];
  if (params.type !== "ObjectExpression") return result;
  let command;
  const names = new Set();
  for (const prop of params.properties) {
    if (prop.type !== "Property" || prop.kind !== "init" || prop.method || prop.shorthand || prop.computed) return result;
    const key = prop.key.name ?? prop.key.value;
    if (names.has(key)) return result;
    names.add(key);
    let value;
    if (prop.value.type === "Literal") value = prop.value.value;
    else if (prop.value.type === "TemplateLiteral" && !prop.value.expressions.length) value = prop.value.quasis[0].value.cooked;
    else return result;
    if (!["string", "number", "boolean"].includes(typeof value)) return result;
    if (key === "cmd") command = value;
    else if (!["workdir", "yield_time_ms", "max_output_tokens", "tty", "login", "shell",
      "sandbox_permissions", "prefix_rule", "justification"].includes(key)) return result;
  }
  if (typeof command !== "string") return result;
  return {...result, shape, args: source.slice(params.start, params.end),
    cmdHash: createHash("sha256").update(command).digest("hex")};
}

createInterface({input: process.stdin}).on("line", line => {
  try { process.stdout.write(JSON.stringify(classify(JSON.parse(line))) + "\n"); }
  catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    process.stdout.write("{}\n");
  }
});
