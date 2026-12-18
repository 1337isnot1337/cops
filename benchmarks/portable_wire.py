"""Measure outgoing SSH script bytes in an extracted archive. No network calls."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch


def measure(directory):
    sys.path.insert(0, str(directory.resolve()))
    import cops
    import cops_remote

    if Path(cops.__file__).resolve() != (directory / 'cops.py').resolve():
        raise ValueError('expected an extracted CLI directory')
    rows = []
    for command in ('job status run.json', 'job watch run.json', 'repo inspect', 'repo check',
                    'json get run.json status', 'service log example'):
        words = command.split()
        args = cops.parser(words[0]).parse_args([*words, '--host', 'fixture.invalid'])
        indexed = len(cops_remote.worker_script(args))
        # Only the optional index uses read_bytes. Module sources use read_text.
        with patch.object(Path, 'read_bytes', side_effect=FileNotFoundError):
            full = len(cops_remote.worker_script(args))
        if indexed >= full:
            raise ValueError(f'no reduction for {command}')
        rows.append(dict(command=command, unindexed_bytes=full, indexed_bytes=indexed))
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    print(json.dumps(measure(parser.parse_args().directory), indent=2))
