"""Opt-in compact terminal output for ordinary, piped pytest -q runs."""
import os
import re
import shutil
import stat
import tempfile

import pytest
from _pytest.terminal import TerminalReporter

from cops_pytest import Reports, child_trace_plugin, failure_text


def _custom_reporter(config):
    for hook in (config.hook.pytest_terminal_summary, config.hook.pytest_report_teststatus):
        if any(not impl.function.__module__.startswith('_pytest.') for impl in hook.get_hookimpls()):
            return True
    return False


def _quiet_pipe(config, terminal):
    if (type(terminal) is not TerminalReporter or config.option.verbose != -1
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
    report = Reports()
    report.pytest_configure(config)
    if report.keep_output or opt.tbstyle not in ('auto', 'short') or opt.color == 'yes':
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
    if not _quiet_pipe(config, terminal):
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
    reports = Reports()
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
    warnings = bool(terminal.stats.get('warnings'))
    if not status and not warnings:
        # Preserve unrecognized output from custom session hooks even on success.
        progress = re.compile(r'[.sxXPu]*(?:\s*\[\s*\d+%\])?')
        # Pytest 9 writes one 'u' per passing unittest subtest. A project
        # writing extra 'u' lines still receives the complete original report.
        subtests_left = len(terminal.stats.get('subtests passed', ()))
        log.seek(0)
        for line in log:
            text = line.strip()
            if text.startswith(summary + ' in '):
                continue
            subtests_left -= text.count('u')
            if subtests_left < 0 or not progress.fullmatch(text):
                log.seek(0, os.SEEK_END)
                return
    terminal._tw._file = stream
    log.close()
    for failure in reports.failures:
        print(failure_text(failure), file=stream)
    if reports.failed_reports > len(reports.failures):
        print(f'+{reports.failed_reports - len(reports.failures)} more failed reports', file=stream)
    print(summary, file=stream)
    if status or warnings:
        print(f'log {log.name}', file=stream)
    else:
        os.unlink(log.name)
    stream.flush()
