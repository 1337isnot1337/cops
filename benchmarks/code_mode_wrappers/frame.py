"""Price full shell result objects against the same metadata and unescaped output."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

import tiktoken

from measure import collect, command

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cops_frame import GUIDE, HELPER, SETUP

POINTER = 'For repeated full shell results, load the raw-output recipe once.'
CLIP = re.compile(r'\btruncat(?:ed|ion)\b|<persisted-output\b|\boutput omitted\b', re.I)


def frame(record):
    """Preserve the exact JS spelling of numbers in the historical JSON header."""
    prefix, sep, last = record.rpartition(',"output":')
    if not sep or not last.endswith('}'):
        return None
    try:
        metadata = json.loads(prefix + '}')
        output = json.loads(last[:-1])
        original = json.loads(record)
    except ValueError:
        return None
    if not isinstance(metadata, dict) or not isinstance(output, str):
        return None
    if not isinstance(metadata.get('chunk_id'), str) or not {'exit_code', 'session_id'}.intersection(metadata):
        return None
    packed = prefix + '}\n' + output
    head, body = packed.split('\n', 1)
    if {**json.loads(head), 'output': body} != original:
        return None
    return packed, metadata, output


def study(manifest):
    encodings = [tiktoken.get_encoding(n) for n in ('o200k_base', 'cl100k_base')]
    sessions = defaultdict(list)
    coverage = Counter()

    def observe(sid, stamp, shape, source, args, parts, results):
        if shape not in ('full', 'stringify'):
            return
        coverage['full_inputs'] += 1
        if len(parts) != 2 or not isinstance(parts[1], str):
            return
        record = parts[1]
        decoded = frame(record)
        if decoded is None:
            return
        packed, metadata, output = decoded
        coverage['parseable'] += 1
        if any(CLIP.search(part) for part in parts):
            coverage['clip_or_mention'] += 1
            return
        coverage['matched'] += 1
        state = ('running' if metadata.get('session_id') is not None else
                 'success' if metadata.get('exit_code') == 0 else 'error')
        lines = 'empty' if not output else 'multiline' if '\n' in output.rstrip('\n') else 'single'
        reuse = f'await eval(load("x"))({args})'
        fields = [record, packed, source, command(shape, args), reuse, SETUP + reuse]
        prices = [[len(enc.encode_ordinary(s)) for s in fields] for enc in encodings]
        witnessed = (len(results) == 1 and state != 'running'
                     and results[0] == (metadata.get('exit_code'), output))
        sessions[sid].append((stamp, state, lines, witnessed, prices))

    counts, _, slots, _, _ = collect(manifest, [], on_result=observe)
    result = {}
    for i, enc in enumerate(encodings):
        totals, types = Counter(), defaultdict(Counter)
        winning_threads = 0
        for sid, events in sessions.items():
            conflict = bool({'x', '*'} & slots[sid])
            thread_gain = 0
            for index, (_, state, lines, witnessed, prices) in enumerate(sorted(events)):
                original, packed, source, direct, reuse, first = prices[i]
                base = direct + original
                price = base if conflict else packed + (reuse if index else first)
                gain = base - price
                thread_gain += gain
                totals.update(calls=1, base=base, submitted=source + original, alt=price,
                              output_orig=original, output_packed=original if conflict else packed,
                              key_conflict=int(conflict), saved=gain, wins=int(gain > 0),
                              losses=int(gain < 0), ties=int(gain == 0))
                for key in (state, lines):
                    types[key].update(calls=1, gain=gain)
                if witnessed:
                    types['independent_exit_and_output'].update(calls=1, gain=gain)
            winning_threads += thread_gain > 0
        hint = len(enc.encode_ordinary(POINTER))
        guide = len(enc.encode_ordinary(GUIDE))
        saved = totals['saved']
        result[enc.name] = dict(totals=totals, by_type=types, threads=len(sessions),
                                winning_threads=winning_threads, hint=hint, guide_tokens=guide,
                                net_after_using=saved - hint * len(sessions),
                                net_after_all=saved - hint * counts['distinct_session_ids'],
                                net_after_every_receipt=saved - hint * counts['validated_provider_receipts'],
                                net_after_guide_using=saved - guide * len(sessions),
                                net_after_guide_all=saved - guide * counts['distinct_session_ids'],
                                net_after_guide_every_receipt=saved - guide * counts['validated_provider_receipts'])
    return dict(coverage=coverage, files=counts['files'], sessions=counts['distinct_session_ids'],
                receipts=counts['validated_provider_receipts'], result=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('manifest', nargs='?', type=Path)
    action.add_argument('--tip', action='store_true')
    action.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.tip:
        print(GUIDE)
    elif args.check:
        subprocess.run(['node', Path(__file__).with_name('frame_check.js'), HELPER], check=True)
    else:
        print(json.dumps(study(args.manifest), indent=2))
