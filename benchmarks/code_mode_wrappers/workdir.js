// Report source character offsets to the local benchmark driver. Never execute input code.
const acorn = require("acorn");
const {createHash} = require("node:crypto");
const {createInterface} = require("node:readline");

function literal(node) {
  if (node.type === "Literal" && typeof node.value === "string") return node.value;
  if (node.type === "TemplateLiteral" && !node.expressions.length) return node.quasis[0].value.cooked;
}

function member(node, host, name) {
  return node?.type === "MemberExpression" && !node.computed &&
    node.object.type === "Identifier" && node.object.name === host && node.property.name === name;
}

function eager(ancestors) {
  if (!ancestors.some(n => n.type === "AwaitExpression")) return false;
  return ancestors.every(n => {
    if (n.type === "CallExpression")
      return n.callee.name === "text" || member(n.callee, "JSON", "stringify") ||
        member(n.callee, "Promise", "allSettled") || member(n.callee, "Promise", "all");
    return ["Program", "VariableDeclaration", "VariableDeclarator", "ExpressionStatement",
      "AwaitExpression", "ArrayExpression", "MemberExpression"].includes(n.type);
  });
}

function analyze(source) {
  const tree = acorn.parse(source, {ecmaVersion: "latest", sourceType: "module"});
  let prefix = 0;
  if (/^\s*\/\/ @exec:/.test(source)) prefix = source.indexOf("\n") + 1;
  for (const n of tree.body) {
    if (!n.directive) break;
    prefix = n.end;
  }
  const fields = [], missing = [], removals = {};
  let execs = 0, fixed;
  let keyConflict = false, templateConflict = false, mayShadow = false;
  const pos = n => [...source.slice(0, n)].length;
  function visit(n, ancestors) {
    if (!n || typeof n !== "object") return;
    if (n.type === "Identifier" && ["load", "store"].includes(n.name)) mayShadow = true;
    if (n.type === "CallExpression") {
      if (member(n.callee, "tools", "exec_command")) execs++;
      if (n.callee.name === "eval") keyConflict = templateConflict = true;
      if (["load", "store"].includes(n.callee.name)) {
        const key = n.arguments[0];
        if (!key || literal(key) === undefined || literal(key) === "d") keyConflict = true;
        if (!key || literal(key) === undefined || literal(key) === "e") templateConflict = true;
      }
      if (member(n.callee, "tools", "exec_command") && eager(ancestors) && n.arguments.length === 1) {
        const object = n.arguments[0];
        if (object.type === "ObjectExpression" && object.properties.every(p =>
          p.type === "Property" && !p.computed && !p.method && !p.shorthand && p.kind === "init")) {
          const named = name => object.properties.filter(p => (p.key.name ?? p.key.value) === name);
          const dir = named("workdir"), cmd = named("cmd");
          if (!dir.length && cmd.length === 1 && typeof literal(cmd[0].value) === "string")
            missing.push(createHash("sha256").update(literal(cmd[0].value)).digest("hex"));
          if (dir.length === 1 && cmd.length === 1) {
            const value = literal(dir[0].value), command = literal(cmd[0].value);
            if (value?.startsWith("/") && !value.includes("\0") && typeof command === "string") {
              fields.push([pos(dir[0].value.start), pos(dir[0].value.end), value,
                createHash("sha256").update(command).digest("hex")]);
              const props = object.properties, i = props.indexOf(dir[0]);
              const flags = {}, valid = ["workdir","yield_time_ms","max_output_tokens","tty","login","shell",
                "sandbox_permissions","justification"];
              const pairs = props.filter(p => p !== cmd[0]).map(p => [p.key.name ?? p.key.value,
                p.value.type === "Literal" ? p.value.value : literal(p.value)]);
              if (new Set(pairs.map(([k]) => k)).size === pairs.length &&
                  pairs.every(([k,v]) => valid.includes(k) && ["string","boolean","number"].includes(typeof v))) {
                for (const [k,v] of pairs) flags[k] = v;
                fixed = {start:pos(object.start), end:pos(object.end), cmd:source.slice(cmd[0].value.start,cmd[0].value.end), flags};
              }
              const [from, to] = i + 1 < props.length ? [dir[0].start, props[i + 1].start] : [props[i - 1].end, dir[0].end];
              const between = i + 1 < props.length ? source.slice(dir[0].end,to) : source.slice(from,dir[0].start);
              if (/^\s*,\s*$/.test(between)) removals[pos(dir[0].value.start)] = [pos(from),pos(to)];
            }
          }
        }
      }
    }
    const next = [...ancestors, n];
    for (const v of Object.values(n)) {
      if (Array.isArray(v)) v.forEach(child => visit(child, next));
      else if (v && typeof v === "object") visit(v, next);
    }
  }
  visit(tree, []);
  return {fields: mayShadow ? [] : fields.sort((a, b) => a[0] - b[0]), prefix: pos(prefix), keyConflict, templateConflict, fixed: execs === 1 ? fixed : undefined, removals, witness: execs === 1 && missing.length === 1 ? missing[0] : null};
}

if (require.main === module) {
  createInterface({input: process.stdin}).on("line", line => {
    try { process.stdout.write(JSON.stringify(analyze(JSON.parse(line))) + "\n"); }
    catch (e) {
      if (!(e instanceof SyntaxError)) throw e;
      process.stdout.write('{"fields":[],"unparsed":true}\n');
    }
  });
} else module.exports = {analyze};
