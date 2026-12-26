"""Check the 24 published receipts. Optionally regenerate the 12 unique prompts from public source."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OPTIONS = ('-s', '-sC2')
PREFIX = 'Quick source lookup. Read local files if needed. No edits, tests, builds, network or delegation.'
CASES = [
    ('resolve_variables', 'dotenv/src/dotenv/main.py',
     'In DotEnv.dict, which attribute gates the resolve_variables call, and what expression constructs the value in the other branch? Return only attribute | expression.',
     'self.interpolate | OrderedDict(raw_values)'),
    ('safe_extra', 'wheel/src/wheel/metadata.py',
     'In generate_requirements, what delimiter and maxsplit separate extra from condition before safe_extra? Which field does the next yield emit for a nonempty extra? Return only delimiter | maxsplit | field.',
     ': | 1 | Provides-Extra'),
    ('_normalize', 'packaging/src/packaging/markers.py',
     'In _evaluate_markers, what statement uses both operands immediately after _normalize? Return only that exact statement.',
     'groups[-1].append(_eval_op(lhs_value, op, rhs_value))'),
    ('iter_params_for_processing', 'click/src/click/core.py',
     'Which private attribute caches the help option for callback ordering, and which method does Command.parse_args invoke on each parameter from iter_params_for_processing? Return only attribute name | method name.',
     '_help_option | handle_parse_result'),
    ('get_zipinfo_datetime', 'wheel/src/wheel/wheelfile.py',
     'What are the two get_zipinfo_datetime calls in WheelFile.write and WheelFile.writestr? Return only the exact call expressions in that order, separated by |.',
     'get_zipinfo_datetime(st.st_mtime) | get_zipinfo_datetime()'),
    ('_unpack_args', 'click/src/click/parser.py',
     'In _process_args_for_args, what assignments update state.largs and state.rargs after processing the unpacked arguments? Return only the two exact assignment statements in that order, separated by |.',
     'state.largs = args | state.rargs = []'),
]


def prompt(number, option):
    symbol, path, question, _ = CASES[number - 1]
    result = subprocess.check_output(
        [sys.executable, '-IBS', HERE.parents[1] / 'cops.py', '55', '-p',
         '29', option, symbol, 'study/' + path], input=f'Q{number}. {PREFIX} {question}'.encode())
    return result.rstrip()


def check(rows, regenerate):
    order = [OPTIONS] * 3 + [OPTIONS[::-1]] * 3
    random.Random(59).shuffle(order)
    seen, hashes = set(), {}
    for r in rows:
        q, p, n, opt = (r[key] for key in ('question', 'profile', 'order', 'option'))
        key = q, p, n
        if key in seen or not (1 <= q <= len(CASES) and p in (1, 2) and n in (1, 2)):
            raise ValueError(f'invalid or duplicate assignment {key}')
        seen.add(key)
        if opt != order[q - 1][n - 1 if p == 1 else 2 - n]:
            raise ValueError(f'unexpected option at {key}')
        if hashes.setdefault((q, opt), r['sha256']) != r['sha256']:
            raise ValueError(f'profiles received different prompts for {q} {opt}')
        if not r['usage'] or r['reads'] != len(r['usage']) - 1 or r['ms'] <= 0:
            raise ValueError(f'incomplete run at {key}')
        for step in r['usage']:
            inp, cached, out, reasoning = step
            if not (all(type(x) is int for x in step) and 0 <= cached <= inp and 0 <= reasoning <= out):
                raise ValueError(f'invalid usage at {key}')
    if len(seen) != 4 * len(CASES):
        raise ValueError('incomplete assignment set')
    if len(set(hashes.values())) != 2 * len(CASES):
        raise ValueError('each question and option must have distinct prompt text')
    if regenerate:
        for (q, opt), digest in sorted(hashes.items()):
            if sha256(prompt(q, opt)).hexdigest() != digest:
                raise ValueError(f'prompt changed for Q{q} {opt}')


def totals(rows):
    def fields(text):
        return [s.strip() for s in text.split('|')]

    steps = [step for row in rows for step in row['usage']]
    inp, cached, out, reasoning = map(sum, zip(*steps))
    return dict(total=inp + out, excluding_hits=inp - cached + out, input=inp, cached=cached,
                output=out, reasoning=reasoning, updates=len(steps), reads=sum(r['reads'] for r in rows),
                first_input=sum(r['usage'][0][0] for r in rows), first_cached=sum(r['usage'][0][1] for r in rows),
                ms=sum(r['ms'] for r in rows), correct=sum(fields(r['answer']) == fields(CASES[r['question'] - 1][3])
                                                          for r in rows))


def report(rows):
    def compare(selected):
        return {opt: totals([r for r in selected if r['option'] == opt]) for opt in OPTIONS}

    questions = {q: compare([r for r in rows if r['question'] == q]) for q in range(1, len(CASES) + 1)}
    pairs = [compare([r for r in rows if (r['question'], r['profile']) == (q, p)])
             for q in questions for p in (1, 2)]
    lower = {k: sum(pair['-sC2'][k] < pair['-s'][k] for pair in pairs) for k in ('total', 'excluding_hits')}
    return dict(overall=compare(rows), pairs_lower=lower, questions=questions)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prompts', action='store_true', help='regenerate from the pinned trees under study/')
    args = parser.parse_args()
    records = [json.loads(line) for line in (HERE / 'receipts.jsonl').read_text().splitlines()]
    check(records, args.prompts)
    print(json.dumps(report(records), indent=2))
