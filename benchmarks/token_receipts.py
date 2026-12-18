"""Replay the published ten pairs using only their recorded token counters."""
import argparse
import json
from pathlib import Path
import tempfile

from command_previews import HERE, run
from workflow_tokens import ENCODINGS, tokenizers


def receipts(folder):
    rows = []
    for name in ('auto', 'count'):
        rows.extend(json.loads((HERE / f'attempts-{name}.json').read_bytes())['attempts'])
    for group, arm in [('before', 'shell'), ('after', 'cops')]:
        with (folder / group).open('w', encoding='utf-8') as stream:
            for row in rows:
                if row['arm'] == arm:
                    usage = {key: row[key] for key in ('input_tokens', 'cached_input_tokens', 'output_tokens')}
                    print('{"type":"turn.started"}', file=stream)
                    print(json.dumps(dict(type='turn.completed', usage=usage)), file=stream)
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='verify the totals without tokenizers')
    check = parser.parse_args().check
    encoders = {} if check else tokenizers()
    if not check and set(encoders) != set(ENCODINGS):
        parser.error('cache both tiktoken encodings or pass --check')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        attempts = receipts(folder)
        # Give jq the simpler task of returning the totals without calculating percentages.
        shell = ("for f in before after;do jq -sc 'map(.usage//empty)|"
                 "(map(.input_tokens+.output_tokens)|add)as $t|[$t,$t-(map(.cached_input_tokens)|add)]' $f;done")
        control, _ = run(shell, encoders, '[2611353,394937]\n[850412,353932]\n', cwd=folder)
        compact, _ = run('56 before :: after', encoders,
                         '2611353→850412 total -67.43%\n394937→353932 without cache -10.38%\n',
                         cwd=folder)
        _, output = run('556 -m40 before :: after', {}, cwd=folder)
        if not json.loads(output)['meets_minimum']:
            raise ValueError('expected the recorded total saving to clear 40%')
    for key in encoders:
        if compact[key]['total'] >= control[key]['total']:
            raise ValueError(f'{key}: comparison cost exceeds the shell loop')
    print(json.dumps(dict(attempts=attempts, jq=control, tokens=compact), indent=2))


if __name__ == '__main__':
    main()
