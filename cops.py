#!/usr/bin/env python3
"""Run COPS in the original script or import namespace with cached bytecode."""
import os
import sys
from importlib.machinery import SourceFileLoader

if sys.version_info < (3, 11):
    sys.exit('cops requires Python 3.11 or newer. Run this script with python3.11 or later.')

# Keep the public module's globals shared with every handler and test double.
_core = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'src', 'cops_core.py')
SourceFileLoader(__name__, _core).exec_module(sys.modules[__name__])
