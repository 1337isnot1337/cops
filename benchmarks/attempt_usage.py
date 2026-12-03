"""Reconcile one isolated app-server's cumulative receipts with completed stage deltas.

A directory marks enrollment. Unknown components stay absent. On an incomplete
attempt the observed total is a lower bound; an outstanding request can add
unreported usage. A supervisor exit and a terminal model turn are separate.
"""
import json
from pathlib import Path


def event_records(path, issues=None):
    if not path.is_file():
        return
    with path.open('rb') as stream:
        for line in stream:
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError('expected an event object')
                if 'method' in record and not isinstance(record.get('params', {}), dict):
                    raise ValueError('invalid event parameters')
                if record.get('method') == 'item/completed' and not isinstance(record.get('params', {}).get('item'), dict):
                    raise ValueError('invalid completed item')
            except (ValueError, UnicodeError):
                if issues is not None:
                    issues['malformed_records'] += 1
                    if not line.endswith(b'\n'):
                        issues['torn_tail'] = True
                continue
            yield record


def attempt_record(private):
    """A directory is the enrollment marker. A durable progress row can survive its owner."""
    failures = 0
    for name in ('row.json', 'progress.json'):
        path = private / name
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_bytes())
            if (not isinstance(record, dict) or not isinstance(record.get('status'), str)
                    or not isinstance(record.get('turns', []), list)
                    or not all(isinstance(phase, dict) for phase in record.get('turns', []))):
                raise ValueError('invalid attempt record')
        except (ValueError, UnicodeError):
            failures += 1
            continue
        if name == 'row.json':
            return record
        return {**record, 'status': 'invalid_final_row' if failures else 'interrupted_without_final_row'}
    status = 'not_started'
    if private.is_dir():
        status = 'invalid_final_row' if failures else 'interrupted_without_final_row'
    return dict(status=status, turns=[])


def _components(value):
    if not isinstance(value, dict):
        return None
    i, c, o = (value.get(key) for key in ('inputTokens', 'cachedInputTokens', 'outputTokens'))
    if any(type(n) is not int or n < 0 for n in (i, c, o)) or c > i:
        return None
    return c, i - c, o


def recover_usage(private: Path, row: dict | None = None) -> dict:
    """Cumulative receipts and phase deltas may overlap. Pick a verified lower bound once."""
    row = attempt_record(private) if row is None else row
    issues = dict(malformed_records=0, torn_tail=False, invalid_usage_records=0)
    started = set()
    by_thread = {}
    for event in event_records(private / 'events.jsonl', issues):
        method = event.get('method')
        p = event.get('params')
        if not isinstance(p, dict):
            continue
        if method == 'thread/started':
            thread = p.get('thread')
            if isinstance(thread, dict) and isinstance(thread.get('id'), str):
                started.add(thread['id'])
        thread = p.get('threadId')
        if not isinstance(thread, str) or method not in ('thread/tokenUsage/updated', 'turn/started', 'turn/completed'):
            continue
        state = by_thread.setdefault(thread, dict(latest=None, updates=0, terminal=None, open_turn=False, bad=0))
        if method == 'thread/tokenUsage/updated':
            usage = p.get('tokenUsage')
            value = _components(usage.get('total')) if isinstance(usage, dict) else None
            prev = state['latest']
            if value is None or (prev is not None and any(a < b for a, b in zip(value, prev))):
                state['bad'] += 1
                continue
            state.update(latest=value, updates=state['updates'] + 1)
        elif method == 'turn/started':
            state.update(terminal=None, open_turn=True)
        elif isinstance(p.get('turn'), dict):
            state.update(terminal=p['turn'].get('status'), open_turn=False)

    owner = row.get('thread_id')
    if owner is None:
        candidates = started or set(by_thread)
        if len(candidates) == 1:
            owner = next(iter(candidates))
    state = by_thread.get(owner, {}) if isinstance(owner, str) else {}
    issues['invalid_usage_records'] = state.get('bad', 0)
    latest = state.get('latest')
    phases = row.get('turns', [])
    valid = []
    seen_turns = set()
    for phase in phases:
        turn = phase.get('turn_id')
        if turn is not None and turn in seen_turns:
            issues['invalid_usage_records'] += 1
            continue
        seen_turns.add(turn)
        value = _components(phase)
        if value is not None:
            valid.append(value)
    phase_sum = tuple(map(sum, zip(*valid))) if valid else None
    known = latest
    if phase_sum is not None:
        if known is None or all(p >= k for p, k in zip(phase_sum, known)):
            known = phase_sum
        elif any(p > k for p, k in zip(phase_sum, known)):
            # Two incompatible observations cannot be added or combined component by component.
            issues['invalid_usage_records'] += 1
    exact = bool(
        row.get('status') == 'completed' and phases and len(valid) == len(phases)
        and all(p.get('status', 'completed') == 'completed' for p in phases)
        and not any(issues.values()) and (latest is None or latest == phase_sum)
        and not state.get('open_turn') and state.get('terminal') in (None, 'completed')
    )
    amounts = None
    if known is not None:
        cached, uncached, output = known
        amounts = dict(input_tokens=cached + uncached, cached_input_tokens=cached,
                       uncached_input_tokens=uncached, output_tokens=output, total_tokens=sum(known))
    process_exit = {}
    path = private / 'process-exit.json'
    if path.is_file():
        try:
            saved = json.loads(path.read_bytes())
            if isinstance(saved, dict) and type(saved.get('exit_code')) is int and type(saved.get('cleanup_requested')) is bool:
                process_exit = saved
        except (ValueError, UnicodeError):
            pass
    return dict(known=amounts, exact=exact, lower_bound_tokens=amounts['total_tokens'] if amounts else 0,
                upper_bound_tokens=amounts['total_tokens'] if exact else None,
                usage_updates=state.get('updates', 0), terminal_status=state.get('terminal'),
                exit_code=row['exit_code'] if type(row.get('exit_code')) is int else process_exit.get('exit_code'),
                cleanup_requested=process_exit.get('cleanup_requested'), **issues)
