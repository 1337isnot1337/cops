"""Run local COPS reads in sequence. Separate argument lists with a standalone ::.

    python tools/read_batch.py 28 -l app.py :: 114 -p2 app.py:1-40

Text reads run in order with no extra output. The first error determines
the exit status. Interrupts stop the batch. Omit explicit saves, Git
revisions, remote hosts and stdin. Long previews can create recovery files.

With --prompt, read the UTF-8 task from stdin, then append each labeled answer.
Write a single prompt (up to 64 KiB) only when every read succeeds without
diagnostics. Review it before sharing. This tool never starts an agent.

For scripts, use --frame before the first ID. Each @ID STATUS OUT ERR header ends in LF.
Exactly OUT bytes of UTF-8 stdout and ERR bytes of UTF-8 stderr follow.
Read the lengths even if a line looks like a header. An unsupported or
missing ID is shown as ?.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cops


if __name__ == '__main__':
    sys.argv[0] = cops.__file__
    sys.exit(cops.main(['batch', *sys.argv[1:]]))
