"""Load local syntax trees only for the requested languages."""
from functools import lru_cache
import os


@lru_cache(maxsize=None)
def tree_binding(package):
    """Only load the requested binding. TS and TSX share one library."""
    from importlib.machinery import PathFinder
    from importlib.util import module_from_spec, spec_from_file_location
    local = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'build', 'grammars')

    def load(spec):
        if not spec:
            raise ImportError(package)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    folder = os.path.join(local, package)
    name = package + '._binding'
    packed = os.path.join(folder, '_binding.abi3.so.zst')
    if not os.path.isfile(packed):
        return load(PathFinder.find_spec(name, [folder]))
    try:
        from _zstd import ZstdDecompressor, ZstdError
    except ImportError:
        from compression.zstd import ZstdDecompressor, ZstdError

    def unpack(lib):
        # The installer emits exactly one checksummed frame. Stream directly
        # to the library descriptor, draining buffered output between reads.
        decoder = ZstdDecompressor()
        with open(packed, 'rb') as src:
            while not decoder.eof:
                chunk = b''
                if decoder.needs_input:
                    chunk = src.read(32768)
                    if not chunk:
                        raise EOFError
                lib.write(decoder.decompress(chunk, 32768))
            if decoder.unused_data or src.read(1):
                raise ImportError(package)
        lib.flush()

    try:
        if hasattr(os, 'memfd_create') and os.path.isdir('/proc/self/fd'):
            import atexit
            from importlib.machinery import ExtensionFileLoader
            fd = None
            try:
                fd = os.memfd_create(package)
                path = f'/proc/self/fd/{fd}'
                with os.fdopen(fd, 'wb', closefd=False) as lib:
                    unpack(lib)
                module = load(spec_from_file_location(name, path, loader=ExtensionFileLoader(name, path)))
            except (OSError, ImportError):
                pass  # Some hosts do not allow mapping a shared library this way.
            else:
                # dlopen caches pathnames. Keep one unique fd per loaded grammar.
                atexit.register(os.close, fd)
                fd = None
                return module
            finally:
                if fd is not None:
                    os.close(fd)
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(prefix='cops-parser-', suffix='.so') as lib:
            unpack(lib)
            return load(spec_from_file_location(name, lib.name))
    except (OSError, EOFError, ZstdError) as error:
        raise ImportError(package) from error


@lru_cache(maxsize=None)
def tree_parser(lang):
    try:
        core = tree_binding('tree_sitter')
        module = tree_binding('tree_sitter_' + ('typescript' if lang == 'tsx' else lang))
        getter = 'language_' + lang if lang in ('typescript', 'tsx') else 'language'
        return core.Parser(core.Language(getattr(module, getter)()))
    except (ImportError, AttributeError, ValueError) as error:
        from pathlib import Path
        raise ValueError(f'{lang} parser unavailable; run make parsers in {Path(__file__).resolve().parents[1]}') from error


FUNCTIONS = set('''function_declaration function_definition function_item method_definition
    method_declaration constructor_declaration generator_function_declaration method singleton_method'''.split())
TYPES = set('''class_declaration abstract_class_declaration interface_declaration struct_declaration
    enum_declaration record_declaration class_specifier struct_specifier union_specifier enum_specifier
    struct_item enum_item trait_item type_item type_spec type_alias_declaration class module'''.split())


def node_name(node):
    name = node.child_by_field_name('name')
    if node.type == 'function_definition' and name is None:  # C pointers and function declarators
        name = node.child_by_field_name('declarator')
        while name and name.child_by_field_name('declarator'):
            name = name.child_by_field_name('declarator')
    return name.text.decode().replace('::', '.') if name else ''


def bounded_function(node, body):
    # A macro such as EACH(row, list) { ... } can confuse the body parser.
    # Require a clean declaration and real delimiters before using its range.
    if (node.type != 'function_definition' or body is None or body.type != 'compound_statement'
            or body.child_count < 2 or any(c.has_error for c in node.children if c != body)):
        return False
    first, last = body.child(0), body.child(body.child_count - 1)
    return first.type == '{' and last.type == '}' and not first.is_missing and not last.is_missing


def tree_symbols(lang, data, *, allow_body_errors=False, needle=None):
    root = tree_parser(lang).parse(data).root_node
    todo = [(root, '')]
    while todo:
        node, scope = todo.pop()
        if needle and data.find(needle, node.start_byte, node.end_byte) < 0:
            continue
        node_type = node.type
        kind, body = None, None
        if node_type in FUNCTIONS:
            kind = 'function'
            body = node.child_by_field_name('body')
        elif node_type in TYPES:
            body = node.child_by_field_name('body')
            if not node_type.endswith('_specifier') or body:
                kind = 'type'
        elif node_type in ('variable_declarator', 'public_field_definition', 'field_definition'):
            value = node.child_by_field_name('value')
            if value and value.type in ('arrow_function', 'function_expression', 'generator_function'):
                kind, body = 'function', value.child_by_field_name('body')
        elif node_type == 'impl_item':
            owner = node.child_by_field_name('type')
            if owner:
                scope = owner.text.decode().partition('<')[0]
        elif node_type in ('namespace_definition', 'mod_item', 'namespace_declaration'):
            scope = '.'.join(filter(None, [scope, node_name(node)]))
        if kind and (name := node_name(node)):
            if lang == 'go' and (receiver := node.child_by_field_name('receiver')):
                rec_type = receiver.named_children[0].child_by_field_name('type') if receiver.named_child_count else None
                if rec_type:
                    scope = rec_type.text.decode().lstrip('*').partition('[')[0]
            scope = '.'.join(filter(None, [scope, name]))
            outer = node
            while outer.parent and outer.parent.type in ('export_statement', 'template_declaration',
                                                         'lexical_declaration', 'type_declaration'):
                outer = outer.parent
            start, end = outer.start_point.row + 1, outer.end_point.row + 1
            header = data[outer.start_byte:body.start_byte if body else outer.end_byte]
            signature = ' '.join(header.decode().split()).rstrip(';')
            if not body and len(signature) > 160:
                signature = signature[:159] + '…'
            item = dict(name=scope, kind=kind, start=start, end=end, signature=signature)
            if node.has_error and not (allow_body_errors and bounded_function(node, body)):
                item['incomplete'] = True
            yield item
        for child in reversed(node.named_children):
            if child.named_child_count:
                todo.append((child, scope))
