#!/usr/bin/env -S python3 -S
"""Keep the source reader importable so Python can reuse its bytecode."""
if __name__ == '__main__':
    from cops_symbol import source_cli
    source_cli()
