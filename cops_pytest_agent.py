"""Opt-in compact terminal output for ordinary, piped pytest runs."""
import os
import re
import shlex
import shutil
import stat
import tempfile

import pytest
from _pytest.terminal import TerminalReporter

from cops_pytest import Reports, child_trace_plugin, failure_lines, full_report_requested, short


def _custom_reporter(config):
    relay = config.pluginmanager.hook
    hooks = [relay.pytest_terminal_summary, relay.pytest_report_teststatus]
    if config.option.verbose == 0:
        hooks.extend((relay.pytest_report_header, relay.pytest_report_collectionfinish))
    for hook in hooks:
        if any(not impl.function.__module__.startswith('_pytest.') for impl in hook.get_hookimpls()):
            return True
    return False


def _ordinary_pipe(config, terminal):
    if (type(terminal) is not TerminalReporter or config.option.verbose not in (-1, 0)
            or not callable(getattr(terminal, 'build_summary_stats_line', None))):
        return False
    writer = getattr(terminal, '_tw', None)
    stream = getattr(writer, '_file', None)
    try:
        mode = os.fstat(stream.fileno()).st_mode
    except (AttributeError, OSError, ValueError):
        return False
    if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)):
        # This includes a terminal, deliberate file redirection and ID 26's full log.
        return False
    opt = config.option
    allowed = ('', 'fE')
    # A project may request ordinary failure/error summaries plus skip reasons.
    # Keep its original output whenever a skip actually occurs. An explicit
    # command-line or environment reporting request always takes precedence.
    if set(opt.reportchars or '') == set('sfE'):
        words = (*config.invocation_params.args, *shlex.split(os.environ.get('PYTEST_ADDOPTS', '')))
        if not any(str(word).startswith('-r') for word in words):
            allowed += (opt.reportchars,)
    if full_report_requested(opt, allowed) or opt.tbstyle not in ('auto', 'short') or opt.color == 'yes':
        return False
    explicit = ('help', 'version', 'usepdb', 'trace', 'debug', 'fulltrace', 'showlocals',
                'no_summary', 'xfail_tb', 'pastebin', 'log_cli_level', 'xmlpath')
    if any(getattr(opt, name, None) for name in explicit):
        return False
    if config.pluginmanager.hasplugin('logging') and config.getini('log_cli'):
        return False
    return not _custom_reporter(config)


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
    config.pluginmanager.register(child_trace_plugin(pytest))

    def restore():
        if not log.closed:
            terminal._tw._file = stream
            log.flush()
            log.seek(0)
            shutil.copyfileobj(log, stream)
            log.close()
            os.unlink(log.name)

    # Even a plugin exception during startup/teardown must restore the writer.
    config.add_cleanup(restore)
    config._cops_agent_output = (terminal, stream, log)


def _ordinary_pass(log, session, terminal, summary):
    normal = session.config.option.verbose == 0
    # The built-in reporter supplies the actual root, config, testpaths and
    # installed-plugin lines. Unrecognized project messages restore full stdout.
    headers = set(terminal.pytest_report_header(session.config)) if normal else set()
    if any('WARNING:' in line for line in headers):
        return False
    paths = ({os.path.relpath(path, terminal.startpath) for path in {item.path for item in session.items}}
             if normal else set())
    progress = re.compile(r'[.sxXPu]*(?:\s*\[\s*\d+%\])?')
    subtests = len(terminal.stats.get('subtests passed', ()))
    log.seek(0)
    for line in log:
        text = line.strip()
        if normal:
            if text in headers:
                headers.remove(text)
                continue
            if re.fullmatch(r'=+ test session starts =+', text):
                continue
            if text.startswith('=') and text.endswith('=') and text.strip('= ').startswith(summary + ' in '):
                continue
            if (re.fullmatch(r'platform \S+ -- Python [^, ]+, pytest-[^, ]+, pluggy-\S+', text)
                    or re.fullmatch(r'collected \d+ items?(?: / \d+ (?:deselected|selected))*', text)):
                continue
            named = re.fullmatch(r'(.+) ([.sxXPu]+(?: +\[ *\d+%\])?)', text)
            if named and named[1] in paths:
                text = named[2]
        if text.startswith(summary + ' in '):
            continue
        subtests -= text.count('u')
        if subtests < 0 or not progress.fullmatch(text):
            return False
    return True


def warning_example(report):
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
    first_line = message[start:start + 512].partition('\n')[0]
    return short(first_line, 160)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session):
    outcome = yield
    state = getattr(session.config, '_cops_agent_output', None)
    if state is None or outcome.excinfo:
        return
    terminal, stream, log = state
    # Conftest plugins may also be discovered during collection.
    if _custom_reporter(session.config):
        return
    status = int(session.exitstatus)
    reports = Reports(group_diagnostics=True)
    for kind in ('failed', 'error'):
        for entry in terminal.stats.get(kind, []):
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
    if 's' in (session.config.option.reportchars or '') and terminal.stats.get('skipped'):
        return
    if not status and not warnings and not _ordinary_pass(log, session, terminal, summary):
        log.seek(0, os.SEEK_END)
        return
    terminal._tw._file = stream
    log.close()
    for line in failure_lines(reports.failures):
        print(line, file=stream)
    omitted = reports.omitted()
    if omitted:
        print(f'+{omitted} more failed reports', file=stream)
    print(summary, file=stream)
    if (warnings and not status and os.environ.get('COPS_PYTEST') == 'warnings'
            and not session.config.option.disable_warnings):
        example = warning_example(warnings[0])
        if example:
            print(f'eg {example}', file=stream)
    if status or warnings:
        print(f'log {log.name}', file=stream)
    else:
        os.unlink(log.name)
    stream.flush()
