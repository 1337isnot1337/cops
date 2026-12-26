"""Opt-in compact terminal output for ordinary, piped pytest runs."""
from collections import Counter
from itertools import zip_longest
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import tempfile

import pytest
from _pytest.terminal import TerminalReporter

from cops_pytest import ANSI, Reports, child_trace_plugin, failure_lines, failure_preview, report_path, short

SILENT_SUMMARY_MODULES = frozenset(('_hypothesis_pytestplugin', 'xdist.plugin', 'xdist.dsession'))
SHORT_OPTS_WITH_VALUE = frozenset('kmocpWrnb')
BUILTIN_SECTIONS = re.compile(
    r'^(?:test session starts|ERRORS|FAILURES|PASSES|XPASSES|XFAILURES|'
    r'warnings summary(?: \(final\))?|short test summary info|'
    r'passes|slowest (?:\d+ )?durations)$'
)
COLLECTED_LINE = re.compile(
    r'(?:collecting \.\.\.\s*)?collected \d+ items?'
    r'(?: / \d+ (?:errors?|deselected|skipped|selected))*'
)


def _argfile_words(words, base):
    # pytest reads @FILE arguments one per line, as argparse does.
    for word in words:
        s = str(word)
        if s.startswith('@') and len(s) > 1:
            try:
                lines = (base / s[1:]).read_text().splitlines()
            except (OSError, UnicodeDecodeError):
                yield s
            else:
                yield from _argfile_words(lines, base)
        else:
            yield s


def _explicit_options(config):
    # pytest puts PYTEST_ADDOPTS before the command line arguments.
    words = (*shlex.split(os.environ.get('PYTEST_ADDOPTS', '')), *config.invocation_params.args)
    # Only an explicit -o addopts=... makes these options user requests.
    # pytest resolves repeated overrides and splits the winning value.
    if any(item.startswith('addopts=') for item in config.option.override_ini or ()):
        words = (*config.getini('addopts'), *words)
    flags = {'verbose': False, 'color': False, 'durations': False, 'reportchars': False}
    it = _argfile_words(words, Path(config.invocation_params.dir))
    for word in it:
        s = str(word)
        if s == '--':
            break
        if s == '--verbose':
            flags['verbose'] = True
        elif s == '--verbosity' or s.startswith('--verbosity='):
            value = s[len('--verbosity='):] if '=' in s else str(next(it, ''))
            if value.isdigit() and int(value) > 0:
                flags['verbose'] = True
        elif s == '--color':
            flags['color'] = True
            next(it, None)
        elif s.startswith('--color='):
            flags['color'] = True
        elif s == '--durations':
            flags['durations'] = True
            next(it, None)
        elif s.startswith('--durations='):
            flags['durations'] = True
        elif s == '--report-chars':
            flags['reportchars'] = True
            next(it, None)
        elif s.startswith('--report-chars='):
            flags['reportchars'] = True
        elif s.startswith('--'):
            continue
        elif s.startswith('-') and len(s) > 1:
            rest = s[1:]
            for idx, ch in enumerate(rest):
                if ch == 'v':
                    flags['verbose'] = True
                elif ch == 'r':
                    flags['reportchars'] = True
                    if idx + 1 == len(rest):
                        next(it, None)
                    break
                elif ch in SHORT_OPTS_WITH_VALUE:
                    if idx + 1 == len(rest):
                        next(it, None)
                    break
    return flags


def _custom_reporter(config):
    relay = config.pluginmanager.hook
    for hook in (relay.pytest_report_teststatus, relay.pytest_report_collectionfinish):
        if any(not impl.function.__module__.startswith('_pytest.') for impl in hook.get_hookimpls()):
            return True
    for impl in relay.pytest_terminal_summary.get_hookimpls():
        mod = impl.function.__module__
        if not mod.startswith('_pytest.') and mod not in SILENT_SUMMARY_MODULES:
            return True
    return False


def _has_custom_log_output(log, session, terminal):
    """Detect custom header or plugin summary output actually emitted into the log."""
    relay = session.config.pluginmanager.hook
    show_header = (
        session.config.option.verbose >= 0
        and not getattr(session.config.option, 'no_header', False)
    )
    has_custom_header = show_header and any(
        not impl.function.__module__.startswith('_pytest.')
        for impl in relay.pytest_report_header.get_hookimpls()
    )
    has_silent_summary = any(
        impl.function.__module__ in SILENT_SUMMARY_MODULES
        for impl in relay.pytest_terminal_summary.get_hookimpls()
    )
    if not has_custom_header and not has_silent_summary:
        return False
    builtin_headers = set(terminal.pytest_report_header(session.config)) if has_custom_header else set()
    explicit = getattr(session.config, '_cops_explicit_opts', {})
    in_header = has_custom_header
    log.seek(0)
    for raw in log:
        for part in raw.split('\r'):
            text = ANSI.sub('', part).strip()
            if not text:
                continue
            if in_header:
                if re.fullmatch(r'collecting (?:\.\.\.|\d+ items?).*', text):
                    continue
                if COLLECTED_LINE.fullmatch(text):
                    in_header = False
                    continue
                if re.fullmatch(r'=+ test session starts =+', text):
                    continue
                if (text in builtin_headers
                        or re.fullmatch(r'platform \S+ -- Python [^, ]+, pytest-[^, ]+, pluggy-\S+(?: -- .+)?', text)
                        or text.startswith(('rootdir:', 'configfile:', 'testpaths:', 'plugins:', 'cachedir:', 'using:'))):
                    continue
                # Hypothesis prints a single default profile line under config-only -v.
                if not explicit.get('verbose') and text.startswith("hypothesis profile '"):
                    continue
                if has_custom_header:
                    return True
                in_header = False
            if has_silent_summary and text.startswith('===') and text.endswith('==='):
                title = text.strip('= ')
                if (title and not BUILTIN_SECTIONS.fullmatch(title)
                        and not re.search(r'\bin [\d.]+s\b', title)):
                    return True
    return False


def _is_agent_output_stream(stream):
    try:
        fd = stream.fileno()
        mode = os.fstat(fd).st_mode
    except (AttributeError, OSError, ValueError):
        return False
    if stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
        return True
    # Claude Code's Bash tool captures stdout to a per-task regular file under
    # /tmp/claude-<uid>/.../<session-id>/tasks/<id>.output, while deliberate
    # `pytest > out.txt` redirects point elsewhere and must stay uncompacted.
    if stat.S_ISREG(mode) and os.environ.get('CLAUDECODE') == '1':
        try:
            if sys.platform == 'darwin':
                import fcntl
                path = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
                target = os.fsdecode(path.partition(b'\0')[0])
            else:
                target = os.readlink(f'/proc/self/fd/{fd}')
        except (AttributeError, ImportError, OSError):
            return False
        sid = os.environ.get('CLAUDE_CODE_SESSION_ID', '')
        folder, _, name = target.rpartition('/')
        if name.endswith('.output') and folder.endswith('/tasks'):
            return bool((sid and folder.endswith(f'/{sid}/tasks')) or re.search(r'/claude-\d+/.+/tasks$', folder))
    # Antigravity CLI's run_command gives each command its own PTY with TERM=dumb
    # and ANTIGRAVITY_CONVERSATION_ID. A terminal emulator or multiplexer opened
    # from such a command sets its own TERM, so a human there keeps the full report.
    if (stat.S_ISCHR(mode) and os.environ.get('ANTIGRAVITY_CONVERSATION_ID')
            and os.environ.get('TERM') == 'dumb'):
        return True
    return False


def _ordinary_pipe(config, terminal):
    explicit = _explicit_options(config)
    config._cops_explicit_opts = explicit
    if (type(terminal) is not TerminalReporter
            or not callable(getattr(terminal, 'build_summary_stats_line', None))):
        return False
    if config.option.verbose > 0 and explicit['verbose']:
        return False
    for feature in ('assertions', 'test_cases'):
        key = 'verbosity_' + feature
        if (any(item.startswith(key + '=') for item in config.option.override_ini or ())
                and hasattr(config, 'get_verbosity') and config.get_verbosity(feature) > 0):
            return False
    if config.option.verbose < -1:
        return False
    writer = getattr(terminal, '_tw', None)
    stream = getattr(writer, '_file', None)
    if not _is_agent_output_stream(stream):
        # This includes a human terminal, deliberate file redirection and ID 26's full log.
        return False
    opt = config.option
    allowed = ('', 'fE')
    # A project's pyproject.toml/pytest.ini addopts may set -rsfE, -ra, -v, --color=yes,
    # or --durations for human terminals. Honor explicit CLI/PYTEST_ADDOPTS requests,
    # while compacting inherited config defaults on piped agent runs.
    if not explicit['reportchars'] and opt.reportchars:
        if set(opt.reportchars) <= set('sfEarxXpP'):
            allowed += (opt.reportchars,)
    if opt.color == 'yes' and explicit['color']:
        return False
    if opt.durations is not None and explicit['durations']:
        return False
    if opt.tbstyle not in ('auto', 'short'):
        return False
    if any(getattr(opt, name, False) for name in (
            'collectonly', 'markers', 'showfixtures', 'show_fixtures_per_test',
            'setupplan', 'setuponly', 'setupshow', 'traceconfig')):
        return False
    if getattr(opt, 'cacheshow', None) is not None:
        return False
    if getattr(opt, 'capture', 'fd') in ('no', 'tee-sys'):
        return False
    if getattr(opt, 'reportchars', 'fE') not in allowed:
        return False
    explicit_checks = ('help', 'version', 'usepdb', 'trace', 'debug', 'fulltrace', 'showlocals',
                       'no_summary', 'xfail_tb', 'pastebin', 'log_cli_level', 'xmlpath')
    if any(getattr(opt, name, None) for name in explicit_checks):
        return False
    if config.pluginmanager.hasplugin('logging') and config.getini('log_cli'):
        return False
    return not _custom_reporter(config)


def _write_report(stream, text):
    try:
        stream.write(text)
    except UnicodeEncodeError:
        # The UTF-8 log can contain characters a Windows pipe cannot encode.
        stream.write(text.encode(stream.encoding, 'backslashreplace').decode(stream.encoding))


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    config = session.config
    terminal = config.pluginmanager.getplugin('terminalreporter')
    if not _ordinary_pipe(config, terminal):
        return
    try:
        log = tempfile.NamedTemporaryFile(mode='w+', encoding='utf-8', errors='backslashreplace',
                                          prefix='cops-pytest-', delete=False)
    except OSError:
        return
    # Redirect only the built-in reporter. Other stdout/stderr and files written
    # by the program keep their original destination.
    stream = terminal._tw._file
    terminal._tw._file = log
    config._cops_agent_compact = True
    config._cops_agent_compacted = False
    trace = child_trace_plugin(pytest)
    config.pluginmanager.register(trace)

    def restore():
        if not log.closed:
            terminal._tw._file = stream
            log.flush()
            log.seek(0)
            for chunk in iter(lambda: log.read(65536), ''):
                _write_report(stream, chunk)
            log.close()
            os.unlink(log.name)

    # Even a plugin exception during startup/teardown must restore the writer.
    config.add_cleanup(restore)
    config._cops_agent_output = (terminal, stream, log, trace)


def _project_reasons(log, terminal, summary):
    """Keep pytest's own folded reasons. Fall back if the footer is unfamiliar."""
    remaining = {}
    for flag, label, key in (('s', 'SKIPPED', 'skipped'), ('x', 'XFAIL', 'xfailed'), ('X', 'XPASS', 'xpassed')):
        if flag not in terminal.reportchars:
            continue
        reports = terminal.stats.get(key, ())
        remaining[label] = len(reports)
        # A continuation could itself look like a FAILED or ERROR row.
        for report in reports:
            reason = getattr(report, 'wasxfail', '')
            if flag == 's':
                if not isinstance(getattr(report, 'longrepr', None), tuple) or not report.longrepr:
                    return None
                reason = report.longrepr[-1]
            if '\n' in str(reason) or '\r' in str(reason):
                return None
    if not any(remaining.values()):
        return []
    # Captured test output can contain a whole, convincing copy of a footer.
    # Start at the real end. Leave oversized summaries in their original form.
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - 65536))
    lines = log.read().splitlines()
    if not lines or not ANSI.sub('', lines.pop()).lstrip('= ').startswith(summary + ' in '):
        return None
    rows = []
    for line in reversed(lines):
        text = ANSI.sub('', line).strip()
        if re.fullmatch(r'=+ short test summary info =+', text):
            return rows[::-1] if not any(remaining.values()) else None
        if text.startswith(('FAILED ', 'ERROR ')):
            continue
        label = text.partition(' ')[0]
        if label not in remaining:
            return None
        folded = re.match(r'SKIPPED \[([1-9]\d{0,8})\] ', text)
        remaining[label] -= int(folded[1]) if folded else 1
        rows.append(text)
    return None


def _ordinary_pass(log, session, terminal, summary, reasons=()):
    verbose = session.config.option.verbose
    normal = verbose >= 0
    explicit = getattr(session.config, '_cops_explicit_opts', {})
    allow_durations = session.config.option.durations is not None and not explicit.get('durations')
    # The built-in reporter supplies the actual root, config, testpaths and
    # installed-plugin lines. Unrecognized project messages restore full stdout.
    headers = set(terminal.pytest_report_header(session.config)) if normal else set()
    if any('WARNING:' in line for line in headers):
        return False
    paths = ({report_path(path, terminal.startpath) for path in {item.path for item in session.items}}
             if normal else set())
    progress = re.compile(r'[.sxXPuy-]*(?:\s*\[\s*\d+%\])?')
    verbose_item = re.compile(r'^(?:(.+?)::.*\s+(?:PASSED|SKIPPED|XFAIL|XPASS)(?:\s+\[\s*\d+%\])?|(?:PASSED|SKIPPED|XFAIL|XPASS)\s+(.+?)::.*)$')
    duration_row = re.compile(r'^(?:\d+\.\d+s\s+(?:call|setup|teardown)\s+.*|\(\d+ durations < [\d.]+s hidden\..*\))$')
    # Pytest groups skipped and xfailed subtests with ordinary tests in stats.
    subtests = {'u': len(terminal.stats.get('subtests passed', ()))}
    for mark, key in (('-', 'skipped'), ('y', 'xfailed')):
        subtests[mark] = sum(type(r).__module__ == '_pytest.subtests' for r in terminal.stats.get(key, ()))
    in_durations = False
    reason_rows = set(reasons)
    log.seek(0)
    for line in log:
        for part in line.split('\r'):
            text = ANSI.sub('', part).strip()
            if not text:
                continue
            if reason_rows and (text in reason_rows or re.fullmatch(r'=+ (?:short test summary info|XPASSES) =+', text)):
                in_durations = False
                continue
            if in_durations:
                if text.startswith('=') and text.endswith('=') and text.strip('= ').startswith(summary + ' in '):
                    in_durations = False
                    continue
                if duration_row.fullmatch(text):
                    continue
                return False
            if normal:
                if text in headers:
                    headers.remove(text)
                    continue
                if not explicit.get('verbose') and text.startswith("hypothesis profile '"):
                    continue
                if re.fullmatch(r'=+ test session starts =+', text):
                    continue
                if allow_durations and re.fullmatch(r'=+ slowest (?:\d+ )?durations =+', text):
                    in_durations = True
                    continue
                if text.startswith('=') and text.endswith('=') and text.strip('= ').startswith(summary + ' in '):
                    continue
                if (re.fullmatch(r'platform \S+ -- Python [^, ]+, pytest-[^, ]+, pluggy-\S+(?: -- .+)?', text)
                        or re.fullmatch(r'collecting (?:\.\.\.|\d+ items?).*', text)
                        or COLLECTED_LINE.fullmatch(text)
                        or re.fullmatch(r'cachedir: .*', text)):
                    continue
                if verbose > 0:
                    m = verbose_item.fullmatch(text)
                    if m and (m[1] or m[2]) in paths:
                        continue
                named = re.fullmatch(r'(.+) ([.sxXPuy-]+(?: +\[ *\d+%\])?)', text)
                if named and named[1] in paths:
                    text = named[2]
            if text.startswith(summary + ' in '):
                continue
            if not progress.fullmatch(text):
                return False
            for mark in subtests:
                subtests[mark] -= text.count(mark)
                if subtests[mark] < 0:
                    return False
    return True


def warning_line(report, limit=None):
    message = getattr(report, 'message', '')
    location = getattr(report, 'fslocation', None)
    if not isinstance(message, str):
        return ''
    # Pytest prefixes its warning text with the path and line reported separately.
    start = 0
    if location:
        prefix = f'{location[0]}:{location[1]}: '
        if message.startswith(prefix):
            start = len(prefix)
    stop = start + limit if limit is not None else len(message)
    end = message.find('\n', start, stop)
    return message[start:stop if end < 0 else end]


def grouped_warnings(warnings, limit=2):
    cwd_prefix = os.getcwd().rstrip(os.sep) + os.sep
    counts = Counter()
    in_workspace = {}
    order = {}
    for idx, report in enumerate(warnings):
        # Group before clipping so distinct diagnostic codes keep their own counts.
        text = ' '.join(ANSI.sub('', warning_line(report)).split())
        if not text:
            continue
        counts[text] += 1
        order.setdefault(text, idx)
        loc = getattr(report, 'fslocation', None)
        path = str(loc[0]) if loc else ''
        if path and (not os.path.isabs(path) or path.startswith(cwd_prefix)):
            in_workspace[text] = True
    ranked = sorted(counts, key=lambda t: (not in_workspace.get(t, False), -counts[t], order[t]))
    out = []
    for text in ranked[:limit]:
        n = counts[text]
        preview = failure_preview(text, True, 160)
        out.append(f'warn {n}x {preview}' if n > 1 else f'warn {preview}')
    return out


def _failure_lines(failures):
    lines = failure_lines(failures)
    # A location with mixed errors can repeat a diagnosis also shown elsewhere.
    # Try sharing the full diagnosis instead, accounting for repeated locations.
    diagnoses = {}
    for failure in failures:
        diagnoses.setdefault(failure['diagnosis'], []).append(failure)
    if len(diagnoses) < len(lines):
        grouped = [line for rows in diagnoses.values() for line in failure_lines(rows)]
        # A long run of letters can cost less than a short path with many
        # separators and numbers. Compare rough token counts as well as length.
        def estimate(rows):
            return sum(len(re.findall(r'[A-Za-z]{1,8}|[0-9]{1,3}|\S', line)) for line in rows)

        if (len(grouped) < len(lines) and sum(map(len, grouped)) < sum(map(len, lines))
                and estimate(grouped) < estimate(lines)):
            return grouped
    return lines


def _duration_from_log(log, summary):
    log.seek(0)
    duration = ''
    prefix = summary + ' in '
    for raw in log:
        text = ANSI.sub('', raw).strip().strip('= ').strip()
        if text.startswith(prefix):
            duration = text[len(summary):].strip()
    return duration


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session):
    outcome = yield
    state = getattr(session.config, '_cops_agent_output', None)
    if state is None or outcome.excinfo:
        return
    terminal, stream, log, trace = state
    # Conftest plugins may also be discovered during collection.
    if trace.interruption or _custom_reporter(session.config):
        return
    status = int(session.exitstatus)
    reports = Reports(group_diagnostics=True, root=session.config.rootpath)
    # A long list of assertion failures can fill all five groups before the first fixture error.
    for pair in zip_longest(terminal.stats.get('failed', ()), terminal.stats.get('error', ())):
        for entry in pair:
            if getattr(entry, 'failed', False):
                reports._record(entry)
    if status not in (0, 1, 2) or (status and not reports.failed_reports):
        # Interrupted/internal/usage/empty-suite diagnostics deserve the ordinary report.
        return
    parts, _ = terminal.build_summary_stats_line()
    summary = ', '.join(text for text, _ in parts)
    if not summary:
        return
    warnings = terminal.stats.get('warnings', [])
    reasons = _project_reasons(log, terminal, summary)
    if reasons is None:
        log.seek(0, os.SEEK_END)
        return
    if _has_custom_log_output(log, session, terminal):
        log.seek(0, os.SEEK_END)
        return
    if not status and not warnings and not _ordinary_pass(log, session, terminal, summary, reasons):
        log.seek(0, os.SEEK_END)
        return
    mode = os.environ.get('COPS_PYTEST', '')
    duration = _duration_from_log(log, summary) if mode == 'detail' else ''
    session.config._cops_agent_compacted = True
    terminal._tw._file = stream
    log.close()
    lines = _failure_lines(reports.failures)
    omitted = reports.omitted()
    if omitted:
        lines.append(f'+{omitted} more failed reports')
    if trace.failure_stop:
        lines.append(trace.failure_stop)
    lines.extend(reasons)
    lines.append(f'{summary} {duration}' if duration else summary)
    if warnings and not status and not session.config.option.disable_warnings:
        if mode == 'warnings':
            example = short(warning_line(warnings[0], 512), 160)
            if example:
                lines.append(f'eg {example}')
        elif mode == 'detail':
            lines.extend(grouped_warnings(warnings))
    if status or warnings:
        lines.append(f'log {log.name}')
    else:
        os.unlink(log.name)
    _write_report(stream, '\n'.join(lines) + '\n')
    stream.flush()
