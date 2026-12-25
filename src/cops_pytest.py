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
NODE_CHARS = 260
GROUP_NAME_WINDOW = 2 * NODE_CHARS


def short(text, limit=260):
    text = ' '.join(ANSI.sub('', text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def clean_failure_message(text):
    return DIFF_BOILERPLATE.sub('', text).strip() or text


def failure_preview(text, compact, limit=340):
    # Keep internal spaces, but count visible tab escapes against the limit.
    text = text.replace('\t', r'\t')
    if len(text) <= limit:
        return text
    if not compact:
        return text[:limit - 1] + '…'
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
TRACE_LINKS = {
    'The above exception was the direct cause of the following exception:': 'from',
    'During handling of the above exception, another exception occurred:': 'while handling',
}
CHILD_FRAME = re.compile(r'^  File "(.+)", line (\d+)(?:, in (.+))?$')
CHILD_ERROR = re.compile(r'^[^\W\d]\w*(?:\.[^\W\d]\w*)*(?::.*)?$')


def child_traceback(value, *, with_frame=False, chained_only=False):
    # Bound work even when tests compare multi-megabyte process output.
    if type(value) is bytes:
        text = value[-65536:].decode('utf-8', errors='replace')
    elif type(value) is str:
        text = value[-65536:]
    else:
        return None
    if TRACE_HEADER not in text:
        return None
    frame = None
    chain = []
    lines = text.splitlines()
    for index, raw in enumerate(lines):
        line = ANSI.sub('', raw)
        if line == TRACE_HEADER:
            # A fresh, unrelated traceback replaces the previous one.
            link = None
            if chain and index == end + 4 and not lines[index - 3] and not lines[index - 1]:
                link = TRACE_LINKS.get(lines[index - 2])
            if not link:
                chain.clear()
            frame = ''
        elif line.lstrip(' +') == 'Exception Group Traceback (most recent call last):':
            frame = None
            chain.clear()
        elif frame is not None:
            match = CHILD_FRAME.fullmatch(line)
            if match:
                path, number, function = match.groups()
                if os.path.isabs(path) and path.startswith(os.getcwd().rstrip('/') + '/'):
                    path = os.path.relpath(path)
                frame = f'{path}:{number}' + (f' in {function}' if function else '')
            elif frame and CHILD_ERROR.fullmatch(line):
                chain.append((frame, line, link))
                end = index
                frame = None
    if frame is not None or not chain or (chained_only and len(chain) == 1):
        return None
    # Group on every frame and error before shortening the visible message.
    frame, error, link = chain[-1]
    if len(chain) == 1:
        diagnosis = f'{failure_preview(frame, True, 160)} {error}'
    else:
        final = f'{failure_preview(frame, True, 90)} {error}'
        source, cause, _ = chain[0]
        root = f'{failure_preview(source, True, 90)} {cause}'
        label = link if len(chain) == 2 else 'root'
        diagnosis = f'{failure_preview(final, True, 160)} | {label} {failure_preview(root, True, 140)}'
    return (tuple(chain), diagnosis) if with_frame else diagnosis


def child_status_message(message, *, chained_only=False):
    """Recover stderr from an explicit assertion message before clipping it."""
    if len(message) > 65536 or not message.startswith('AssertionError: ' + TRACE_HEADER + '\n'):
        return None, message
    # For "assert p.returncode == 0, p.stderr" pytest indents continuation
    # lines by two spaces, then appends the failed comparison.
    trace, _, rest = message.partition('\nassert ')
    status = rest.partition('\n')[0]
    if re.fullmatch(r'-?[0-9]+ == -?[0-9]+', status):
        child = child_traceback(trace.removeprefix('AssertionError: ').replace('\n  ', '\n'),
                                with_frame=True, chained_only=chained_only)
        if child:
            frame, diagnosis = child
            return frame, f'assert {status} | {diagnosis}'
    return None, message


def child_trace_plugin(pytest):
    # Keep pytest optional when importing the main CLI and generating its index.
    class ChildTracePlugin:
        matched = None
        interruption = None
        failure_stop = None

        def pytest_keyboard_interrupt(self, excinfo):
            # Pytest also raises Session.Interrupted for normal collection errors.
            if not isinstance(excinfo.value, pytest.Session.Interrupted):
                self.interruption = short(excinfo.exconly())

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_sessionfinish(self, session):
            # Make the reason available before the terminal reporter decides to compact.
            if session.shouldstop and not self.interruption:
                self.interruption = short(f'Interrupted: {session.shouldstop}')
            # --maxfail sets shouldfail and still exits with the normal failure status.
            if session.shouldfail:
                self.failure_stop = (short(session.shouldfail) if isinstance(session.shouldfail, str)
                                     else 'Stopped after failure')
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
            a, b = child_traceback(left, with_frame=True), child_traceback(right, with_frame=True)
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
                    report = outcome.get_result()
                    report.cops_child_frame, report.cops_child_traceback = matched[2]
                    break
                tb = tb.tb_next

    return ChildTracePlugin()


def shared_file(failure):
    """Return the FILE:: prefix common to every test name kept for this failure."""
    names = list((failure.get('names') or {'': failure['node']}).values())
    path, sep, _ = names[0].partition('::')
    return path + sep if sep and all(name.startswith(path + sep) for name in names) else ''


def grouped_names(failure):
    names = failure.get('names')
    if not names or len(names) == 1:
        return failure['node']
    first, *others = names.values()
    # Omit a repeated file path, or the whole test name for parameter variants.
    common = shared_file(failure)
    base, bracket, _ = first.partition('[')
    parameters = bracket and '::' in base and all(node.startswith(base + '[') for node in others)
    if parameters:
        common = base
        # Abbreviate a shared prefix before clipping the part that varies.
        shared = os.path.commonprefix(list(names.values()))
        if len(shared) > len(base) + 64 and any(len(n) > NODE_CHARS for n in names.values()):
            first, *others = [base + '[…' + name[len(shared) - 32:] for name in names.values()]
    if len({failure_preview(n, True, NODE_CHARS) for n in (first, *others)}) != len(names):
        return failure['node'] + ' …'
    first = failure_preview(first, True, NODE_CHARS)
    result = first
    shown = {first.removeprefix(common)}
    for i, node in enumerate(others, 1):
        name = node.removeprefix(common)
        if parameters:
            # Leave room for the leading space and a possible overflow marker.
            name = failure_preview(name, True, GROUP_EXTRA_CHARS - 3)
        reserve = 2 if i < len(others) else 0
        if (i >= GROUP_NODES or name in shown
                or len(result) + 1 + len(name) + reserve > len(first) + GROUP_EXTRA_CHARS):
            return result + ' …'
        shown.add(name)
        result += ' ' + name
    return result


def failure_lines(failures):
    locations = {}
    for failure in failures:
        locations.setdefault(failure['location'], []).append(failure)
    blocks = []
    shared = {}
    for rows in locations.values():
        # Print an error raised at several locations once, after all of them.
        diagnosis = rows[0].get('diagnosis') if len(rows) == 1 else None
        if diagnosis and diagnosis in shared:
            shared[diagnosis].extend(rows)
            continue
        if diagnosis:
            shared[diagnosis] = rows
        blocks.append(rows)
    lines = []
    for rows in blocks:
        merged = rows[0]['location'] != rows[-1]['location']
        heads = []
        file = ''
        for index, failure in enumerate(rows):
            location = failure['location']
            child = failure.get('child_traceback')
            detail = 'compared traceback: ' + child if child else failure['message']
            via = '' if child or not failure.get('via') else f" (via {failure['via']})"
            count = failure.get('reports', 1)
            prefix = f'{count}x ' if count > 1 else ''
            below = index and not merged
            where = '' if below else ' ' + location
            names = grouped_names(failure)
            if failure.get('phase') in ('setup', 'teardown'):
                prefix += failure['phase'] + ' '
            if (not below and failure.get('phase') == 'collect'
                    and (location == names or location.startswith(names + ':'))):
                where = location[len(names):]
            # The preceding names already show this file.
            names = names.removeprefix(file)
            file = shared_file(failure)
            head = f'{prefix}{names}{where}{via}'
            if merged:
                heads.append(head)
            else:
                lines.append(f"{'  ' if below else ''}{head} {detail}")
        if merged:
            lines.append(f"{', '.join(heads)} {detail}")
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
    def __init__(self, *, group_diagnostics=False, root=None):
        self.root = root
        self.groups = {} if group_diagnostics else None
        self.failures = []
        self.failed_reports = 0
        self.counts = {}
        self.keep_output = False

    def pytest_configure(self, config):
        self.keep_output = full_report_requested(config.option)
        self.root = config.rootpath

    def _record(self, report):
        self.failed_reports += 1
        if self.groups is None and len(self.failures) >= LIMIT:
            return
        crash = getattr(report.longrepr, 'reprcrash', None)
        frame = None
        if crash:
            path, lineno = crash.path, crash.lineno
            # unittest assertions can end in TestCase.fail. Pytest hides those
            # frames in its displayed traceback but retains them in reprcrash.
            if path == getattr(sys.modules.get('unittest.case'), '__file__', None):
                traceback = getattr(report.longrepr, 'reprtraceback', None)
                entries = getattr(traceback, 'reprentries', None)
                loc = entries and getattr(entries[-1], 'reprfileloc', None)
                if loc and loc.path and loc.lineno:
                    path, lineno = loc.path, loc.lineno
            if os.path.isabs(path):
                path = report_path(path)
            location = f'{path}:{lineno}'
            frame, message = child_status_message(crash.message, chained_only=self.groups is None)
        else:
            location = getattr(report, 'cops_collect_location', None) or report.nodeid.split('::', 1)[0]
            message = str(report.longrepr)
        # Collection errors can include import advice and a traceback in the
        # message. Pytest's final E line names the underlying exception.
        lines = [ANSI.sub('', line).strip() for line in message.splitlines() if line.strip()]
        reasons = [line[1:].strip() for line in lines if re.match(r'^E\s+', line)]
        if crash:
            reason = ' '.join(lines)
        elif (len(lines) == 6 and lines[0] == 'import file mismatch:'
              and lines[1].startswith('imported module ') and os.path.isabs(lines[2])):
            # The final two lines repeat the requested path and omit the loaded file.
            reason = f'import file mismatch: already imported {report_path(lines[2], self.root)}'
        else:
            reason = reasons[-1] if reasons else ' '.join(lines[-2:])
        diagnostic = clean_failure_message(reason)
        preview = diagnostic
        # Pytest may quote the last operand again to name its source. Keep
        # the complete original for grouping and for the individual JSON rows.
        if (self.groups is not None and crash and len(lines) == 2
                and lines[0].startswith(('assert ', 'AssertionError: assert '))
                and lines[1].startswith('+  where ')):
            value, _, source = lines[1].removeprefix('+  where ').partition(' = ')
            if source and len(value) >= 24 and lines[0].endswith(' ' + value):
                preview = f'{lines[0]} (from {source})'
        node = ' '.join(ANSI.sub('', report.nodeid).splitlines()).strip()
        failure = {'node': failure_preview(node, True, NODE_CHARS), 'location': short(location),
                   'message': failure_preview(preview, self.groups is not None),
                   'phase': getattr(report, 'when', 'collect')}
        child = getattr(report, 'cops_child_traceback', None)
        if child:
            failure['child_traceback'] = failure_preview(child, True, 381)
        else:
            via = caller_breadcrumb(report, failure['location'])
            if via:
                failure['via'] = via
        if self.groups is not None:
            # A subprocess traceback already locates the error. Ordinary
            # assertions need their source location as well as the message.
            key = ((failure['phase'], getattr(report, 'cops_child_frame', None), child) if child else
                   (failure['phase'], location, frame, diagnostic))
            # Retain a bounded window for shared-prefix comparisons and one overflow name.
            identity = node if len(node) <= GROUP_NAME_WINDOW else (len(node), hash(node))
            label = failure_preview(node, True, GROUP_NAME_WINDOW)
            previous = self.groups.get(key)
            if previous is not None:
                previous['reports'] += 1
                names = previous['names']
                if len(names) <= GROUP_NODES:
                    names.setdefault(identity, label)
                # Name a caller only when every grouped report shares it.
                if previous.get('via') != failure.get('via'):
                    previous.pop('via', None)
                return
            if len(self.groups) >= LIMIT:
                # A fixture can fail after the preview fills with assertions, or vice versa.
                # Keep the earliest groups in each phase and count displaced reports as omitted.
                phases = [row['phase'] for row in self.failures]
                crowded = max(phases, key=phases.count)
                if phases.count(crowded) > phases.count(failure['phase']) + 1:
                    last = next(k for k in reversed(self.groups) if k[0] == crowded)
                else:
                    # A repeated error on several lines should not crowd out
                    # a different diagnosis from the same phase.
                    peers = [k for k in self.groups if k[0] == failure['phase']]
                    diagnoses = [k[-2:] for k in peers]
                    last = next((k for k in reversed(peers) if diagnoses.count(k[-2:]) > 1), None)
                    if last is None or key[-2:] in diagnoses:
                        return
                del self.groups[last]
                self.failures = list(self.groups.values())
            failure['reports'] = 1
            failure['names'] = {identity: label}
            # Compare unshortened text, since different errors can share a preview.
            failure['diagnosis'] = key[-2:]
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
    if trace:
        for reason in (trace.failure_stop, trace.interruption):
            if reason and not any(reason in line for line in candidates[-5:]):
                candidates.append(reason)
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
