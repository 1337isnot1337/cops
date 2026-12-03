"""Prepare, verify or smoke an enrollment manifest. Only the explicit run action uses the provider."""
import argparse
import fcntl
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import time
import traceback

from preflight import BASE, COPS, SPEC, sha
from agents import fixture_hash, save_json
from warm_workflows import record_turn
from wheel_ordinary import installed_context
from budget import BudgetSession, ReceiptLimit
from warm_session import Session


def manifest(prepared, grader, rubric):
    summary = json.loads((prepared / "summary.json").read_text())
    if summary["upstream_commit"] != BASE or summary["cops_commit"] != COPS:
        raise ValueError("unexpected preflight source")
    profiles = ("shell", "cops")
    files = {g: {str(p.relative_to(prepared / "runtime" / g)): sha(p)
                 for p in sorted((prepared / "runtime" / g).rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
             for g in profiles}
    prompts = [sha(SPEC / f"{i}.txt") for i in (1, 2, 3)]
    if prompts != summary["prompt_sha256"]:
        raise ValueError("brief changed after preflight")
    return dict(max_fresh_sessions=4, replacements=0, stages_per_session=3,
                arm_order=["1-shell","1-cops","2-cops","2-shell"], max_observed_tokens=1_000_000, max_observed_responses=64,
                model="gpt-6.2-sol", effort="low", seconds_per_stage=600, cpu_affinity=[0,1,2,3],
                source_tree=summary["tree"], source_commit=BASE, wheel_commit=COPS,
                package_wheel=summary["cops_wheel_sha256"], runtime_files=files,
                fixture=fixture_hash(prepared / "pristine"), submissions_grader=sha(grader), submissions_rubric=sha(rubric),
                prompt_sha256=prompts, frozen_runner={
                    p: sha(SPEC.parent / p) for p in ("agent_adapter.py", "warm_session.py", "warm_workflows.py",
                                                     "agents.py", "wheel_ordinary.py", "pytest_lifecycle.py")},
                study_harness=sha(Path(__file__)), study_preflight=sha(SPEC / "preflight.py"),
                schema_probe=sha(SPEC / "schema_probe.py"), budget_code=sha(SPEC / "budget.py"))


@contextmanager
def capture_spontaneous_exit(row, active):
    try:
        yield
    finally:
        process = getattr(active, "process", None)
        if process is not None and process.poll() is not None:
            row["exit_code"] = process.returncode


def run_arm(prepared, destination, name, registration, session_factory):
    """Used by an approved supervisor with the frozen warm_session.session, or an offline fake.

    The destination is a new attempt directory. A host supervisor owns model
    authorization and persistence. The CLI locks the enrolled sequence and caps it at four attempts.
    """
    if name not in registration["arm_order"]:
        raise ValueError("unknown arm")
    if [sha(SPEC / f"{i}.txt") for i in (1,2,3)] != registration["prompt_sha256"]:
        raise ValueError("brief changed")
    destination.mkdir(mode=0o700)
    work = destination / "work"
    row = {"arm": name, "turns": [], "status": "starting"}
    start = time.monotonic()
    save_json(destination / "attempt.json", {"arm": name, "status": "enrolled", "started_unix": time.time()})
    process = None
    try:
        shutil.copytree(prepared / "pristine", work, symlinks=True)
        if fixture_hash(work) != registration["fixture"]:
            raise ValueError("workspace differs from registration")
        ctx = installed_context(destination, prepared / "runtime" / name.split("-",1)[1], True)
        ctx["durable_events"] = True
        seen = set()
        with session_factory("control", work, destination, registration["model"], registration["effort"],
                             context=ctx) as (agent, startup), capture_spontaneous_exit(row, agent):
            row.update(thread_id=agent.thread, startup_seconds=startup)
            save_json(destination / "progress.json", row)
            if isinstance(agent, Session):
                process = agent.process
                agent = BudgetSession(agent, registration, destination)
            for i in (1, 2, 3):
                prompt = (SPEC / f"{i}.txt").read_text().strip()
                turn, _ = record_turn(agent, prompt, f"scored{i}", "control", row, destination,
                                      registration["seconds_per_stage"])
                receipts = set(ctx["receipts"].iterdir())
                turn["pytest"] = [json.loads(p.read_text()) for p in sorted(receipts-seen)]
                seen = receipts
                if turn["status"] != "completed":
                    row["status"] = turn["status"]
                    break
                snapshot = destination / f"milestone-{i}"
                shutil.copytree(work, snapshot, symlinks=True, ignore=shutil.ignore_patterns(
                    ".git", "__pycache__", ".pytest_cache", ".coverage"))
                turn["submission_sha256"] = fixture_hash(snapshot)
                save_json(destination / "progress.json", row)
            else:
                row["status"] = "completed"
    except ReceiptLimit:
        row["status"] = "budget_stopped"
    except TimeoutError:
        row["status"] = "timeout"
    except Exception:
        row["status"] = "infrastructure_error"
        (destination / "error.log").write_text(traceback.format_exc())
    finally:
        row["process_seconds"] = time.monotonic() - start
        if process is not None:
            row["app_server_exit_after_supervisor_teardown"] = process.poll()
        save_json(destination / "row.json", row)
    return row


@contextmanager
def offline_session(arm, work, directory, model, effort, context):
    class Fake:
        thread = "offline"
        turns = 0

        def turn(self, prompt, timeout):
            self.turns += 1
            (work / "offline-milestone").write_text(str(self.turns))
            return {"status": "completed", "dispatches": 0}, "offline"
    yield Fake(), 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("manifest", "check", "smoke", "run"))
    p.add_argument("--prepared", type=Path, required=True)
    p.add_argument("--grader", type=Path, required=True)
    p.add_argument("--rubric", type=Path, required=True)
    p.add_argument("--arm", choices=("1-shell","1-cops","2-cops","2-shell"), help="single fresh arm for an authorized live run")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, help="new directory for fake-session smoke")
    opts = p.parse_args()
    reg = manifest(opts.prepared, opts.grader, opts.rubric)
    if opts.action == "manifest":
        with opts.manifest.open("x") as stream:
            json.dump(reg, stream, indent=2)
            stream.write("\n")
    elif reg != json.loads(opts.manifest.read_text()):
        raise ValueError("manifest drift")
    elif opts.action == "run":
        if opts.arm is None:
            p.error("run requires --arm; each invocation may start only one attempt")
        if sorted(os.sched_getaffinity(0)) != reg["cpu_affinity"]:
            raise ValueError("CPU affinity differs from registration")
        enrolled = opts.manifest.resolve().parent / "submissions"
        enrolled.mkdir(mode=0o700, exist_ok=True)
        with (enrolled / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            used = [name for name in reg["arm_order"] if (enrolled / name).exists()]
            if used != reg["arm_order"][:len(used)] or len(used) >= reg["max_fresh_sessions"]:
                raise ValueError("order or enrollment cap reached")
            if opts.arm != reg["arm_order"][len(used)]:
                raise ValueError("wrong next arm or attempt already exists")
            from warm_session import session
            row = run_arm(opts.prepared, enrolled / opts.arm, opts.arm, reg, session)
            print(row["status"])
            return 0 if row["status"] == "completed" else 1
    elif opts.action == "smoke":
        if opts.out is None:
            p.error("smoke needs --out")
        opts.out.mkdir(mode=0o700)
        for arm in reg["arm_order"]:
            run = run_arm(opts.prepared, opts.out / arm, arm, reg, offline_session)
            if run["status"] != "completed" or len(run["turns"]) != 3:
                raise RuntimeError("fake session failed")
            for i in (1,2,3):
                if (opts.out / arm / f"milestone-{i}/offline-milestone").read_text() != str(i):
                    raise RuntimeError("milestone isolation failed")


if __name__ == "__main__":
    raise SystemExit(main())
