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
DIFF_BOILERPLATE = re.compile(
    r'(?:Omitting \d+ identical items?, use -vv to show|Use -v+ to (?:get more|show full) diff|Full diff:)\s*'
)
LIMIT = 5
GROUP_NODES = 8
GROUP_EXTRA_CHARS = 160


def short(text, limit=260):
    text = ' '.join(ANSI.sub('', text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def clean_failure_message(text):
    text = ' '.join(ANSI.sub('', text).split())
    cleaned = ' '.join(DIFF_BOILERPLATE.sub('', text).split())
    return cleaned or text


def failure_preview(text, compact, limit=340):
    if not compact or len(text) <= limit:
        return short(text, limit)
    # Diagnostic codes often appear at the end of long messages.
    tail = 80
    return text[:limit - tail - 1] + '…' + text[-tail:]


def report_path(path, start=None):
    try:
        return os.path.relpath(path, start)
    except ValueError:
        # Windows drives and UNC shares can have no common root.
        return str(path)


def _is_workspace_frame(path, cwd_prefix):
    if not path or path.startswith('<'):
        return False
    norm = os.path.normpath(path)
    if any(part in ('site-packages', 'dist-packages', '_pytest', 'pluggy') for part in Path(norm).parts):
        return False
    if os.path.isabs(norm):
        return norm.startswith(cwd_prefix)
    return not norm.startswith('..')


def caller_breadcrumb(report, crash_location):
    traceback = getattr(getattr(report, 'longrepr', None), 'reprtraceback', None)
    entries = getattr(traceback, 'reprentries', None)
    if not entries or len(entries) < 2:
        return None
    cwd = os.getcwd()
    cwd_prefix = cwd.rstrip(os.sep) + os.sep
    frames = []
    for entry in entries[:-1]:
        loc = getattr(entry, 'reprfileloc', None)
        if loc is None or not getattr(loc, 'path', None) or not getattr(loc, 'lineno', None):
            continue
        raw_path = str(loc.path)
        if not _is_workspace_frame(raw_path, cwd_prefix):
            continue
        rel = os.path.relpath(raw_path, cwd) if os.path.isabs(raw_path) else raw_path
        label = f'{rel}:{loc.lineno}'
        if label != crash_location and (not frames or frames[-1] != label):
            frames.append(label)
    if not frames:
        return None
    selected = frames if len(frames) <= 2 else [frames[0], frames[-1]]
    return short('>'.join(selected), 120)


TRACE_HEADER = 'Traceback (most recent call last):'
CHILD_FRAME = re.compile(r'^  File "(.+)", line (\d+)(?:, in (.+))?$')
CHILD_ERROR = re.compile(r'^[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::.*)?$')


def child_traceback(value):
    # Bound work even when tests compare multi-megabyte process output.
    if type(value) is bytes:
        text = value[-65536:].decode('utf-8', errors='replace')
    elif type(value) is str:
        text = value[-65536:]
    else:
        return None
    if TRACE_HEADER not in text:
        return None
    frame, diagnosis = None, None
    for raw in text.splitlines():
        line = ANSI.sub('', raw)
        if line == TRACE_HEADER:
            frame, diagnosis = '', None
        elif line.lstrip(' +') == 'Exception Group Traceback (most recent call last):':
            frame, diagnosis = None, None
        elif frame is not None and diagnosis is None:
            match = CHILD_FRAME.fullmatch(line)
            if match:
                path, number, function = match.groups()
                if os.path.isabs(path) and path.startswith(os.getcwd().rstrip('/') + '/'):
                    path = os.path.relpath(path)
                frame = f'{path}:{number}' + (f' in {function}' if function else '')
            elif frame and CHILD_ERROR.fullmatch(line):
                diagnosis = f'{short(frame, 160)} {short(line, 220)}'
    return diagnosis


def child_status_message(message):
    """Recover stderr from an explicit assertion message before clipping it."""
    if len(message) > 65536 or not message.startswith('AssertionError: ' + TRACE_HEADER + '\n'):
        return message
    # For "assert p.returncode == 0, p.stderr" pytest indents continuation
    # lines by two spaces, then appends the failed comparison.
    trace, _, rest = message.partition('\nassert ')
    status = rest.partition('\n')[0]
    if re.fullmatch(r'-?[0-9]+ == -?[0-9]+', status):
        child = child_traceback(trace.removeprefix('AssertionError: ').replace('\n  ', '\n'))
        if child:
            return f'assert {status} | {child}'
    return message


def child_trace_plugin(pytest):
    # Keep pytest optional when importing the main CLI and generating its index.
    class ChildTracePlugin:
        matched = None
        interruption = None

        def pytest_keyboard_interrupt(self, excinfo):
            # Pytest also raises Session.Interrupted for normal collection errors.
            if not isinstance(excinfo.value, pytest.Session.Interrupted):
                self.interruption = short(excinfo.exconly())

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_sessionfinish(self, session):
            # Make the reason available before the terminal reporter decides to compact.
            if session.shouldstop and not self.interruption:
                self.interruption = short(f'Interrupted: {session.shouldstop}')
            outcome = yield
            # pytest catches exits from finish hooks outside pytest_keyboard_interrupt.
            if outcome.excinfo and isinstance(outcome.excinfo[1], pytest.exit.Exception):
                self.interruption = short(f'Exit: {outcome.excinfo[1]}')

        def pytest_exception_interact(self, call, report):
            # Collection can turn the traceback into plain text. Keep only a
            # workspace location from the original exception while it exists.
            if call.when != 'collect' or not isinstance(call.excinfo.value, pytest.Collector.CollectError):
                return
            cause = call.excinfo.value.__cause__
            cwd_prefix = os.getcwd().rstrip(os.sep) + os.sep
            if isinstance(cause, SyntaxError):
                if (isinstance(cause.filename, str) and cause.lineno
                        and _is_workspace_frame(cause.filename, cwd_prefix)):
                    report.cops_collect_location = f'{report_path(cause.filename)}:{cause.lineno}'
            elif isinstance(cause, ImportError):
                from traceback import walk_tb
                for frame, lineno in walk_tb(cause.__traceback__):
                    path = frame.f_code.co_filename
                    if lineno and _is_workspace_frame(path, cwd_prefix):
                        report.cops_collect_location = f'{report_path(path)}:{lineno}'

        def pytest_assertrepr_compare(self, op, left, right):
            self.matched = None
            # Common subprocess assertion: (returncode, stderr) == (expected, "").
            # Inspect only the captured channel, with an exact empty peer.
            if type(left) is tuple and type(right) is tuple:
                if (op != '==' or len(left) != 2 or len(right) != 2
                        or type(left[0]) is not int or type(right[0]) is not int):
                    return
                left, right = left[1], right[1]
                if (type(left) is not type(right) or (type(left) is not bytes and type(left) is not str)
                        or (left and right)):
                    return
            if (op not in ('==', '!=') or (type(left) is not bytes and type(left) is not str)
                    or (type(right) is not bytes and type(right) is not str)):
                return
            a, b = child_traceback(left), child_traceback(right)
            if bool(a) == bool(b):
                return
            # Rewritten assertions invoke this hook inside the failing expression.
            # Store only its identity and line, never the frame or its locals.
            frame = sys._getframe(1)
            while frame and '@pytest_ar' not in frame.f_globals:
                frame = frame.f_back
            if frame:
                self.matched = (id(frame), frame.f_lineno, a or b)

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(self, item, call):
            outcome = yield
            matched, self.matched = self.matched, None
            if not matched or not call.excinfo or not isinstance(call.excinfo.value, AssertionError):
                return
            tb = call.excinfo.value.__traceback__
            while tb is not None:
                if (id(tb.tb_frame), tb.tb_lineno) == matched[:2]:
                    outcome.get_result().cops_child_traceback = matched[2]
                    break
                tb = tb.tb_next

    return ChildTracePlugin()


def grouped_names(failure):
    first = failure['node']
    others = failure.get('others')
    if not others:
        return first
    # Omit a repeated file path, or the whole test name for parameter variants.
    path, sep, _ = first.partition('::')
    common = path + sep if sep and all(name.startswith(path + sep) for name in others) else ''
    base, bracket, _ = first.partition('[')
    if bracket and '::' in base and all(node.startswith(base + '[') for node in others):
        common = base
    result = first
    for i, node in enumerate(others, 1):
        name = node.removeprefix(common)
        if i >= GROUP_NODES or len(result) + 1 + len(name) > len(first) + GROUP_EXTRA_CHARS:
            return result + ' …'
        result += ' ' + name
    return result


def failure_lines(failures):
    locations = {}
    for failure in failures:
        locations.setdefault(failure['location'], []).append(failure)
    lines = []
    for location, rows in locations.items():
        for index, failure in enumerate(rows):
            child = failure.get('child_traceback')
            detail = 'compared traceback: ' + child if child else failure['message']
            via = '' if child or not failure.get('via') else f" (via {failure['via']})"
            count = failure.get('reports', 1)
            prefix = f'{count}x ' if count > 1 else ''
            indent = '  ' if index else ''
            where = '' if index else ' ' + location
            names = grouped_names(failure)
            if (not index and failure.get('phase') == 'collect'
                    and (location == names or location.startswith(names + ':'))):
                where = location[len(names):]
            lines.append(f'{indent}{prefix}{names}{where}{via} {detail}')
    return lines


def full_report_requested(opt, reportchars=('', 'fE')):
    reports = ('collectonly', 'markers', 'showfixtures', 'show_fixtures_per_test',
               'setupplan', 'setuponly', 'setupshow', 'traceconfig')
    return (any(getattr(opt, name, False) for name in reports)
            or getattr(opt, 'durations', None) is not None
            or getattr(opt, 'cacheshow', None) is not None
            or getattr(opt, 'capture', 'fd') in ('no', 'tee-sys')
            or getattr(opt, 'verbose', 0) > 0
            or getattr(opt, 'reportchars', 'fE') not in reportchars)


class Reports:
    def __init__(self, *, group_diagnostics=False):
        self.groups = {} if group_diagnostics else None
        self.failures = []
        self.failed_reports = 0
        self.counts = {}
        self.keep_output = False

    def pytest_configure(self, config):
        self.keep_output = full_report_requested(config.option)

    def _record(self, report):
        self.failed_reports += 1
        if self.groups is None and len(self.failures) >= LIMIT:
            return
        crash = getattr(report.longrepr, 'reprcrash', None)
        if crash:
            path = crash.path
            if os.path.isabs(path):
                path = report_path(path)
            location = f'{path}:{crash.lineno}'
            message = child_status_message(crash.message) if self.groups is not None else crash.message
        else:
            location = getattr(report, 'cops_collect_location', None) or report.nodeid.split('::', 1)[0]
            message = str(report.longrepr)
        # Collection errors can include import advice and a traceback in the
        # message. Pytest's final E line names the underlying exception.
        lines = [ANSI.sub('', line).strip() for line in message.splitlines() if line.strip()]
        reasons = [line[1:].strip() for line in lines if re.match(r'^E\s+', line)]
        reason = ' '.join(lines) if crash else (reasons[-1] if reasons else ' '.join(lines[-2:]))
        diagnostic = clean_failure_message(reason)
        failure = {'node': short(report.nodeid), 'location': short(location),
                   'message': failure_preview(diagnostic, self.groups is not None),
                   'phase': getattr(report, 'when', 'collect')}
        child = getattr(report, 'cops_child_traceback', None)
        if child:
            failure['child_traceback'] = child
        else:
            via = caller_breadcrumb(report, failure['location'])
            if via:
                failure['via'] = via
        if self.groups is not None:
            # A subprocess traceback already locates the error. Ordinary
            # assertions need their source location as well as the message.
            key = ((failure['phase'], child) if child else
                   (failure['phase'], location, diagnostic))
            previous = self.groups.get(key)
            if previous is not None:
                previous['reports'] += 1
                # Keep one extra name to signal overflow, even for very large suites.
                others = previous.setdefault('others', [])
                node = failure['node']
                if len(others) < GROUP_NODES and node != previous['node'] and node not in others:
                    others.append(node)
                # Name a caller only when every grouped report shares it.
                if previous.get('via') != failure.get('via'):
                    previous.pop('via', None)
                return
            if len(self.groups) >= LIMIT:
                return
            failure['reports'] = 1
            self.groups[key] = failure
        # The structured API retains individual failure rows in input order.
        elif hasattr(report, '_sub_test_description') and failure in self.failures:
            return
        self.failures.append(failure)

    def omitted(self):
        return self.failed_reports - sum(row.get('reports', 1) for row in self.failures)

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
    if os.name == 'nt':
        # Popen on Windows passes the report as stdout, not a POSIX descriptor.
        # Give pytest the same combined log as the Unix supervisor.
        report_fd = os.dup(1)
        with open(log, 'wb') as full:
            os.dup2(full.fileno(), 1)
            os.dup2(full.fileno(), 2)
    os.set_inheritable(report_fd, False)
    reporter = Reports(group_diagnostics=not json_mode)
    trace = None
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
        trace = child_trace_plugin(pytest)
        status = int(pytest.main(args, plugins=[reporter, trace]))
    sys.stdout.flush()
    sys.stderr.flush()
    lines = tail(log)
    summary = next((line for line in reversed(lines)
                    if re.search(r'\b(?:passed|failed|errors?|skipped|xfailed|xpassed|deselected|collected|warnings?|no tests ran)\b.*\bin [\d.]+s\b', line)), '')
    if not summary:
        counts = ', '.join(f'{n} {outcome}' for outcome, n in reporter.counts.items())
        summary = counts or f'pytest exit {status}'
    details = list(reporter.failures)
    omitted = reporter.omitted()
    candidates = []
    if status and (not details or status not in (1, 2)):
        # Keep actual usage/import/interruption diagnostics even when pytest
        # exits before collection or its terminal plugin has been disabled.
        if status != 5 or summary == 'pytest exit 5':
            candidates = [short(line) for line in lines if line and line != summary]
    if trace and trace.interruption and not any(trace.interruption in line for line in candidates[-5:]):
        candidates.append(trace.interruption)
    diagnostics = (['…'] if len(candidates) > 5 else []) + candidates[-5:]
    output = failure_lines(details)
    if omitted:
        output.append(f'+{omitted} more failed reports')
    output.extend([*diagnostics, short(summary)])
    result = {'exit_code': status, 'summary': short(summary), 'failures': details,
              'omitted': omitted, 'diagnostics': diagnostics}
    # An explicit pytest.exit(returncode=0) can follow failed reports.
    keep_log = bool(status or reporter.failed_reports or reporter.keep_output
                    or (summary == "pytest exit 0" and lines))
    if not status and not reporter.failed_reports and any(a in ('--help', '-h', '--version', '-V') for a in args):
        keep_log = False
        info = Path(log).read_text(errors='replace').rstrip()
        if info:
            result['output'] = info
            output = [info]
    if keep_log:
        result['log'] = log
        output.append(f'log {log}')
    elif os.name == 'nt':
        # Windows cannot unlink a successful run's log while either stream is open.
        with open(os.devnull, 'wb') as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
    with os.fdopen(report_fd, 'w', encoding='utf-8', errors='backslashreplace', newline='\n') as display:
        print(json.dumps(result, ensure_ascii=True, separators=(',', ':')) if json_mode else '\n'.join(output),
              file=display)
    if not keep_log:
        os.unlink(log)
    return status


def run(args, json_mode):
    """Compiler-free entry point. The native supervisor uses the same pytest reporter."""
    with tempfile.TemporaryFile() as report:
        fd, log = tempfile.mkstemp(prefix='cops-pytest-')
        with os.fdopen(fd, 'wb') as full:
            cmd = [sys.executable, __file__, str(report.fileno()), log, 'json' if json_mode else 'text', *args]
            if os.name == 'nt':
                full.close()
                destination = dict(stdout=report)
            else:
                destination = dict(stdout=full, stderr=subprocess.STDOUT, pass_fds=(report.fileno(),))
            child = None
            pending = []
            def forward(signum, frame):
                if child is None:
                    pending.append(signum)
                else:
                    child.send_signal(signum)
            previous = {}
            try:
                for sig in (() if os.name == 'nt' else (signal.SIGINT, signal.SIGTERM)):
                    if signal.getsignal(sig) != signal.SIG_IGN:
                        previous[sig] = signal.signal(sig, forward)
                with subprocess.Popen(cmd, **destination) as child:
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
