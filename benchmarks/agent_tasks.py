"""Movable, seeded offline workspaces for the paired live coding-agent benchmark.

build(task, directory, seed) returns the shared prompt. grade(task, directory,
final, seed=...) returns (passed, reason) without running agent-written code.
Only the integer seed travels with the fixture. Supplying the original seed
also detects a replaced seed marker. The runner reports tool interaction separately.
"""
import ast
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import random
import subprocess


TASKS = {
    "retry_budget": (
        "Fix the delivery retry issue described in incident.md. Follow the active dispatch "
        "path and the customer contract. Edit only the Python override table, preserve "
        "every other override and keep its existing literal-table format. Report a JSON "
        "object with tenant, lane (the internal lane name), and attempts (an integer)."
    ),
    "batch_status": (
        "Operations needs a restart handoff for the active batch. Use the dispatch record "
        "and the snapshot rules in OPERATIONS.md. Return a JSON object with run (the run "
        "ID), status, last_committed (the partition ID), and attempted_rows (an integer)."
    ),
    "crash_trace": (
        "Triage the last failed attempt in logs/worker.log. Report the innermost frame's "
        "relative file, line (integer), function, the full exception headline, and retries "
        "(number of consecutive identical retry notices immediately before that traceback). "
        "Return one JSON object using keys file, line, function, exception, and retries."
    ),
    "release_diff": (
        "A release engineer staged a version change and continued editing before handoff. "
        "Find the version file changed in both the Git index and working tree. Return one "
        "JSON object with file (relative path), staged and working (version strings), and "
        "untracked (sorted list of non-ignored untracked file paths)."
    ),
    "manifest_count": (
        "Use audit/shipments.tsv to total the units in accepted shipments for each depot. "
        "Omit depots with no accepted shipments. Return a JSON object mapping each depot "
        "name to its integer total."
    ),
}


@dataclass
class Fixture:
    files: dict
    answer: dict
    overrides: dict = field(default_factory=dict)
    staged: dict = field(default_factory=dict)
    unstaged: dict = field(default_factory=dict)


def _json(data):
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _retry_budget(rng):
    tenants = rng.sample(["amber", "birch", "coral", "delta", "ember", "fjord", "jade"], 4)
    lanes = rng.sample(["broker", "direct", "edge", "fleet", "metro", "north", "relay"], 4)
    target, old, new = tenants[0], lanes[0], lanes[1]
    attempts = rng.randrange(5, 11)
    original = {target: {old: attempts, lanes[2]: 3},
                tenants[1]: {old: 6, new: 4}, tenants[2]: {lanes[3]: 7}}
    expected = {name: values.copy() for name, values in original.items()}
    expected[target][new] = expected[target].pop(old)
    aliases = dict(zip(["priority", "standard", "bulk", "legacy"], [new, lanes[2], lanes[3], old]))
    files = {
        "incident.md": (
            f"After {target} moved from legacy to priority delivery, dispatch started using "
            "the default attempt budget. Move this customer's old lane override to the "
            "active lane. Legacy delivery should now fall back to the default for this "
            "customer. The contracts export gives the agreed attempt limit.\n"
        ),
        "contracts.tsv": "tenant\tservice\tattempt_limit\n" + "".join(
            f"{name}\t{service}\t{limit}\n" for name, service, limit in
            [(tenants[1], "priority", 4), (target, "standard", 3),
             (tenants[2], "bulk", 7), (target, "priority", attempts)]),
        "delivery/__init__.py": "",
        "delivery/dispatch.py": (
            "from .lanes import ALIASES\nfrom .policy import attempts_for\n\n\n"
            "def submit(tenant, service):\n    return attempts_for(tenant, ALIASES[service])\n"
        ),
        "delivery/lanes.py": "ALIASES = " + _json(aliases),
        "delivery/policy.py": (
            "from .overrides import OVERRIDES\n\n\n"
            "def attempts_for(tenant, lane):\n    return OVERRIDES.get(tenant, {}).get(lane, 2)\n"
        ),
        "delivery/overrides.py": "OVERRIDES = " + _json(original),
    }
    return Fixture(files, {"tenant": target, "lane": new, "attempts": attempts}, expected)


def _batch_status(rng):
    runs = [f"batch-{n}" for n in rng.sample(range(1000, 9900), 3)]
    active, old, queued = runs
    part = rng.randrange(30, 480)
    rows = rng.randrange(11000, 89000)
    status = rng.choice(["failed", "cancelled"])
    partition = f"p-{part:04}"
    files = {
        "OPERATIONS.md": (
            "dispatch.json identifies the active batch. A run may leave snapshots from "
            "several stages. Prefer result.json, then status.json, then progress.json. "
            "On restart use the ledger's last committed partition, even when a later "
            "partition was attempted. Count all attempted rows, including rejected rows.\n"
        ),
        "dispatch.json": _json({"previous": old, "active": active, "queued": queued}),
    }
    for run in runs:
        for i, name in enumerate(["progress", "status", "result"]):
            if run == queued and i > 0:
                break
            final = (run, name) == (active, "result")
            attempted = rows if final else rng.randrange(400, 9000)
            committed = part if final else rng.randrange(1, 30)
            snapshot = {
                "run": run, "status": status if final else ("complete" if i == 2 else "running"),
                "ledger": {"committed": {"partition": f"p-{committed:04}"},
                           "attempted": {"partition": f"p-{committed + 1:04}"}},
                "rows": {"attempted": attempted, "accepted": attempted - rng.randrange(1, 60)},
            }
            files[f"runs/{run}/{name}.json"] = _json(snapshot)
    return Fixture(files, {"run": active, "status": status, "last_committed": partition,
                           "attempted_rows": rows})


def _crash_trace(rng):
    module, function = rng.choice([("codec", "decode_frame"), ("routing", "lookup_lane"),
                                   ("ledger", "read_checkpoint"), ("records", "unpack_record")])
    path = f"worker/{module}.py"
    field_name = rng.choice(["sequence", "length", "offset", "checksum"])
    error = f"ValueError: invalid {field_name} in batch {rng.randrange(1000, 10000)}"
    source = ('"""Batch input validation."""\n' + "\n" * rng.randrange(1, 10)
              + f'def {function}(record):\n    if record.get("{field_name}") is None:\n'
              + f'        raise ValueError("{error.removeprefix("ValueError: ")}")\n'
              + f'    return record["{field_name}"]\n')
    lines = source.splitlines()
    number = next(i for i, line in enumerate(lines, 1) if "raise ValueError" in line)
    retries = rng.randrange(21, 96)
    earlier = ["INFO opening spool"] * 90 + ["WARN retry stale cursor"] * rng.randrange(7, 20)
    earlier += ["Traceback (most recent call last):", '  File "worker/spool.py", line 2, in open_spool',
                '    raise OSError("stale cursor")', "OSError: stale cursor", "INFO spool reopened"]
    log = earlier + ["INFO polling queue"] * rng.randrange(120, 420)
    log += [f"WARN retry {module}"] * retries
    log += ["Traceback (most recent call last):", '  File "worker/run.py", line 5, in consume',
            f"    return {function}(message)", f'  File "{path}", line {number}, in {function}',
            "    " + lines[number - 1].strip(), error, "INFO receipt saved", "INFO stopped"]
    files = {path: source, "worker/spool.py": 'def open_spool():\n    raise OSError("stale cursor")\n',
             "worker/run.py": f"from .{module} import {function}\n\n\ndef consume(message):\n"
                              f"    return {function}(message)\n",
             "logs/worker.log": "\n".join(log) + "\n"}
    return Fixture(files, {"file": path, "line": number, "function": function,
                           "exception": error, "retries": retries})


def _release_diff(rng):
    services = rng.sample(["api", "bridge", "cache", "gateway", "ledger", "store"], 3)
    versions = [f"{rng.randrange(1, 7)}.{rng.randrange(10, 80)}.{i}" for i in range(3)]
    paths = [f"services/{name}/version.txt" for name in services]
    pending = sorted([f"notes/{services[0]}-{rng.randrange(100, 900)}.md",
                      f"checks/{services[2]}-{rng.randrange(100, 900)}.txt"])
    files = {path: versions[0] + "\n" for path in paths}
    files[".gitignore"] = "/cache/\n"
    staged = {paths[0]: versions[1] + "\n", paths[1]: "8.0.0\n"}
    unstaged = {paths[0]: versions[2] + "\n", paths[2]: "9.0.0\n",
                pending[0]: "review pending\n", pending[1]: "check release notes\n",
                "cache/build.tmp": "local build cache\n"}
    return Fixture(files, {"file": paths[0], "staged": versions[1], "working": versions[2],
                           "untracked": pending}, staged=staged, unstaged=unstaged)


def _manifest_count(rng):
    depots = rng.sample(["elm", "fern", "hazel", "larch", "maple", "oak", "pine"], 5)
    totals = dict.fromkeys(depots[:-1], 0)
    records = []
    for i in range(160):
        depot = depots[i % len(depots)]
        status = rng.choice(["accepted", "rejected", "pending"])
        if depot == depots[-1]:
            status = "pending"
        elif i < len(depots):
            status = "accepted"
        units = rng.randrange(1, 75)
        if status == "accepted":
            totals[depot] += units
        records.append(f"s{i:04}\t{depot}\t{status}\t{units}")
    rng.shuffle(records)
    return Fixture({"audit/shipments.tsv": "shipment\tdepot\tstatus\tunits\n" +
                    "\n".join(records) + "\n"}, totals)


_FACTORIES = {"retry_budget": _retry_budget, "batch_status": _batch_status,
              "crash_trace": _crash_trace, "release_diff": _release_diff, "manifest_count": _manifest_count}
_MARKER = ".fixture-seed"


def _write(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def _git(root, *args):
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "Fixture",
           "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_NAME": "Fixture",
           "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
           "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True, timeout=10)


def build(task, directory, seed):
    """Populate a new or empty directory; both arms receive the same prompt."""
    if type(seed) is not int:
        raise ValueError("fixture seed must be an integer")
    case = _FACTORIES[task](random.Random(seed))
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("fixture directory must be empty")
    _write(root, {_MARKER: f"{seed}\n", **case.files})
    if case.staged:
        _git(root, "init", "--quiet", "--initial-branch=main", "--template=")
        _git(root, "add", "--all")
        _git(root, "commit", "--quiet", "-m", "Record release baseline")
        _write(root, case.staged)
        _git(root, "add", "--", *case.staged)
        _write(root, case.unstaged)
    return TASKS[task]


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _answer(final):
    value = final.strip()
    lines = value.splitlines()
    if len(lines) >= 3 and lines[0] in ("```json", "```") and lines[-1] == "```":
        value = "\n".join(lines[1:-1])
    return json.loads(value, object_pairs_hook=_unique_keys)


def _grade_edit(root, case):
    target = "delivery/overrides.py"
    for name, content in case.files.items():
        path = root / name
        if path.resolve() != root / name or not path.is_file():
            return False, "fixture source missing or replaced"
        if name != target and path.read_bytes() != content.encode("utf-8"):
            return False, f"unexpected edit to {name}"
    for path in root.rglob("*"):
        if path.is_dir() and not path.is_symlink():
            continue
        name = path.relative_to(root).as_posix()
        if name == _MARKER or name in case.files:
            continue
        if path.parent.name == "__pycache__" and path.suffix == ".pyc" and not path.is_symlink():
            continue
        return False, f"unexpected file {name}"
    nodes = ast.parse((root / target).read_bytes()).body
    if (len(nodes) != 1 or not isinstance(nodes[0], ast.Assign) or len(nodes[0].targets) != 1
            or not isinstance(nodes[0].targets[0], ast.Name) or nodes[0].targets[0].id != "OVERRIDES"):
        return False, "expected one literal OVERRIDES table"
    table = ast.literal_eval(nodes[0].value)
    if _json(table) != _json(case.overrides):
        return False, "override table does not implement the requested policy"
    return True, "correct"


def grade(task, directory, final, *, seed=None):
    """Grade from a moved workspace and raw final response, independent of arm."""
    root = Path(directory).resolve()
    try:
        marker = root / _MARKER
        if marker.is_symlink() or not marker.is_file():
            return False, "fixture seed missing or replaced"
        recorded = int(marker.read_text(encoding="ascii"))
        if seed is not None and seed != recorded:
            return False, "fixture seed changed"
        case = _FACTORIES[task](random.Random(recorded))
        if not isinstance(final, str) or _json(_answer(final)) != _json(case.answer):
            return False, "final JSON differs from the required answer"
        if case.overrides:
            return _grade_edit(root, case)
        return True, "correct"
    except (OSError, SyntaxError, UnicodeError, ValueError, TypeError, RecursionError):
        return False, "invalid final JSON or fixture source"
