"""Select top-level statements needed by each --host handler at build time."""
import argparse
import ast
import functools
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cops import parser
from cops_remote import module_path, worker_digest


def handlers(p):
    if '--host' in p._option_string_actions:
        yield p.get_default('handler')
    for action in p._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                yield from handlers(child)


@functools.cache
def definitions(name):
    source = module_path(ROOT, name).read_text(encoding='utf-8')
    nodes = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, (ast.ImportFrom, ast.Import)):
            names = [item.asname or item.name.split('.')[0] for item in node.names]
        elif isinstance(node, ast.Assign):
            names = [target.id for target in node.targets]
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        elif isinstance(node, ast.If) and ast.unparse(node.test) in (
                "__name__ == '__main__'", 'os.path.isabs(__file__)'):
            continue
        else:
            raise ValueError(f'unhandled worker statement in {name} at {node.lineno}')
        for key in names:
            nodes[key] = node
    return source, nodes


@functools.cache
def dependencies(node):
    # A statement shared by several handlers only needs one walk, including
    # defaults, decorators and dependencies of nested functions.
    return frozenset(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))


def selection(module, wanted, core):
    source, nodes = definitions(module)
    used = set()
    while wanted:
        node = nodes.get(wanted.pop())
        if node is None or node in used:
            continue
        used.add(node)
        if isinstance(node, ast.ImportFrom) and node.module == 'cops':
            core.update(item.name for item in node.names)
        wanted.update(dependencies(node))
    spans = sorted((min([n.lineno] + [d.lineno for d in getattr(n, 'decorator_list', ())]) - 1, n.end_lineno)
                   for n in used)
    return worker_digest(source, spans), spans


def entry(handler):
    core = {'execute', 'REMOTE_CHANNEL'}
    parts = {}
    if handler.__module__ == 'cops':
        core.add(handler.__name__)
    else:
        parts[handler.__module__] = selection(handler.__module__, {handler.__name__}, core)
    parts['cops'] = selection('cops', core, core)
    return parts


if __name__ == '__main__':
    print(json.dumps({f'{fn.__module__}.{fn.__name__}': entry(fn) for fn in handlers(parser())},
                     sort_keys=True, separators=(',', ':')))
