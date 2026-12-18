"""Compare worker reply bytes and encode/decode CPU offline. No SSH, disk I/O or sleeps are timed."""
import base64
import io
import json
from pathlib import Path
from statistics import median
import sys
from time import process_time_ns
from types import SimpleNamespace
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cops
import cops_remote

IDENTITY = dict(hostname='fixture', user='worker', home='/home/worker', system='Linux', release='6.8.0')


def watch():
    for i in range(60):
        stamp = f'2026-10-08T14:{i // 12:02}:{5 * (i % 12):02}.122980+00:00'
        status = dict(job_id='task-0042', status='running' if i < 59 else 'completed',
                      stage='build', progress=f'{i + 1}/60')
        result = dict(file='/srv/project/run.json', observed_at=stamp, updated_at=stamp, age_seconds=0.1,
                      summary=cops.job_summary(status), terminal=i == 59, failed=False, process=None,
                      event='change' if i else 'initial')
        yield result, cops.job_lines(result), dict(snapshot=result, result=status)


def journal():
    text = '\n'.join(f'2026-10-08T14:00:{i:02}Z worker-{i % 8} INFO completed item {i} '
                     f'batch 0 elapsed {i * 19 % 472}ms retries=0' for i in range(50))
    yield dict(unit='worker', text=text, warning=''), [text], None


def codec(command, records, previous):
    words = command.split()
    args = cops.parser(words[0]).parse_args([*words, '--host', 'fixture.invalid'])
    # Capture the real sender before the worker script is packed. Only the
    # threshold changes between runs, including when the source index is stale.
    with patch.object(zlib, 'compress', wraps=zlib.compress) as pack:
        cops_remote.worker_script(args)
    program, payload = pack.call_args.args[0].split(b'\0', 1)
    sender = program[program.index(b'def send('):program.index(b'cops.REMOTE_CHANNEL=send')]
    if b'len(data)>=768' not in sender:
        raise ValueError('unexpected worker threshold')
    if previous:
        sender = sender.replace(b'len(data)>=768', b'len(data)>=8192')
    output = io.BytesIO()
    scope = dict(json=json, zlib=zlib, base64=base64, p=json.loads(payload), identity=IDENTITY,
                 sys=SimpleNamespace(stdout=SimpleNamespace(buffer=output)))
    exec(sender, scope)
    send = scope['send']

    def run():
        output.seek(0)
        output.truncate()
        for record in records:
            send(*record)
        wire = output.getvalue()
        return len(wire), [cops_remote.worker_packet(line) for line in wire.splitlines()]
    return run


def measure(command, fixture):
    records = list(fixture())
    runs = [codec(command, records, previous) for previous in (True, False)]
    before, after = [run() for run in runs]
    if before[1] != after[1] or len(after[1]) != len(records) or after[0] >= before[0]:
        raise ValueError(f'expected identical decoded results and fewer bytes for {command}')
    samples = [[], []]
    for trial in range(20):
        for i in (trial % 2, 1 - trial % 2):
            start = process_time_ns()
            runs[i]()
            samples[i].append(process_time_ns() - start)
    return dict(command=command, records=len(records), reply_bytes=[before[0], after[0]],
                median_cpu_ms=[round(median(values) / 1e6, 4) for values in samples])


if __name__ == '__main__':
    print(json.dumps(dict(threshold_bytes=[8192, 768], trials=20, python=sys.version.split()[0],
                          zlib=zlib.ZLIB_RUNTIME_VERSION, cases=[
                              measure('job watch run.json --save snapshot.json --json', watch),
                              measure('service log worker -n50', journal),
                          ]), indent=2))
