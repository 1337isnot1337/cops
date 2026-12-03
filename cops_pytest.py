"""Report pytest's structured failures from inside the single test process."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
LIMIT = 5


def short(text, limit=260):
    text = ' '.join(ANSI.sub('', text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


class Reports:
    def __init__(self):
        self.failures = []
        self.failed_reports = 0
        self.counts = {}
        self.keep_output = False

    def pytest_configure(self, config):
        opt = config.option
        reports = ('collectonly', 'markers', 'showfixtures', 'show_fixtures_per_test',
                   'setupplan', 'setuponly', 'setupshow', 'traceconfig')
        self.keep_output = (any(getattr(opt, name, False) for name in reports)
                            or getattr(opt, 'durations', None) is not None
                            or getattr(opt, 'cacheshow', None) is not None
                            or getattr(opt, 'capture', 'fd') in ('no', 'tee-sys')
                            or getattr(opt, 'verbose', 0) > 0
                            or getattr(opt, 'reportchars', 'fE') not in ('', 'fE'))

    def _record(self, report):
        self.failed_reports += 1
        if len(self.failures) >= LIMIT:
            return
        crash = getattr(report.longrepr, 'reprcrash', None)
        if crash:
            path = crash.path
            if os.path.isabs(path):
                path = os.path.relpath(path)
            location = f'{path}:{crash.lineno}'
            message = crash.message
        else:
            location = report.nodeid.split('::', 1)[0]
            message = str(report.longrepr)
        # Collection errors can include import advice and a traceback in the
        # message. Pytest's final E line names the underlying exception.
        lines = [ANSI.sub('', line).strip() for line in message.splitlines() if line.strip()]
        reasons = [line[1:].strip() for line in lines if re.match(r'^E\s+', line)]
        reason = ' '.join(lines) if crash else (reasons[-1] if reasons else ' '.join(lines[-2:]))
        self.failures.append({'node': short(report.nodeid), 'location': short(location),
                              'message': short(reason), 'phase': getattr(report, 'when', 'collect')})

    def pytest_collectreport(self, report):
        if report.failed:
            self._record(report)

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self._record(report)

    def pytest_sessionfinish(self, session):
        # With -qq pytest omits the summary line. Use its own categories so
        # xfails, xpasses and errors retain their reporter-defined meanings.
        terminal = session.config.pluginmanager.get_plugin('terminalreporter')
        if terminal is not None:
            self.counts = {name: len(reports) for name, reports in terminal.stats.items()
                           if name and reports}


def tail(log):
    with open(log, 'rb') as data:
        size = data.seek(0, os.SEEK_END)
        data.seek(max(0, size - 12000))
        return [ANSI.sub('', line).strip().strip('=').strip()
                for line in data.read().decode(errors='replace').splitlines() if line.strip()]


def worker(report_fd, log, json_mode, args):
    os.set_inheritable(report_fd, False)
    reporter = Reports()
    # Match the import root used by python -m pytest, including projects that
    # have a package in the current directory without installing it.
    if not getattr(sys.flags, 'safe_path', False):
        sys.path[0] = os.getcwd()
    sys.argv = ['pytest', *args]
    try:
        import pytest
    except ImportError as exc:
        print(exc, file=sys.stderr)
        status = 1
    else:
        status = int(pytest.main(args, plugins=[reporter]))
    sys.stdout.flush()
    sys.stderr.flush()
    lines = tail(log)
    summary = next((line for line in reversed(lines)
                    if re.search(r'\b(?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|collected|warnings?|no tests ran)\b.*\bin [\d.]+s\b', line)), '')
    if not summary:
        counts = ', '.join(f'{n} {outcome}' for outcome, n in reporter.counts.items())
        summary = counts or f'pytest exit {status}'
    details = list(reporter.failures)
    omitted = reporter.failed_reports - len(details)
    diagnostics = []
    if status and (not details or status not in (1, 2)):
        # Keep actual usage/import/interruption diagnostics even when pytest
        # exits before collection or its terminal plugin has been disabled.
        candidates = [short(line) for line in lines if line and line != summary]
        if status != 5 or summary == 'pytest exit 5':
            diagnostics = (['…'] if len(candidates) > 5 else []) + candidates[-5:]
    elif status == 2:
        diagnostics = [short(line) for line in lines if 'KeyboardInterrupt' in line][-1:]
    output = [f"{f['node']} {f['location']} {f['message']}" for f in details]
    if omitted:
        output.append(f'+{omitted} more failed reports')
    output.extend([*diagnostics, short(summary)])
    result = {'exit_code': status, 'summary': short(summary), 'failures': details,
              'omitted': omitted, 'diagnostics': diagnostics}
    keep_log = bool(status or reporter.keep_output or (summary == "pytest exit 0" and lines))
    if not status and any(a in ('--help', '-h', '--version', '-V') for a in args):
        keep_log = False
        info = Path(log).read_text(errors='replace').rstrip()
        if info:
            result['output'] = info
            output = [info]
    if keep_log:
        result['log'] = log
        output.append(f'log {log}')
    with os.fdopen(report_fd, 'w', encoding='utf-8', errors='backslashreplace') as display:
        print(json.dumps(result, ensure_ascii=True, separators=(',', ':')) if json_mode else '\n'.join(output),
              file=display)
    if not keep_log:
        os.unlink(log)
    return status


def run(args, json_mode):
    """Compiler-free entry point. The native supervisor uses the same pytest reporter."""
    with tempfile.TemporaryFile() as report:
        fd, log = tempfile.mkstemp(prefix='cops-pytest-', dir='/tmp')
        with os.fdopen(fd, 'wb') as full:
            cmd = [sys.executable, __file__, str(report.fileno()), log, 'json' if json_mode else 'text', *args]
            child = None
            pending = []
            def forward(signum, frame):
                if child is None:
                    pending.append(signum)
                else:
                    child.send_signal(signum)
            previous = {}
            try:
                for sig in (signal.SIGINT, signal.SIGTERM):
                    if signal.getsignal(sig) != signal.SIG_IGN:
                        previous[sig] = signal.signal(sig, forward)
                with subprocess.Popen(cmd, stdout=full, stderr=subprocess.STDOUT,
                                      pass_fds=(report.fileno(),)) as child:
                    for sig in pending:
                        child.send_signal(sig)
                    rc = child.wait()
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)
        status = rc if rc >= 0 else 128 - rc
        report.seek(0)
        display = report.read().decode('utf-8')
        if display:
            sys.stdout.write(display)
        else:
            result = {'exit_code': status, 'summary': 'pytest stopped before reporting', 'log': log}
            print(json.dumps(result, separators=(',', ':')) if json_mode else
                  f'pytest exit {status} before reporting\nlog {log}')
        return status


if __name__ == '__main__':
    sys.exit(worker(int(sys.argv[1]), sys.argv[2], sys.argv[3] == 'json', sys.argv[4:]))
