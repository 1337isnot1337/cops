"""Run filename enumeration, formatting, and pipeline controls on a pinned dotenv tree."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import statistics
import subprocess
import tarfile
import tempfile
import time

import tiktoken

REV = "d6c0b9638349a7dd605d60ee555ff60421c1a594"


def measure(dotenv, cops, formatter, repeat):
    encoding = tiktoken.get_encoding("o200k_base")
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        work = base / "repo"
        work.mkdir()
        (base / "21").symlink_to(cops)
        (base / "g").symlink_to(formatter)
        rg = shutil.which("rg")
        env = dict(PATH=f"{base}:{Path(rg).parent}:/usr/bin:/bin", LANG="C", LC_ALL="C",
                   HOME=temp, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="file")

        def run(args, stdin=None, cwd=work):
            return subprocess.run(args, input=stdin, cwd=cwd, env=env, capture_output=True,
                                  timeout=30)

        archive = run(["git", "-C", dotenv, "archive", REV])
        archive.check_returncode()
        with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
            tar.extractall(work, filter="data")
        run(["git", "init", "-q"]).check_returncode()
        run(["git", "add", "-A"]).check_returncode()
        for name in ("visible-untracked", ".hidden-probe", "cache-probe"):
            (work / name).write_text("")
        with (work / ".gitignore").open("a") as ignore:
            ignore.write("\ncache-probe\n")

        def tokens(s):
            return len(encoding.encode_ordinary(s))

        cases = [
            ("unbounded", [], ["", "-n1000000"]),
            ("default_cap", [], [""]),
            ("glob", ["-g", "*.py"], ["-g", "*.py"]),
            ("hidden_glob", ["--hidden", "-g", ".*", "-g", "!.git/**"],
             ["--hidden", "-g", ".*", "-g", "!.git/**", "-n1000000"]),
            ("two_directories", ["src", "tests"], ["", "src", "tests", "-n1000000"]),
            ("ordered_globs", ["-g", "*.py", "-g", "!tests/**"],
             ["-g", "*.py", "-g", "!tests/**", "-n1000000"]),
            ("glob_with_path", ["-g", "*.py", "src"], ["", "-g", "*.py", "src", "-n1000000"]),
            ("no_matches", ["-g", "*.nevermatchesCops"], ["-g", "*.nevermatchesCops"]),
        ]
        results = {}
        for case, flags, numbered in cases:
            cmds = [["rg", "--files", *flags], ["21", *numbered], ["g", "--paths", *flags]]
            raw, short, grouped = [run(cmd) for cmd in cmds]
            nul = run(["rg", "--files", "-0", *flags])
            recovered = run(["g", "--unpack"], grouped.stdout)
            assert not any(item.stderr for item in (raw, short, grouped, recovered, nul))
            assert raw.returncode == short.returncode == grouped.returncode == nul.returncode
            assert raw.returncode == int(case == "no_matches")
            assert recovered.returncode == 0 and recovered.stdout == raw.stdout == nul.stdout.replace(b"\0", b"\n")
            if case == "default_cap":
                assert short.stdout == b"".join(raw.stdout.splitlines(True)[:30]) != raw.stdout
            else:
                assert short.stdout == raw.stdout
            results[case] = dict(records=nul.stdout.count(b"\0"), exit=raw.returncode,
                                 command_tokens=[tokens(shlex.join(cmd)) for cmd in cmds],
                                 output_tokens=[tokens(r.stdout.decode()) for r in (raw, short, grouped)],
                                 numbered_matches_bytes=(raw.stdout == short.stdout))

        files = set(run(["rg", "--files", "-0"]).stdout.split(b"\0")[:-1])
        index = set(run(["git", "ls-files", "-z"]).stdout.split(b"\0")[:-1])
        assert b"visible-untracked" in files - index and b".gitignore" in index - files
        results["index_source"] = dict(only_rg=len(files-index), only_git=len(index-files), both=len(index & files))
        bounded = "rg --files | rg '^src/' | head -n 3"
        numeric = "21 -n3 '^src/'"
        a, b = [run(["bash", "-c", command]) for command in (bounded, numeric)]
        assert a.returncode == b.returncode == 0 and a.stdout == b.stdout
        results["bounded_regex"] = dict(rows=len(a.stdout.splitlines()), command_tokens=[tokens(bounded), tokens(numeric)])
        plain = run(["bash", "-c", "rg --files | rg '^src/'"])
        changed = run(["bash", "-c", "g --paths | rg '^src/'"])
        unpacked = run(["bash", "-c", "g --paths | g --unpack | rg '^src/'"])
        assert plain.returncode == unpacked.returncode == 0 and plain.stdout == unpacked.stdout
        assert plain.stdout != changed.stdout
        results["downstream_regex"] = dict(rows=[len(x.stdout.splitlines()) for x in (plain, changed, unpacked)],
                                           exits=[x.returncode for x in (plain, changed, unpacked)])

        special = base / "special"
        special.mkdir()
        names = ["folder/sub/a", "folder/sub/b", "space name", " lead", "tab\tfile", "nl\nname",
                 "ret\rname", '@@2\tmarker/', 'quote"name']
        # The marker-looking record is a filename, with a trailing path component.
        names[-2] += "entry"
        for name in names:
            path = special / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        original = run(["rg", "--files"], cwd=special)
        delimited = run(["rg", "--files", "-0"], cwd=special)
        displayed = run(["g", "--paths"], cwd=special)
        restored = run(["g", "--unpack"], displayed.stdout)
        numbered = run(["21", "", "-n1000000"], cwd=special)
        assert sorted(delimited.stdout.split(b"\0")[:-1]) == sorted(n.encode() for n in names)
        assert restored.returncode == 0 and restored.stdout == original.stdout == delimited.stdout.replace(b"\0", b"\n")
        assert original.stdout != numbered.stdout
        results["delimiters"] = dict(names=len(names), stdout_lfs=original.stdout.count(b"\n"),
                                     numbered_matches_bytes=False, restored_matches_bytes=True)

        samples = {"raw": [], "native": []}
        commands = {"raw": ["rg", "--files"], "native": ["g", "--paths"]}
        for i in range(repeat):
            for key in (commands if i % 2 == 0 else reversed(commands)):
                start = time.perf_counter_ns()
                run(commands[key]).check_returncode()
                samples[key].append((time.perf_counter_ns() - start) / 1e6)
        return dict(pin=REV, rg=run(["rg", "--version"]).stdout.decode().splitlines()[0],
                    native_sha256=hashlib.sha256(formatter.read_bytes()).hexdigest(),
                    numbered_sha256=hashlib.sha256(cops.read_bytes()).hexdigest(), cases=results,
                    median_ms={k: round(statistics.median(v), 3) for k, v in samples.items()}, repeats=repeat)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dotenv", type=Path)
    parser.add_argument("cops", type=Path)
    parser.add_argument("formatter", type=Path)
    parser.add_argument("--repeat", type=int, default=31)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    print(json.dumps(measure(args.dotenv.resolve(), args.cops.resolve(), args.formatter.resolve(), args.repeat), indent=2))
