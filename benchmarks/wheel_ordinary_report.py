"""Grade four original-pytest vs installed-COPS releases and total per-arm provider receipts."""

import argparse
from collections import Counter
import json
from pathlib import Path

from agents import save_json
from warm_workflows import file_sha
from wheel_ordinary import ORDER
from wheel_tuple_summary import counts, extra_output, summarize_group
from report_wheel_tuple import arm_report


def main():
    from tree_sitter import Language, Parser
    import tree_sitter_bash
    import tiktoken

    p = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'original', 'grades', 'out'):
        p.add_argument('--' + name, required=True, type=Path)
    a = p.parse_args()
    reg = json.loads((a.root / 'plan.json').read_text())
    parser = Parser(Language(tree_sitter_bash.language()))
    enc = tiktoken.get_encoding('o200k_base')
    rows = []
    groups = {'shell': Counter(), 'cops': Counter()}
    for member in ORDER:
        private = a.root / 'submissions' / member
        row = arm_report(private, a.original, a.grades, parser)
        row['totals'] = counts(row)
        group = groups[member.split('-')[1]]
        group.update(row['totals'])
        row['shell_output'] = extra_output(private, enc)
        rows.append(row)
    summary = {name: summarize_group(group) for name, group in groups.items()}
    save_json(
        a.out,
        dict(
            plan_sha256=file_sha(a.root / 'plan.json'),
            wheel_sha256=reg['wheel_sha256'],
            order=ORDER,
            attempts=rows,
            groups=summary,
        ),
    )


if __name__ == '__main__':
    main()
