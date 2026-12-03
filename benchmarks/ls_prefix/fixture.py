"""Compare a visible long listing and its reversible native presentation (GNU ls)."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns

import tiktoken


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--list", type=Path, help="also benchmark the installed List link")
    parser.add_argument("--runs", type=int, default=31)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    binary = str(args.binary.resolve())
    named = str(args.list.absolute()) if args.list else None
    env = {**os.environ, "LC_ALL": "C", "TZ": "UTC", "QUOTING_STYLE": "literal",
           "TIME_STYLE": "+%Y-%m-%d"}
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp, "tree")
        tree.mkdir()
        for name in [".hidden"] + [f"module_{i:03d}.py" for i in range(96)]:
            path = tree / name
            path.write_bytes(name.encode())
            path.chmod(0o644)
        (tree / "link").symlink_to("module_001.py")
        for path in [*tree.iterdir(), tree, tree.parent]:
            os.utime(path, (978307200, 978307200), follow_symlinks=False)
        for label, operand in (("directory", "tree"), ("single_file", "tree/.hidden")):
            cmd = ["ls", "-la", operand]
            commands = {"plain": cmd, "packed": [binary, "--ls", *cmd]}
            if named:
                commands["named"] = [named, *cmd[1:]]
            modes = list(commands)
            timings = {key: [] for key in commands}
            output = {}
            for i in range(args.runs + 1):
                offset = i % len(modes)
                for mode in modes[offset:] + modes[:offset]:
                    start = perf_counter_ns()
                    proc = subprocess.run(commands[mode], cwd=tmp, env=env,
                                          capture_output=True, check=True)
                    elapsed = perf_counter_ns() - start
                    if i:
                        timings[mode].append(elapsed)
                    if proc.stderr or output.setdefault(mode, proc.stdout) != proc.stdout:
                        raise ValueError("unstable fixture")
            if named and output["named"] != output["packed"]:
                raise ValueError("named and generic output differ")
            decoded = subprocess.run([binary, "--unpack"], input=output["packed"],
                                     capture_output=True, check=True)
            if decoded.stdout != output["plain"] or decoded.stderr:
                raise ValueError("byte recovery failed")
            metrics = {}
            for name in ["o200k_base", "cl100k_base"]:
                enc = tiktoken.get_encoding(name)
                metrics[name] = {}
                for mode in commands:
                    args_text = {"plain": "ls", "packed": "g --ls ls", "named": "List"}[mode]
                    args_text += " " + " ".join(cmd[1:])
                    metrics[name][mode] = {
                        "command": len(enc.encode_ordinary(args_text)),
                        "stdout": len(enc.encode_ordinary(output[mode].decode())),
                    }
            result[label] = {"median_ms": {m: round(median(t) / 1e6, 3) for m, t in timings.items()},
                             "tokens": metrics}
    print(json.dumps({"runs_per_mode": args.runs, **result}, indent=2))


if __name__ == "__main__":
    main()
