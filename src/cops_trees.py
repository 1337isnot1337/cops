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
        root = Path(__file__).resolve().parents[1]
        raise ValueError(f'{lang} parser unavailable. Run python3 native/install_parsers.py in {root}') from error


FUNCTIONS = set('''function_declaration function_definition function_item method_definition
    method_declaration constructor_declaration generator_function_declaration method singleton_method'''.split())
TYPES = set('''class_declaration abstract_class_declaration interface_declaration struct_declaration
    enum_declaration record_declaration class_specifier struct_specifier union_specifier enum_specifier
    struct_item enum_item trait_item type_item type_spec type_alias_declaration class module'''.split())
DECLARATIONS = frozenset(FUNCTIONS | TYPES | set('''variable_declarator public_field_definition field_definition
    impl_item namespace_definition mod_item namespace_declaration'''.split()))
PROTOTYPES = DECLARATIONS | {'declaration', 'field_declaration'}
# Compiling a query scans the grammar's whole parse table. Below this many
# syntax nodes per parse state, visiting each node from Python costs less.
QUERY_NODES = 8


def node_name(node):
    name = node.child_by_field_name('name')
    if name and name.type == 'template_type':
        name = name.child_by_field_name('name')
    if node.type == 'function_definition' and name is None:  # C pointers and function declarators
        name = node.child_by_field_name('declarator')
        while name:
            if name.type == 'operator_cast':
                suffix = name.child_by_field_name('declarator')
                while suffix and suffix.type != 'abstract_function_declarator':
                    suffix = suffix.child_by_field_name('declarator')
                if suffix:
                    return ' '.join(name.text[:suffix.start_byte - name.start_byte].decode().split())
                break
            if name.type == 'reference_declarator' and name.named_child_count:
                name = name.named_child(name.named_child_count - 1)
            elif inner := name.child_by_field_name('declarator'):
                name = inner
            else:
                break
    return qualified_name(name)


def qualified_name(name):
    if not name:
        return ''
    if name.type != 'qualified_identifier':
        return name.text.decode().replace('::', '.')
    # Use Box.method both inside Box<T> and in a separate Box<T>::method
    # definition. The original template arguments remain in the signature.
    parts = []
    while name.type == 'qualified_identifier':
        scope = name.child_by_field_name('scope')
        leaf = name.child_by_field_name('name')
        if not scope or not leaf:
            break
        if scope.type == 'template_type':
            scope = scope.child_by_field_name('name') or scope
        parts.append(scope.text.decode())
        name = leaf
    parts.append(name.text.decode())
    return '.'.join(parts).replace('::', '.')


def prototype_name(declarator):
    # The operator nearest the name decides. A function returning a pointer
    # and a variable holding a function pointer both contain a parameter list.
    function = False
    while declarator:
        kind = declarator.type
        if kind in ('identifier', 'field_identifier', 'qualified_identifier', 'destructor_name', 'operator_name'):
            return qualified_name(declarator) if function else ''
        if kind == 'function_declarator':
            function = True
        elif kind in ('pointer_declarator', 'array_declarator', 'reference_declarator'):
            function = False
        elif kind != 'parenthesized_declarator':
            return ''
        child = declarator.child_by_field_name('declarator')
        if not child and kind in ('reference_declarator', 'parenthesized_declarator'):
            child = next((c for c in declarator.named_children if c.type != 'comment'), None)
        declarator = child
    return ''


def mask_extern_annotations(root, data):
    """Keep offsets while hiding trailing reserved macros such as __THROW."""
    import re
    masked = bytearray(data)
    for decl in re.finditer(rb'(?m)^[ \t]*(extern)\b[^#;{}]{1,4096};', data):
        # Never turn an example inside a comment or a string into a declaration.
        token = root.descendant_for_byte_range(*decl.span(1))
        if not token or token.type != 'extern':
            continue
        depth, start = 0, None
        for token in re.finditer(rb'\w+|\S', decl[0][:-1]):
            word = token[0]
            if word == b'(':
                depth += 1
            elif word == b')':
                depth -= 1
                if depth < 0:
                    break
                if not depth and start is None:
                    # Neither __attribute__((...)) nor (*f(...)) ends the
                    # parameter list. A reserved name can still follow.
                    pos = decl.start() + token.end()
                    close = root.descendant_for_byte_range(pos - 1, pos)
                    if close and close.parent and close.parent.type not in (
                            'attribute_specifier', 'parenthesized_declarator'):
                        start = pos
            elif not depth and not word.startswith(b'__'):
                start = None
        end = decl.end() - 1
        if start and not depth and data[start:end].lstrip().startswith(b'__'):
            masked[start:end] = re.sub(rb'[^\r\n]', b' ', data[start:end])
    return bytes(masked)


def prototype_rows(node, scope, data):
    outer = node
    while outer.parent and outer.parent.type == 'template_declaration':
        outer = outer.parent
    parts = node.children_by_field_name('declarator')
    declaration = data[outer.start_byte:outer.end_byte]
    incomplete = node.has_error or outer.text != declaration
    for part in parts:
        name = prototype_name(part)
        if not name:
            continue
        if len(parts) > 1:
            # In 'int f(void), *g(int)' only the type is shared.
            header = data[outer.start_byte:parts[0].start_byte] + data[part.start_byte:part.end_byte]
        else:
            header = declaration
        signature = ' '.join(header.decode().split()).rstrip(';')
        item = dict(name='.'.join(filter(None, [scope, name])), kind='prototype',
                    start=outer.start_point.row + 1, end=outer.end_point.row + 1,
                    signature=signature if len(signature) <= 160 else signature[:159] + '…')
        if incomplete:
            item['incomplete'] = True
        yield item


def bounded_function(node, body):
    # A macro such as EACH(row, list) { ... } can confuse the body parser.
    # Require a clean declaration and real delimiters before using its range.
    if (node.type != 'function_definition' or body is None or body.type != 'compound_statement'
            or body.child_count < 2 or any(c.has_error for c in node.children if c != body)):
        return False
    first, last = body.child(0), body.child(body.child_count - 1)
    return first.type == '{' and last.type == '}' and not first.is_missing and not last.is_missing


def recover_cpp_macros(data):
    """Recover declaration syntax without expanding macros or changing byte offsets."""
    import re

    def blank(match):
        return match[1] + b' ' * len(match[2])

    def attribute(match):
        word = match[3].lower()
        if word in (b'noreturn', b'nodiscard'):
            word = b'[[' + word + b']]'
        return match[1] + word.ljust(len(match[2])) if len(word) <= len(match[2]) else match[0]

    # Limit the guesses to declaration positions. Keep the type name even
    # when it is uppercase, and never consume the final specifier.
    data = re.sub(rb'(\b(?:class|struct)[ \t]+)((?:[A-Z_][A-Z0-9]*_[A-Z0-9_]+[ \t]+)+)'
                  rb'(?=(?!final\b)[a-zA-Z_]\w*(?:\s+final\b|\s*[<:{]))', blank, data)
    data = re.sub(rb'((?:\)|\bconst|\bnoexcept|\boverride|\bfinal)\s+)'
                  rb'([A-Z_][A-Z0-9_]*_(?:NOEXCEPT|FINAL|OVERRIDE|ATTRIBUTE_[A-Z0-9_]+))(?=\s*[;{])', blank, data)
    data = re.sub(rb'(?m)^([ \t]+)([A-Z_][A-Z0-9_]*_(?:DECLARE|DEFINE)_[A-Z0-9_]+)(?=[ \t]*\r?\n[ \t]*};)',
                  blank, data)
    data = re.sub(rb'(?m)^([ \t]*(?:(?:static|explicit|friend|virtual)[ \t]+)*)'
                  rb'([A-Z_][A-Z0-9_]*_(CONSTEXPR|INLINE|NORETURN|NODISCARD)[0-9]*)(?=[ \t]+[A-Za-z_~])',
                  attribute, data)
    # A nullability annotation between a pointer and its declarator can
    # otherwise become part of a qualified name, even across a newline.
    data = re.sub(rb'(\*[ \t]+)([a-zA-Z_]\w*_(?i:nonnull|nullable))(?=\s+[a-zA-Z_])', blank, data)
    if b'_BEGIN' not in data or b'_END' not in data:
        return data
    # Without preprocessing, a wrapper above "namespace detail {" can turn
    # the entire namespace into a function named "namespace".
    marker = re.compile(rb'(?m)^([A-Z_][A-Z0-9_]+)[ \t]*\r?$')
    begin = re.compile(rb'_BEGIN(?=_|$)')
    pending, paired = {}, set()
    for match in marker.finditer(data):
        word = match[1]
        if pending.get(word):
            paired.update((match.start(), pending[word].pop()))
        elif begin.search(word):
            pending.setdefault(begin.sub(b'_END', word, count=1), []).append(match.start())
    if not paired:
        return data
    return marker.sub(lambda m: b' ' * len(m[0]) if m.start() in paired else m[0], data)


def has_cpp_declaration(cpp, data):
    # Macros can confuse both grammars. Require a real declaration here,
    # not a keyword in a comment, string or ordinary C identifier.
    import re
    for match in re.finditer(rb'\b(?:class|namespace|template)\b|::', data):
        token = cpp.descendant_for_byte_range(*match.span())
        if not token or not token.parent:
            continue
        if token.type in ('class', 'namespace', 'template') and token.parent.type in (
                'class_specifier', 'enum_specifier', 'namespace_definition', 'template_declaration'):
            return True
        if token.type == '::' and token.parent.type == 'qualified_identifier':
            owner = token.parent
            while owner.parent and owner.parent.type == 'qualified_identifier':
                owner = owner.parent
            if owner.parent and owner.parent.type == 'function_declarator':
                return True
    return False


def source_root(lang, data):
    """Return the grammar that was chosen along with its tree."""
    if lang not in ('header', 'cpp'):
        return lang, tree_parser(lang).parse(data).root_node
    c = None
    if lang == 'header' and not any(word in data for word in (b'namespace', b'class', b'template', b'::')):
        c = tree_parser('c').parse(data).root_node
        if not c.has_error:
            return 'c', c
    try:
        parser = tree_parser('cpp')
    except ValueError:
        if lang == 'header':
            return 'c', c or tree_parser('c').parse(data).root_node
        raise
    cpp = parser.parse(data).root_node
    # A .h file without C++ markers can only qualify via a clean parse.
    # Don't run macro recovery or scan for declarations a second time.
    if c is not None:
        return ('c', c) if cpp.has_error else ('cpp', cpp)
    clean = not cpp.has_error
    if not clean:
        repaired = recover_cpp_macros(data)
        if repaired != data:
            cpp = parser.parse(repaired).root_node
    if lang == 'cpp' or has_cpp_declaration(cpp, data):
        return 'cpp', cpp
    # Only a clean parse of the unmodified bytes can break a tie by itself.
    c = tree_parser('c').parse(data).root_node
    return ('cpp', cpp) if clean and c.has_error else ('c', c)


@lru_cache(maxsize=None)
def declaration_query(grammar, kinds):
    language = tree_parser(grammar).language
    # Asking for a kind the grammar lacks is an error. A supertype such as
    # C#'s "declaration" would match nodes of other kinds.
    known = [kind for kind in sorted(kinds) if (i := language.id_for_node_kind(kind, True))
             and language.node_kind_is_visible(i)]
    return tree_binding('tree_sitter').Query(language, '[' + ' '.join(f'({kind})' for kind in known) + '] @d')


def declaration_nodes(grammar, root, data, needle, kinds):
    """Yield nodes of the given kinds in source order, each before those inside it."""
    if not needle and root.descendant_count >= QUERY_NODES * tree_parser(grammar).language.parse_state_count:
        cursor = tree_binding('tree_sitter').QueryCursor(declaration_query(grammar, kinds))
        # Unlike captures(), matches() is a list in the order of the tree.
        for _, found in cursor.matches(root):
            if found['d'][0].named_child_count:
                yield found['d'][0]
        return
    todo = [root]
    while todo:
        node = todo.pop()
        if needle and data.find(needle, node.start_byte, node.end_byte) < 0:
            continue
        if node.type in kinds:
            yield node
        todo.extend(child for child in reversed(node.named_children) if child.named_child_count)


def tree_symbols(lang, data, *, allow_body_errors=False, needle=None, prototypes=False):
    grammar, root = source_root(lang, data)
    if prototypes and root.has_error:
        masked = mask_extern_annotations(root, data)
        if masked != data:
            grammar, root = source_root(lang, masked)
    scopes = []  # End and scope of each declaration around the current one
    for node in declaration_nodes(grammar, root, data, needle, PROTOTYPES if prototypes else DECLARATIONS):
        while scopes and scopes[-1][0] <= node.start_byte:
            scopes.pop()
        scope = scopes[-1][1] if scopes else ''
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
        if prototypes and node_type in ('declaration', 'field_declaration'):
            yield from prototype_rows(node, scope, data)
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
        scopes.append((node.end_byte, scope))
