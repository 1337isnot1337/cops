"""Repeat the checked edit with the missing dependencies and an explicit JSON contract.

Use this module as both task and adapter. These excerpts come from the files
the first workers reopened. This is a follow-up on the same issue.
"""
import maintenance_proposals as checked
from maintenance_proposals import TASKS, grade, parse


READS = (
    '11 src/cops_source.py 1 8',
    '29 -r0 add_source,plain_source,plain_output,render,source_read,read_sources src/cops_source.py',
    '11 src/cops_verify.py',
    '27 positive_int,page_number,main,execute src/cops_core.py',
    '27 clip_line,stream_edges src/cops_reads.py',
    '11 tests/test_portable_focus_diff.py 1 61',
    '11 tests/test_portable_verify.py 1 68',
    '11 cops.py',
)


def build(task, directory, seed):
    issue = checked.build(task, directory, seed)
    return issue + """
For 529, preserve the top-level references field as an empty list, including saves.
Also consider plain_source and plain_output in the source module, and main and execute in core.
If the supplied code answers your questions, return the patch directly. Otherwise gather
missing context in one read if possible."""


def launch(arm, directory, private_directory, prompt, model, effort):
    return checked.launch(arm, directory, private_directory, prompt, model, effort, reads=READS)
