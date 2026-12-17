#!/usr/bin/env python3
"""Load Python fallback handlers through the normal module cache."""
if __name__ == '__main__':
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    from cops import cli
    cli()
