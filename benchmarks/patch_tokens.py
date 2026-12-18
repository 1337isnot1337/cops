"""Measure literal new files in saved UTF-8 final answers, without applying patches."""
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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('answers', nargs='+', type=Path)
    args = parser.parse_args()
    encoders = tokenizers()
    if set(encoders) != set(ENCODINGS):
        parser.error('requires both cached tiktoken encodings')
    print(json.dumps(measure((path.read_bytes() for path in args.answers), encoders), indent=2))
