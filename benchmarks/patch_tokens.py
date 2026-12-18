"""Measure literal files or retry savings in UTF-8 final answers without applying patches."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from compact import costs
from workflow_tokens import ENCODINGS, ROOT, tokenizers

sys.path.insert(0, str(ROOT / 'tools'))
from checked_patch import _sections


def rewrite(answer):
    count = 0

    def literal(match):
        nonlocal count
        name, block = match.groups()
        content = re.sub(r'(?m)^\+', '', block)
        if re.search(r'(?m)^\*\*\* ', content):
            return match[0]
        count += 1
        return f'*** New File: {name}\n{content}*** End File\n'

    text = answer.decode()
    raw = re.sub(r'(?m)^\*\*\* Add File: (.+)\n((?:\+[^\n]*\n)+)', literal, text).encode()
    if _sections(answer) != _sections(raw):
        raise ValueError('decoded patch changed')
    return raw, count


def measure(answers, encoders):
    before, after = Counter(), Counter()
    files = replies = 0
    for answer in answers:
        answer = answer.replace(b'\r\n', b'\n')
        raw, count = rewrite(answer)
        before.update(costs(answer, encoders))
        after.update(costs(raw, encoders))
        files += count
        replies += 1
    return dict(replies=replies, literal_files=files, before=before, after=after)


def retry(previous, answer, encoders):
    """Replace equal sections with explicit references. Verify the decoded proposal."""
    answer = answer.replace(b'\r\n', b'\n')
    _, old = _sections(previous)
    summary, edits = _sections(answer)
    if len(previous) > 65536 or len(old) < 2:
        raise ValueError('previous reply is not eligible for reuse')
    same = {path for path, edit in edits.items() if old.get(path) == edit}

    def replace(match):
        path = match[1].decode()
        return b'*** Reuse Edit: ' + match[1] + b'\n' if path in same else match[0]

    raw = re.sub(rb'(?ms)^\*\*\* (?:Update|Add|New) File: ([^\n]+)\n.*?'
                 rb'(?=^\*\*\* (?:Update File:|Add File:|New File:|End Patch))',
                 replace, answer)
    if _sections(raw, previous) != (summary, edits):
        raise ValueError('decoded patch changed')
    return dict(files=len(edits), reused=len(same), before=costs(answer, encoders), after=costs(raw, encoders))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retry-of', type=Path, help='original rejected proposal for one corrected answer')
    parser.add_argument('answers', nargs='+', type=Path)
    args = parser.parse_args()
    if args.retry_of and len(args.answers) != 1:
        parser.error('--retry-of takes a single corrected answer')
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        parser.error('requires both cached tiktoken encodings')
    if args.retry_of:
        result = retry(args.retry_of.read_bytes(), args.answers[0].read_bytes(), encoders)
    else:
        result = measure((path.read_bytes() for path in args.answers), encoders)
    print(json.dumps(result, indent=2))
