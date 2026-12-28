"""Global match limits, merged source windows, and exact line locations."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import cops

BINARY = Path(__file__).resolve().parents[1] / 'build/cops'


@unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
class ContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(contextlib.chdir(self.root))
        self.deps = self.root / 'bin'
        self.deps.mkdir()
        (self.deps / 'rg').symlink_to(shutil.which('rg'))
        self.native = BINARY.exists() and '10' in subprocess.check_output([BINARY, '--native-ids'], text=True).split()
        Path('input').write_bytes(b'first\nneedle\n  between\nneedle\n\n6\n7\n8\nneedleX\nNeedle\r\nlast')

    def invoke(self, *args, status=0, standalone=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cops.main(list(args))
        self.assertEqual(code, status, err.getvalue())
        if self.native:
            env = dict(os.environ, PATH=str(self.deps)) if standalone else None
            proc = subprocess.run([BINARY, *args], env=env, capture_output=True, timeout=20)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                             (code, out.getvalue().encode(), err.getvalue().encode()))
        return out.getvalue()

    def test_plain_pages_match_counted_pages(self):
        for name in 'zeta', 'alpha', 'mid/one', 'mid/two':
            path = Path('tree', name + '.py')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(''.join(f'def hit{i}():\n    return {i}\n\n' for i in range(8)))
        for option in ('-F', '-C1', '-C4', '-l', '-L', '-f', '-W3', '-S', '-Sl', '-t', '-tC1', '-tf', '-p3', '-w'):
            for total, paths in (32, ['tree']), (16, ['tree/zeta.py', 'tree/alpha.py']), (8, ['tree/alpha.py']):
                for limit in total - 1, total:
                    args = [option, f'-n{limit}', 'def' if option != '-w' else 'return', *paths]
                    with self.subTest(args=args):
                        # Scope reads can need the Python source parser.
                        alone = 'S' not in option
                        counted = self.invoke('10', '-c', *args, standalone=alone)
                        if option in ('-f', '-tf'):
                            page = json.loads(self.invoke('510', '-c', *args))
                            del page['total']
                            self.assertEqual(json.loads(self.invoke('510', *args)), page)
                            self.assertEqual(self.invoke('10', *args).endswith(f'\n+ -s {limit}\n'), 'next' in page)
                            continue
                        self.assertEqual(self.invoke('10', *args, standalone=alone), counted.partition('\n')[2])
                        page = json.loads(self.invoke('510', '-c', *args, standalone=alone))
                        del page['total']
                        self.assertEqual(json.loads(self.invoke('510', *args, standalone=alone)), page)

    def test_next_page_continues_the_plain_search(self):
        for i in range(40):
            Path(f'f{i:02}.txt').write_text('hit\n' * 3)
        pages = [self.invoke('10', 'hit', '-g', 'f*'), self.invoke('10', '-s20', 'hit', '-g', 'f*')]
        self.assertEqual(pages[0].splitlines()[-1], '+ -s 20')
        rows = [dict(path=f'./f{i:02}.txt', line=n, text='hit') for i in range(40) for n in (1, 2, 3)]
        self.assertEqual(json.loads(self.invoke('510', 'hit', '-g', 'f*')), dict(matches=rows[:20], next=20))
        self.assertEqual(json.loads(self.invoke('510', '-s20', 'hit', '-g', 'f*'))['matches'], rows[20:40])
        names = [f'./f{i:02}.txt' for i in range(40)]
        self.assertEqual(json.loads(self.invoke('521', 'f', '-g', 'f*', '.')), dict(paths=names[:30], next=30))
        self.assertEqual(self.invoke('21', '-n2', 'f', '-g', 'f*', '.'), './f00.txt\n./f01.txt\n+ -s 2\n')
        self.assertEqual(self.invoke('21', '-n40', 'f', '-g', 'f*', '.'), '\n'.join(names) + '\n')

    def test_declaration_lists_and_anchors_show_when_more_remain(self):
        sources = {'110': ('.md', '# T{}\n'), '111': ('.py', 'def f{}(): pass\n'), '112': ('.lean', 'def f{} := 1\n')}
        for command, (suffix, text) in sources.items():
            root = Path('src' + command)
            root.mkdir()
            for name in 'cab':
                Path(root, name + suffix).write_text(''.join(map(text.format, range(3))))
            Path(root, 'note' + suffix).write_text('plain\n')
            for target, total in ((f'{root}', 9), (f'{root}/a{suffix}', 3)):
                rows = json.loads(self.invoke(str(int(command) + 500), '-n99', target))
                self.assertEqual([r['path'] for r in rows['matches']],
                                 sorted(r['path'] for r in rows['matches']))
                self.assertEqual((len(rows['matches']), 'more' in rows), (total, False))
                self.assertNotIn('+', self.invoke(command, f'-n{total}', target))
                page = json.loads(self.invoke(str(int(command) + 500), '-n2', target))
                self.assertEqual(page, dict(matches=rows['matches'][:2], next=2))
                self.assertEqual(self.invoke(command, '-n2', target).splitlines()[-1], '+ -s 2')
                page = json.loads(self.invoke(str(int(command) + 500), '-n2', '-s2', target, standalone=False))
                self.assertEqual(page, dict(matches=rows['matches'][2:4], total=total, **({'next': 4} if total > 4 else {})))
        Path('log').write_text('hit\n\n\n\n\n\n' * 4)
        for text in ('hit', 'it'):
            self.assertEqual(self.invoke('19', '-C0', 'log', text), '1:hit\n--\n7:hit\n--\n13:hit\n+ -n 6\n')
            self.assertNotIn('+', self.invoke('19', '-n4', 'log', text))
            self.assertEqual(json.loads(self.invoke('519', '-C0', '-n3', 'log', text))['more'], True)
        self.assertNotIn('+', self.invoke('19', 'log:1'))
        for name in 'abc':
            Path(name).mkdir()
            Path(name, 'same').touch()
        self.assertEqual(self.invoke('18', '-n2', 'same', '.', standalone=False).splitlines()[-1], '+ -n 4')
        self.assertNotIn('+', self.invoke('18', '-n3', 'same', '.', standalone=False))
        self.assertEqual(json.loads(self.invoke('518', '-n2', 'same', '.', standalone=False))['more'], True)

    def test_matching_ranges_round_trip_into_exact_windows(self):
        Path('a:b').write_text('intro\nx1\nx2\nx3\n\nx4\n')
        Path('two').write_text('x5\nx6\nx7\nend\nx8')
        targets = self.invoke('10', '-L', 'x', 'a:b', 'two')
        self.assertEqual(targets, 'a:b:2-4,6\ntwo:1-3,5\n')
        self.assertEqual(self.invoke('114', '-b', *targets.splitlines()), ''.join(f'x{i}\n' for i in range(1, 9)))
        self.assertEqual(self.invoke('10', '--ranges', '-s1', '-n4', '[x]', 'a:b', 'two'),
                         '8 matches\na:b:3-4,6\ntwo:1\n+ -s 5\n')
        page = json.loads(self.invoke('510', '-tcLn3', '-s1', 'x', 'a:b', 'two'))
        self.assertEqual(page, dict(total=8, next=4, locations=[dict(path='two', ranges=[[1, 3]])]))
        self.assertEqual(self.invoke('10', '-Lp2', 'x', 'a:b', 'two'), 'a:b:2-3\ntwo:1-2\n')
        self.assertEqual(self.invoke('510', '-L', 'absent', 'two', status=1), '{"locations":[]}\n')

    def test_matching_ranges_bound_dense_pages_and_save_all(self):
        Path('one').write_text('y\n' * 12000 + '\ny')
        for pattern in ('y', '[y]'):
            self.assertEqual(self.invoke('10', '-Ln12001', pattern, 'one'), 'one:1-12000,12002\n')
        self.assertEqual(self.invoke('10', '-Lcn3', 'y', 'one', '--save', 'result', standalone=False),
                         f'12001 matches\none:1-3\n+ -s 3\nSaved: {self.root}/result\n')
        self.assertEqual(json.loads(Path('result').read_text()),
                         dict(total=12001, locations=[dict(path='one', ranges=[[1, 12000], [12002, 12002]])]))

    def test_tail_pages_from_the_end_without_reversing_results(self):
        self.assertEqual(self.invoke('10', '-itn2', 'needle', 'input'), '9:needleX\n10:Needle\r\n+ -s 2\n')
        for pattern in ('needle', 'nee[d]le'):
            rows = json.loads(self.invoke('510', '--tail', '-il', '-s1', '-n2', pattern, 'input'))
            self.assertEqual(rows, {'total': 4, 'next': 3, 'locations': [{'path': 'input', 'lines': [4, 9]}]})
            self.assertEqual(self.invoke('10', '-itn0', pattern, 'input'), '4 matches\n')
            self.assertEqual(self.invoke('10', '-itn2', '-s4', pattern, 'input', status=1), '4 matches\n')
            self.assertEqual(self.invoke('10', '-itn1', '-s1', '-C2', pattern, 'input'),
                             '4 matches\n@@9±2\n7\n8\nneedleX\nNeedle\r\nlast\n+ -s 2\n')
        Path('dense').write_text('a\n' * 700 + 'last')
        for pattern in ('a', '[a]'):
            block = json.loads(self.invoke('510', '-tcC2', '-n1', '-s1', pattern, 'dense'))['blocks'][0]
            self.assertEqual(block, dict(path='dense', first=698, last=701, matches=[700], lines=['a']*3 + ['last']))

    def test_tail_combines_per_file_caps_scopes_and_filename_pages(self):
        Path('many').mkdir()
        for i in range(6):
            Path(f'many/m{i}.py').write_text('def step():\n    return ok()\n\ndef next():\n    return ok()\n')
        self.assertEqual(self.invoke('10', '-tfn2', 'o[k]', 'many'), 'many/m4.py\nmany/m5.py\n+ -s 2\n')
        files = json.loads(self.invoke('510', '-tfn2', '-s1', 'ok', 'many'))
        self.assertEqual(files, dict(total=6, next=3, paths=['many/m3.py', 'many/m4.py']))
        self.assertEqual(self.invoke('10', '-tlp1', '-n2', 'ok', 'many/m1.py', 'many/m2.py', 'many/m3.py'),
                         'many/m2.py:2\nmany/m3.py:2\n+ -s 2\n')
        scope = json.loads(self.invoke('510', '-tSln1', 'ok', 'many', standalone=False))
        self.assertEqual([(x['path'], x['name']) for x in scope['blocks']], [('many/m5.py', 'next')])

    def test_tail_window_and_saved_page_boundaries(self):
        Path('trace').write_text('α 🚧ok first\nother ok line\nfinal 😀ok here\n')
        for pattern in ('ok', 'o[k]'):
            row = json.loads(self.invoke('510', '-tW2', '-n1', pattern, 'trace'))['matches'][0]
            self.assertEqual(row, dict(path='trace', line=3, column=11, text='… 😀ok…'))
        for flags, expected in (('-tn1', [3]), ('-tcn1', [1, 2, 3])):
            self.invoke('10', flags, '-W2', 'ok', 'trace', '--save', 'snapshot', standalone=False)
            saved = json.loads(Path('snapshot').read_text())
            self.assertEqual([row['line'] for row in saved['matches']], expected)
            self.assertEqual(saved['matches'][-1]['text'], 'final 😀ok here')
            self.assertNotIn('next', saved)

    def test_tail_preserves_absolute_lines_and_checks_earlier_input(self):
        Path('log').write_bytes(b'header\n' + b'start\n' * 48000 + b'error\nwait\n' * 5999 + b'error')
        self.assertEqual(self.invoke('10', '-tln2', 'error', 'log'), 'log:59998,60000\n+ -s 2\n')
        self.assertEqual(self.invoke('10', '-tC1', '-n1', 'error', 'log'), '@@59999-60000:60000\nwait\nerror\n+ -s 1\n')
        self.assertEqual(self.invoke('10', '-tln1', '-p2', 'error', 'log'), 'log:48004\n+ -s 1\n')
        self.assertEqual(self.invoke('10', '-tcin1', 'ERROR', 'log'), '6000 matches\n60000:error\n+ -s 1\n')
        # Several substring candidates near EOF, but only the first hit is a word.
        Path('log').write_bytes(b'error\n' + b'errors\n' * 24000)
        args = ['10', '-twn1', 'error', 'log']
        self.assertEqual(self.invoke(*args), '1:error\n')
        if self.native:
            self.assertEqual(subprocess.check_output([BINARY, *args], env=dict(os.environ, PATH='')), b'1:error\n')
        # An earlier match (and its context) can exceed a single input block.
        Path('log').write_text('🔥' + 'q' * 150000 + 'err\nmore\n\nstop\nerr\nfinal')
        self.assertEqual(self.invoke('10', '-tn1', '-C1', 'e[r]r', 'log'), '@@5±1\nstop\nerr\nfinal\n+ -s 1\n')

    def test_consecutive_hit_ranges_only_in_text_headers(self):
        source = 'def run():\n    hit(1)\n    hit(2)\n    hit(3)\n    gap()\n    hit(4)\n    hit(5)\n'
        Path('calls.py').write_text(source)
        for flag in ('-C1', '-tC1', '-FC1'):
            args = (flag, 'hit', 'calls.py')
            self.assertEqual(self.invoke('10', *args), '@@1-7:2-4,6,7\n' + source)
            block, = json.loads(self.invoke('510', *args))['blocks']
            self.assertEqual(block['matches'], [2, 3, 4, 6, 7])
            self.assertEqual(block['lines'], source.splitlines())
        self.assertEqual(self.invoke('10', '-Sl', 'hit', 'calls.py', standalone=False), '1-7:2-4,6,7 run\n')
        self.assertEqual(self.invoke('10', '-S', 'hit', 'calls.py', standalone=False), '@@1-7:2-4,6,7 run\n' + source)
        self.assertEqual(self.invoke('10', '-l', 'hit', 'calls.py'), 'calls.py:2,3,4,6,7\n')

    def test_repeated_hits_keep_locations_pages_and_file_boundaries(self):
        Path('a').write_bytes(b'hit\nhit\nhit\nskip\nhit\nhit\nhit!\nhit\r\nhit\n')
        Path('b').write_bytes(b'hit\nhit\nhit')
        body = 'a\n1-3,5,6:hit\n7:hit!\n8:hit\r\n9:hit\nb\n1-3:hit\n'
        for pattern in ('hit', 'h[i]t'):
            args = (pattern, 'a', 'b')
            self.assertEqual(self.invoke('10', *args), body)
            self.assertEqual(self.invoke('10', '-cn4', *args), '11 matches\na\n1-3,5:hit\n+ -s 4\n')
            self.assertEqual(self.invoke('10', '-tn4', *args), 'a\n9:hit\nb\n1-3:hit\n+ -s 4\n')
            self.assertEqual(self.invoke('10', '-s1', '-n4', *args), '11 matches\na\n2,3,5,6:hit\n+ -s 5\n')
        preview = self.invoke('10', '-cn3', 'hit', 'a', '--save', 'all', standalone=False)
        self.assertEqual(preview, f'8 matches\n1-3:hit\n+ -s 3\nSaved: {self.root}/all\n')
        saved = json.loads(Path('all').read_text())
        self.assertEqual(saved, json.loads(self.invoke('510', '-c', 'hit', 'a')))
        self.assertEqual([m['line'] for m in saved['matches']], [1, 2, 3, 5, 6, 7, 8, 9])
        self.assertEqual(self.invoke('10', '-W1', 'hit', 'b'), '1:1:h…\n2:1:h…\n3:1:h…\n')

    def test_repeated_hits_do_not_force_a_full_log(self):
        line = 'retry: ' + 'x' * 700
        Path('log').write_text((line + '\n') * 120)
        self.assertEqual(self.invoke('10', '-n120', 'retry', 'log'), '1-120:' + line + '\n')

    def test_overlap_separate_blocks_crlf_and_whole_word(self):
        text = self.invoke('match', '-iwC1', 'needle', 'input')
        self.assertEqual(text, '@@2,4±1\nfirst\nneedle\n  between\nneedle\n\n@@10±1\nneedleX\nNeedle\r\nlast\n')
        blocks = json.loads(self.invoke('510', '-i', '-w', '--context=1', 'needle', 'input'))['blocks']
        self.assertEqual(blocks, [
            dict(path='input', first=1, last=5, matches=[2, 4], lines=['first', 'needle', '  between', 'needle', '']),
            dict(path='input', first=9, last=11, matches=[10], lines=['needleX', 'Needle\r', 'last']),
        ])
        self.assertEqual(self.invoke('10', '-w', 'needle', 'input'), '2,4:needle\n')
        self.assertEqual(self.invoke('10', '-C0', 'needle', 'input'), '2,4:needle\n9:needleX\n')

    def test_limit_preserves_tail_and_does_not_cross_files(self):
        self.assertEqual(self.invoke('10', '-n1', '-C', '2', 'needle', 'input'),
                         '@@1-4:2\nfirst\nneedle\n  between\nneedle\n+ -s 1\n')
        Path('one').write_text('needle\n')
        Path('two').write_text('needle\nagain\n')
        # Explicit inputs can be searched in either order by rg.
        block, = json.loads(self.invoke('510', '-n1', '-C3', 'needle', 'one', 'two'))['blocks']
        self.assertEqual(block['lines'], Path(block['path']).read_text().splitlines())
        self.assertEqual(block['matches'], [1])

    def test_content_path_search_counts_files_and_keeps_path_boundaries(self):
        Path('src').mkdir()
        for name, text in [('a.py', 'target\ntarget\n'), ('b.py', 'TARGET\n'),
                           ('c.py', 'targeting\n'), ('target.py', 'none\n'),
                           ('d.txt', 'target'), ('e\nf.py', 'target'), ('.hidden', 'target')]:
            Path('src', name).write_text(text)
        self.assertEqual(self.invoke('10', '-fiwF', '-g*.py', 'target', 'src'),
                         'src/a.py\nsrc/b.py\n"src/e\\nf.py"\n')
        self.assertEqual(self.invoke('10', '-fn0', '--hidden', 'target', 'src'), '5 paths\n')
        self.assertEqual(self.invoke('10', '-f', '-n1', 'targe[t]', 'src'), 'src/a.py\n+ -s 1\n')
        self.assertEqual(self.invoke('10', '-f', 'needle', 'input'), 'input\n')
        self.assertEqual(self.invoke('10', '-fc', 'none-at-all', 'src', status=1), '0 paths\n')
        self.assertEqual(self.invoke('10', '-f', 'none-at-all', 'input', status=1), '')
        result = self.invoke('510', '--files-with-matches', '-wi', '-s1', '-n2', 'target', 'src')
        self.assertEqual(json.loads(result), {'paths': ['src/b.py', 'src/d.txt'], 'total': 4, 'next': 3})
        self.assertEqual(self.invoke('10', '-fs8', 'target', 'src', status=1), '4 paths\n')

    def test_content_paths_for_known_inputs_need_no_other_process(self):
        if not self.native:
            self.skipTest('native match unavailable')
        Path('later').write_bytes(b'word\n' * 19000 + b'needle\n' * 4)
        Path('none').write_text('needles\n')
        Path('a\nb').write_text('needle\n')
        for flags in ('-fw', '-fwc', '-fws1', '-fwn0'):
            args = ('510', flags, 'needle', 'later', 'none', 'a\nb', 'input')
            reference = self.invoke(*args)
            actual = subprocess.check_output([BINARY, *args], env=dict(os.environ, PATH=''))
            self.assertEqual(actual, reference.encode())

    def test_content_paths_save_all_hits_and_protect_undisplayed_inputs(self):
        for name in ('first', 'second', 'third'):
            Path(name).write_text('x\nx\n')
        args = ('510', '-fcn1', 'x', 'first', 'second', 'third')
        page = json.loads(self.invoke(*args, '--save', 'all.json', standalone=False))
        self.assertEqual(page['paths'], ['first'])
        self.assertEqual(page['total'], 3)
        self.assertEqual(json.loads(Path('all.json').read_text())['paths'], ['first', 'second', 'third'])
        self.invoke(*args, '--save', 'third', status=2, standalone=False)
        self.assertEqual(Path('third').read_text(), 'x\nx\n')
        for flags in ('-fS', '-fp2'):
            self.invoke('10', flags, 'x', 'first', status=2, standalone=False)

    def test_per_file_cap_precedes_counting_paging_and_context(self):
        Path('src').mkdir()
        for name in ('a', 'b', 'c'):
            Path('src', name).write_text('before\nhit\nhit\nafter\nhit\n')
        self.assertEqual(self.invoke('10', '-lcp1', 'hit', 'src'),
                         '3 matches\nsrc/a:2\nsrc/b:2\nsrc/c:2\n')
        self.assertEqual(self.invoke('10', '-n0', '--per-file=2', 'hi[t]', 'src'), '6 matches\n')
        self.assertEqual(self.invoke('10', '-s1', '-n1', '-p', '1', 'hit', 'src/a', 'src/b', 'src/c'),
                         '3 matches\nsrc/b\n2:hit\n+ -s 2\n')
        for pattern, paths in [('hit', ['src/a', 'src/b', 'src/c']), ('h.t', ['src'])]:
            args = ('510', '-p1', '-s1', '-n1', '-C2', pattern, *paths)
            result = json.loads(self.invoke(*args))
            self.assertEqual(result, dict(total=3, next=2, blocks=[
                dict(path='src/b', first=1, last=4, matches=[2], lines=['before', 'hit', 'hit', 'after'])]))
            self.invoke(*args, '--save', 'all', standalone=False)
            full = json.loads(Path('all').read_text())
            self.assertEqual([b['matches'] for b in full['blocks']], [[2]] * 3)
            self.assertEqual(full['total'], 3)
        with self.assertRaises(SystemExit):
            self.invoke('10', '-p0', 'hit', 'src')

    def test_per_file_cap_keeps_first_source_example_and_newline_paths(self):
        for path in ('one.py', 'two.py'):
            Path(path).write_text('def start():\n    run()\n    run()\ndef end(): run()\n')
        result = json.loads(self.invoke('510', '-Slcp1', 'run', 'one.py', 'two.py', standalone=False))
        self.assertEqual([b['name'] for b in result['blocks']], ['start', 'start'])
        self.assertEqual(result['total'], 2)
        Path('a\nb').write_text('start\nrun\nrun\n')
        self.assertEqual(self.invoke('10', '-cp1', 'ru[n]', 'a\nb', 'two.py'),
                         '2 matches\n"a\\nb"\n2:run\ntwo.py\n2:    run()\n')

    def test_scope_paths_empty_and_save(self):
        Path('sub').mkdir()
        Path('sub/a\nb.txt').write_text('first\nword.*\nlast\n')
        args = ('-FC1', '-g*.txt', 'word.*', 'sub')
        self.assertEqual(self.invoke('10', *args), '"sub/a\\nb.txt"\n@@2±1\nfirst\nword.*\nlast\n')
        self.assertEqual(self.invoke('10', '-C1', 'absent', 'input', status=1), '')
        self.assertEqual(json.loads(self.invoke('510', '-C1', 'absent', 'input', status=1)), {'blocks': []})
        data = json.loads(self.invoke('510', *args, '--save', 'out', standalone=False))
        data.pop('saved_to')
        self.assertEqual(json.loads(Path('out').read_text()), data)
        self.invoke('10', *args, '--save', 'sub/a\nb.txt', status=2, standalone=False)
        self.assertTrue(Path('sub/a\nb.txt').read_text().startswith('first'))

    def test_ordered_match_page_and_location_handoff(self):
        Path('more').write_text('needle needle\nanother\nneedle')
        locations = self.invoke('10', '-ln4', 'needle', 'input', 'more')
        self.assertEqual(locations, 'input:2,4,9\nmore:1\n+ -s 4\n')
        windows = self.invoke('114', '-C0', *locations.splitlines()[:-1])
        self.assertEqual(windows, 'input\n@@2-2\nneedle\n@@4-4\nneedle\n@@9-9\nneedleX\nmore\n@@1-1\nneedle needle\n')
        self.assertEqual(self.invoke('10', '-cln2', 'needle', 'input', 'more'),
                         '5 matches\ninput:2,4\n+ -s 2\n')
        self.assertEqual(self.invoke('10', '--locations', '--skip=2', '-n2', 'needle', 'input', 'more'),
                         '5 matches\ninput:9\nmore:1\n+ -s 4\n')
        data = json.loads(self.invoke('510', '-ls4', 'needle', 'input', 'more'))
        self.assertEqual(data, dict(locations=[dict(path='more', lines=[3])], total=5))
        self.assertEqual(self.invoke('10', '-c', 'absent', 'input', status=1), '0 matches\n')
        self.assertEqual(self.invoke('10', '-s20', 'needleX', 'input', status=1), '1 match\n')
        data = json.loads(self.invoke('510', '-cn1', 'needle', 'input'))
        self.assertEqual(data, dict(matches=[dict(path='input', line=2, text='needle')], total=3, next=1))

    def test_scope_search_deduplicates_declarations_and_preserves_hit_lines(self):
        source = ('class Client:\n    def fetch(self):\n        log("timeout")\n'
                  '        raise Error("timeout")\n\n# timeout\n')
        Path('client.py').write_text(source)
        Path('tests').mkdir()
        Path('tests/case.py').write_text('def test():\n    assert "Timeout"\n')
        Path('guide.md').write_text('timeout\n')
        Path('.hidden.py').write_text('def hidden(): return "timeout"\n')
        fast = (BINARY.parent / 'hash.so').is_file()
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root), COPS_SOURCE_CACHE='1'):
            os.environ.pop('PYTHONWARNINGS', None)
            os.environ.pop('PYTHONINTMAXSTRDIGITS', None)
            self.assertEqual(self.invoke('10', '-FSl', 'timeout', 'client.py', standalone=fast),
                             '2-4:3,4 Client.fetch\n6 <module>\n')
            body = self.invoke('10', '--scope', '-n2', 'timeo.t', 'client.py', standalone=fast)
            self.assertEqual(body, '@@2-4:3,4 Client.fetch\n' + '\n'.join(source.splitlines()[1:4]) + '\n+ -s 2\n')
            rows = json.loads(self.invoke('510', '-Sic', 'timeo.t', '.', standalone=fast))
            self.assertEqual(rows['total'], 4)
            self.assertEqual([b['name'] for b in rows['blocks']], ['Client.fetch', None, 'test'])
            self.assertEqual(rows['blocks'][0]['matches'], [3, 4])
            self.assertEqual(rows['blocks'][0]['lines'], source.splitlines()[1:4])
            self.assertEqual(rows['blocks'][-1]['matches'], [2])
            self.assertIn('1 hidden', self.invoke('10', '-Sl', '--hidden', 'timeout', '.', standalone=fast))
            page = json.loads(self.invoke('510', '-Slis1', '-n2', 'timeout', '.', standalone=fast))
            self.assertEqual((page['total'], page['next']), (4, 3))
            self.assertEqual(page['blocks'][0]['matches'], [4])
            self.assertNotIn('lines', page['blocks'][0])
            self.assertEqual(self.invoke('10', '-Sl', 'none', '.', status=1, standalone=fast), '')

    def test_scope_globs_count_source_hits_before_paging(self):
        Path('code').mkdir()
        Path('code/a.txt').write_text('hit\n' * 30)
        Path('code/b.py').write_text('def first(): hit()\ndef second(): hit()\n')
        Path('code/c.txt').write_text('hit\n')
        Path('code/d.py').write_text('def third(): hit()\n')
        fast = (BINARY.parent / 'hash.so').is_file()
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root), COPS_SOURCE_CACHE='1'):
            page = self.invoke('10', '-Sls1', '-n1', '-g', '*', 'hit', 'code', standalone=fast)
            self.assertEqual(page, '3 matches\ncode/b.py\n2 second\n+ -s 2\n')
            self.assertEqual(self.invoke('10', '-Sl', '-g', '*.txt', 'hit', 'code', status=1), '')

    def test_scope_search_preserves_counts_across_overlapping_paths(self):
        Path('a.py').write_text('def call():\n    hit()\n')
        Path('b.py').write_text('def other(): hit()\n')
        with patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root), COPS_SOURCE_CACHE='1'):
            response = self.invoke('510', '-Slc', 'h.t', 'a.py', 'b.py', 'a.py', standalone=False)
        data = json.loads(response)
        self.assertEqual(data['total'], 3)
        self.assertEqual([(b['name'], b['matches']) for b in data['blocks']], [('call', [2, 2]), ('other', [1])])

    def test_scope_search_reuses_regex_results_on_a_miss(self):
        if not self.native:
            self.skipTest('build COPS first')
        scanner = self.deps / 'rg'
        binary = scanner.resolve()
        scanner.unlink()
        scanner.write_text(f'#!/bin/sh\necho call >> trace\nexec "{binary}" "$@"\n')
        scanner.chmod(0o700)
        (self.deps / 'python3').symlink_to(shutil.which('python3'))
        env = dict(os.environ, PATH=str(self.deps), XDG_RUNTIME_DIR=str(self.root), COPS_SOURCE_CACHE='1')
        for n, command in [(1, ['510']), (64, ['510']), (65, ['510']), (81, ['--json', 'match', '-c'])]:
            Path('worker.py').write_text('def run():\n' + '    log("retry")\n' * n)
            Path('trace').write_text('')
            out = subprocess.check_output([BINARY, *command, '-Sln80', 'r.try', 'worker.py'],
                                          env=env, timeout=20)
            self.assertEqual(Path('trace').read_text(), 'call\n')
            page = json.loads(out)
            self.assertEqual(page['blocks'][0]['matches'], list(range(2, min(n, 80) + 2)))
            if n > 80:
                self.assertEqual((page['total'], page['next']), (81, 80))

    def test_scope_search_partial_results_and_complete_save(self):
        Path('a.py').write_text('def f(): return hit()\n\ndef g(): return hit()\n')
        Path('b.py').write_text('def broken(): hit(\n')
        data = json.loads(self.invoke('510', '-Scn1', 'hit', 'a.py', '--save', 'saved', standalone=False))
        self.assertEqual((len(data['blocks']), data['total'], data['next']), (1, 2, 1))
        full = json.loads(Path('saved').read_text())
        self.assertEqual([b['name'] for b in full['blocks']], ['f', 'g'])
        self.assertNotIn('next', full)
        data = json.loads(self.invoke('510', '-S', 'hit', '.', status=2, standalone=False))
        self.assertTrue(data['partial'])
        self.assertIn('b.py', data['diagnostic'])
        self.assertEqual(len(data['blocks']), 2)
        self.invoke('10', '-S', 'hit', 'a.py', '--save', 'a.py', status=2, standalone=False)
        self.invoke('10', '-S', '-C-1', 'hit', 'a.py', status=2, standalone=False)

    def test_search_context_groups_only_page_hits_and_clips_to_scope(self):
        Path('a.py').write_text('hit()\ndef f():\n    hit()\n    hit()\n    done()\n'
                                '    pause()\n    done()\n    hit()\ndef g(): hit()\n')
        self.assertEqual(self.invoke('10', '-SC1', 'hit', 'a.py', standalone=False),
                         '1 <module>\n1:hit()\n2-8 f\n@@3,4±1\ndef f():\n    hit()\n    hit()\n'
                         '    done()\n@@7-8:8\n    done()\n    hit()\n9 g\n9:def g(): hit()\n')
        self.assertEqual(self.invoke('10', '-SC0', '-p2', 'hit', 'a.py', standalone=False),
                         '1 <module>\n1:hit()\n2-8 f\n3:    hit()\n')
        page = json.loads(self.invoke('510', '-Stc', '-C1', '-s1', '-n1', 'hit', 'a.py',
                                      '--save', 'all', standalone=False))
        self.assertEqual((page['total'], page['next']), (5, 2))
        self.assertEqual(len(page['blocks']), 1)
        block = page['blocks'][0]
        self.assertEqual((block['first'], block['last'], block['matches']), (2, 8, [8]))
        self.assertEqual(block['windows'], [dict(path='a.py', first=7, last=8,
                                                matches=[8], lines=['    done()', '    hit()'])])
        self.assertNotIn('lines', block)
        saved = json.loads(Path('all').read_text())
        self.assertEqual([b['matches'] for b in saved['blocks']], [[1], [3, 4, 8], [9]])
        self.assertEqual([w['matches'] for w in saved['blocks'][1]['windows']], [[3, 4], [8]])
        self.assertNotIn('next', saved)
        self.assertEqual(self.invoke('10', '-SC1', '-n0', 'hit', 'a.py', standalone=False), '5 matches\n')
        self.assertEqual(self.invoke('10', '-SC1', 'absent', 'a.py', status=1, standalone=False), '')
        with self.assertRaises(SystemExit):
            self.invoke('10', '-SlC1', 'hit', 'a.py')

    def test_counted_context_and_full_save(self):
        Path('many').write_text('needle\n' * 10000 + 'trailing')
        args = ('510', '-s5000', '-n1', '-C2', 'needle', 'many')
        data = json.loads(self.invoke(*args))
        self.assertEqual(data['total'], 10000)
        self.assertEqual(data['next'], 5001)
        self.assertEqual(data['blocks'], [dict(path='many', first=4999, last=5003, matches=[5001],
                                              lines=['needle'] * 5)])
        saved = json.loads(self.invoke(*args, '--save', 'all', standalone=False))
        saved.pop('saved_to')
        self.assertEqual(data, saved)
        full = json.loads(Path('all').read_text())
        self.assertEqual(full['total'], 10000)
        self.assertNotIn('next', full)
        self.assertEqual(full['blocks'][0]['matches'], list(range(1, 10001)))
        self.assertEqual(full['blocks'][0]['lines'][-1], 'trailing')
        self.invoke('510', '-lcn1', 'needle', 'input', 'many', '--save', 'many', status=2, standalone=False)
        self.assertEqual(Path('many').read_text().count('needle'), 10000)

    def test_match_windows_keep_the_first_byte_column_and_whole_characters(self):
        Path('wide').write_text('é' * 8 + 'aHITb--HIT\nHIT here\n☃😸HIT')
        expected = '1:18:…éééaHITb…\n2:1:HIT …\n3:8:☃😸HIT\n'
        self.assertEqual(self.invoke('10', '-W4', 'HIT', 'wide'), expected)
        self.assertEqual(self.invoke('10', '--window=4', 'H.T', 'wide'), expected)
        result = json.loads(self.invoke('510', '-cW4', '-s1', '-n1', 'HI[T]', 'wide'))
        self.assertEqual(result, dict(total=3, next=2, matches=[
            dict(path='wide', line=2, column=1, text='HIT …')]))
        self.assertEqual(self.invoke('10', '-W2', '$', 'wide'),
                         '1:27:…IT\n2:9:…re\n3:11:…IT\n')
        self.assertEqual(self.invoke('10', '-W1', r'(?-u:\xa9)', 'wide'), '1:2:é…\n')
        self.assertEqual(self.invoke('10', '-W3', 'absent', 'wide', status=1), '')

    def test_match_windows_stream_past_large_prefixes_and_suffixes(self):
        pad = '🍐' * 300000
        Path('long.py').write_text('abHIT' + pad + '\n' + pad + 'HIT' + pad + '\nHIT\n' + pad + 'HIT')
        expected = ('4 matches\n1:3:abHIT🍐…\n2:1200001:…🍐🍐🍐🍐HIT🍐…\n'
                    '3:1:HIT\n4:1200001:…🍐🍐🍐🍐HIT\n')
        self.assertEqual(self.invoke('10', '-cW4', 'H.T', 'long.py'), expected)
        self.assertEqual(self.invoke('10', '-W2', '-s2', '$', 'long.py'),
                         '4 matches\n3:4:…IT\n4:1200004:…IT\n')

    def test_match_windows_page_by_line_and_save_complete_source(self):
        prefix = 'x' * 77000
        Path('wide').write_text(prefix + 'HIT!\nagain HIT\n')
        Path('second').write_text('HIT\n')
        self.assertEqual(self.invoke('10', '-p1', '-W3', '-c', 'HIT', 'wide', 'second'),
                         '2 matches\nwide\n1:77001:…xxxHIT…\nsecond\n1:1:HIT\n')
        args = ('510', '-W3', '-s1', '-n1', 'HIT', 'wide')
        page = json.loads(self.invoke(*args, '--save', 'full', standalone=False))
        self.assertEqual(page['matches'], [dict(path='wide', line=2, column=7, text='…in HIT')])
        saved = json.loads(Path('full').read_text())
        self.assertEqual([m['text'] for m in saved['matches']], [prefix + 'HIT!', 'again HIT'])
        self.assertEqual([m['column'] for m in saved['matches']], [77001, 7])
        self.assertEqual(saved['total'], 2)
        self.assertNotIn('next', saved)
        self.invoke('10', '-W3', '-n1', 'HIT', 'wide', '--save', 'first', standalone=False)
        self.assertEqual(json.loads(Path('first').read_text()), dict(matches=saved['matches'][:1]))
        self.invoke('510', '-W3', 'HIT', 'wide', '--save', 'wide', standalone=False, status=2)
        self.assertEqual(Path('wide').read_text(), prefix + 'HIT!\nagain HIT\n')

    def test_regex_counts_and_locations_skip_long_source_rows(self):
        Path('wide').write_text('HIT\n' + 'x' * 200000 + 'HIT\nnext HIT\n')
        pattern = 'H.T'
        self.assertEqual(self.invoke('10', '-n0', pattern, 'wide'), '3 matches\n')
        self.assertEqual(self.invoke('10', '-lc', pattern, 'wide'), '3 matches\nwide:1,2,3\n')
        self.assertEqual(self.invoke('10', '-cn1', pattern, 'wide'), '3 matches\n1:HIT\n+ -s 1\n')
        page = json.loads(self.invoke('510', '-s2', pattern, 'wide'))
        self.assertEqual(page, dict(total=3, matches=[dict(path='wide', line=3, text='next HIT')]))

    def test_long_literal_previews_need_no_external_search(self):
        if not self.native:
            self.skipTest('requires native match')
        pad = '🍐' * 320000
        Path('very-long').write_text('HIT' + pad + 'HIT\n' + 'x' * 65535 + 'HIT' + pad +
                                     '\n' + pad + '\n' + pad + 'HIT\nHIT')
        for opts in (['-cW4'], ['-lc'], ['-n0'], ['-s2', '-W4'], ['-p2', '-W4']):
            args = ['510', *opts, 'HIT', 'very-long']
            expected = self.invoke(*args)
            proc = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, expected.encode(), b''))

    def test_zero_limit_counts_matching_lines_without_a_page(self):
        Path('sample.py').write_text('needle(needle())\n# Needle\n')
        self.assertEqual(self.invoke('10', '-in0', 'needle', 'input', 'sample.py'), '6 matches\n')
        self.assertEqual(self.invoke('10', '-n0', 'absent', 'input', status=1), '0 matches\n')
        self.assertEqual(self.invoke('10', '--limit=0', '-w', 'needl[e]', 'sample.py'), '1 match\n')
        for flags, key in [('-i', 'matches'), ('-li', 'locations'), ('-iC2', 'blocks'), ('-Si', 'blocks')]:
            page = json.loads(self.invoke('510', '-n0', flags, 'needl[e]', 'sample.py'))
            self.assertEqual(page, {key: [], 'total': 2})
        self.assertEqual(self.invoke('10', '-n0', '-s4', 'needle', 'input', status=1), '3 matches\n')
        saved = json.loads(self.invoke('510', '-ln0', 'needle', 'input', '--save', 'all', standalone=False))
        self.assertEqual(saved['locations'], [])
        self.assertNotIn('next', saved)
        self.assertEqual(json.loads(Path('all').read_text()),
                         {'locations': [{'path': 'input', 'lines': [2, 4, 9]}], 'total': 3})

    def test_zero_limit_counts_files_and_saves_the_full_selection(self):
        Path('src').mkdir()
        for name in ('a.py', 'b\nc.py', 'd.txt', '.hidden.py'):
            Path('src', name).touch()
        self.assertEqual(self.invoke('21', '-n0', r'\.py$', 'src'), '2 paths\n')
        self.assertEqual(self.invoke('21', '--limit=0', 'none', 'src', status=1), '0 paths\n')
        self.assertEqual(json.loads(self.invoke('521', '-n0', '', 'src')), {'paths': [], 'total': 3})
        self.assertEqual(json.loads(self.invoke('521', '-n0', '--hidden', '', 'src')), {'paths': [], 'total': 4})
        self.invoke('521', '-n0', r'\.py$', 'src', '--save', 'all', standalone=False)
        self.assertEqual(json.loads(Path('all').read_text()),
                         {'paths': ['src/a.py', 'src/b\nc.py'], 'total': 2})

    def test_counted_literal_lines_cross_read_boundaries(self):
        # Vary alignment, including a match split across a 64 KiB read.
        row = b'[TASK]12 [task]12\n{TASK}12\n\n'
        prefix = row * (65536 // len(row))
        text = prefix + b'x' * (65533 - len(prefix)) + b'[task]12\n' + row * 2600 + b'[Task]12'
        Path('log').write_bytes(text)
        count = len(prefix) // len(row) + 2602
        self.assertEqual(self.invoke('10', '-iFn0', '[Task]12', 'log'), f'{count} matches\n')
        self.assertEqual(self.invoke('10', '-iFlcn2', '[Task]12', 'log'),
                         f'{count} matches\nlog:1,4\n+ -s 2\n')
        self.assertEqual(self.invoke('10', '-iFn0', '-p3000', '[Task]12', 'log', 'log'), '6000 matches\n')

    def test_count_only_uses_the_same_binary_and_encoding_rules_as_search(self):
        Path('mixed').mkdir()
        Path('mixed/text').write_text('match match\n')
        Path('mixed/blob').write_bytes(b'match\nmatch\0match\n')
        Path('mixed/wide').write_bytes('match\nnext\n'.encode('utf-16'))
        for paths in (['mixed'], ['mixed/blob', 'mixed/text', 'mixed/wide']):
            # A full result may need Python to represent an embedded NUL.
            counted = json.loads(self.invoke('510', '-cn20', 'mat.h', *paths, standalone=False))
            for opt in ('-n0', '-ln0'):
                total = json.loads(self.invoke('510', opt, 'mat.h', *paths))
                self.assertEqual(total['total'], len(counted['matches']))

    def test_python_totals_only_skip_match_records_for_explicit_files(self):
        Path('two').write_bytes(b'needle needle\nno\nneedle\n')
        with patch.object(subprocess, 'Popen', wraps=subprocess.Popen) as start:
            page = json.loads(self.invoke('510', '-C1', '-n0', 'needle', 'input', 'two', standalone=False))
            self.assertIn('--count', start.call_args_list[0].args[0])
            self.assertEqual(page, {'total': 5, 'blocks': []})
            start.reset_mock()
            self.invoke('510', '-n0', 'needle', 'two', '--save', 'all.json', standalone=False)
            self.assertIn('--json', start.call_args_list[0].args[0])
        saved = json.loads(Path('all.json').read_bytes())
        self.assertEqual([row['line'] for row in saved['matches']], [1, 3])

    def test_regex_count_preserves_file_caps_and_directory_binary_notices(self):
        Path('src').mkdir()
        Path('src/p\nr').write_text('a\n' * 18000)
        Path('src/utf16').write_bytes('a\na\na\n'.encode('utf-16'))
        for flags, field in [('-Ln0', 'locations'), ('-C1', 'blocks'), ('-W2', 'matches')]:
            page = self.invoke('510', flags, '-n0', '-p2', '[a]', 'src/p\nr', 'src/utf16')
            self.assertEqual(json.loads(page), {field: [], 'total': 4})
        self.assertEqual(self.invoke('10', '-n0', '-s18003', '[a]', 'src/p\nr', 'src/utf16', status=1),
                         '18003 matches\n')
        # A directory search may report a hit before discovering a NUL byte.
        Path('src/raw').write_bytes(b'\r\n' * 8 + b'\0foo\0\n' + b'\r\n' * 8 + b'foo')
        page = json.loads(self.invoke('510', '-wc', '.', 'src', standalone=False))
        self.assertEqual(json.loads(self.invoke('510', '-wn0', '.', 'src'))['total'], page['total'])

    def test_directory_totals_use_all_matched_lines_before_binary_notices(self):
        root = Path('logs')
        root.mkdir()
        (root / 'late.bin').write_bytes(b'warning\n' + b'other\n' * 18000 + b'\0warning\n')
        (root / '999 matched lines\n').write_text('warning warning\nwarning\n')
        (root / 'wide').write_bytes('warning\nwarning\n'.encode('utf-16'))
        for options in ([], ['-p1'], ['-C2', '-p1'], ['-l'], ['-W1']):
            with self.subTest(options=options):
                page = json.loads(self.invoke('510', '-c', *options, 'warn', 'logs', standalone=False))
                with patch.object(subprocess, 'Popen', wraps=subprocess.Popen) as start:
                    total = self.invoke('510', '-n0', *options, 'warn', 'logs')
                    self.assertIn('--stats', start.call_args_list[0].args[0])
                    self.assertIn('--no-filename', start.call_args_list[0].args[0])
                self.assertEqual(json.loads(total)['total'], page['total'])
        self.assertEqual(self.invoke('10', '-n0', 'absent', 'logs', status=1), '0 matches\n')

    def test_unfamiliar_directory_stats_retry_json(self):
        real = shutil.which('rg')
        tool = self.deps / 'rg'
        tool.unlink()
        tool.write_text('#!/bin/sh\nfor arg do\n  if [ "$arg" = --stats ]; then\n'
                        '    printf "999\\n4 matched lines\\n5 matched lines\\n"\n    exit 0\n  fi\ndone\n'
                        'exec "$TEST_ORIGINAL_RG" "$@"\n')
        tool.chmod(0o700)
        with patch.dict(os.environ, PATH=str(self.deps), TEST_ORIGINAL_RG=real):
            self.assertEqual(self.invoke('10', '-n0', 'needle', '.'), '3 matches\n')

    def test_counted_regex_across_files_and_no_external_literal_scanner(self):
        Path('sub').mkdir()
        for name in ('a\nb', 'c', 'd'):
            Path('sub', name).write_text('start\nneedle\nX needle X\nneedleX\nend\n')
        self.assertEqual(self.invoke('10', '-lcn4', 'needle.*', 'sub'),
                         '9 matches\n"sub/a\\nb":2,3,4\nsub/c:2\n+ -s 4\n')
        for opts in (['-c', '-C2'], ['-wc'], ['-ls2'], ['-s1']):
            self.invoke('510', *opts, '-n2', 'needl[e]', 'sub')
        self.invoke('510', '-s1', '-C2', '-n1', 'needl[e]', 'sub', standalone=False)
        if self.native:
            for opts in (['-lc'], ['-C2', '-s1'], ['-s2']):
                args = ['510', *opts, '-n1', 'needle', 'input', 'sub/c']
                expected = self.invoke(*args)
                proc = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, expected.encode(), b''))

    def test_counted_regex_stream_boundaries_and_binary_notices(self):
        Path('cases').mkdir()
        Path('cases/one:x').write_bytes(('needle:🍐\r\n' * 4096 + 'needle').encode())
        Path('cases/two').write_text('needle twice needle\n')
        args = ('-s4095', '-n3', 'needl[e]', 'cases')
        result = json.loads(self.invoke('510', *args))
        self.assertEqual(result['total'], 4098)
        self.assertEqual([r['text'] for r in result['matches']], ['needle:🍐\r', 'needle', 'needle twice needle'])
        self.assertEqual(self.invoke('10', '-l', *args), '4098 matches\ncases/one:x:4096,4097\ncases/two:1\n')
        Path('binary').write_bytes(b'needle\n\0needle\n')
        self.invoke('510', '-lc', 'needl[e]', 'binary')

    def test_single_file_literals_with_no_external_tools(self):
        if not self.native:
            self.skipTest('requires native match')
        src = ['first', 'a.a', '  aaa ', 'aaax', '_aaa', 'aAaaA', 'AAa', 'a.a', 'aaa']
        Path('small file').write_text('\n'.join(src + [''] * 140 + src))
        Path('utf8').write_text('éé\n中文aa\n🍵 A\n中文\r\n')
        for code in ('10', '510'):
            for flags, pattern in [([], 'aaa'), (['-w'], 'aaa'), (['-Fi', '-n1'], 'a.a'),
                                   (['-C2'], 'aaa'), (['-iwC3'], 'aaa'), (['-C3', '-n1'], 'aaa'),
                                   (['-FC1'], 'a.a'), (['-C100'], 'first'), (['-C2'], 'absent'),
                                   ([], 'absent'), ([], '中文'), (['-C1'], '中文')]:
                status = 1 if pattern == 'absent' else 0
                args = [code, *flags, pattern, 'utf8' if pattern == '中文' else 'small file']
                expected = self.invoke(*args, status=status)
                p = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (status, expected.encode(), b''), args)

    def test_regex_paging_keeps_only_selected_match_numbers_and_neighboring_lines(self):
        Path('root').mkdir()
        Path('root/a').write_bytes(b'needle\n' * 18000 + b'a-only\nneedle\n')
        Path('root/b').write_bytes(b'b-only\nneedleB\r\nneedleC\nlast\n\n\n\nneedle')
        for skip in (0, 17999, 18000, 18001, 18002, 18003):
            with self.subTest(skip=skip):
                args = (f'-s{skip}', '-n1', '-C2', 'needl[e]', 'root')
                self.invoke('10', *args)
                page = json.loads(self.invoke('510', *args))
                self.assertEqual(page['total'], 18004)
                self.assertEqual(sum(len(b['matches']) for b in page['blocks']), 1)
                if skip == 18001:
                    self.assertEqual(page['blocks'][0]['lines'], ['b-only', 'needleB\r', 'needleC', 'last'])
        self.invoke('510', '-C2', '-s18004', 'needl[e]', 'root', status=1)

    def test_ordered_explicit_file_context_needs_no_subprocess(self):
        if not self.native:
            self.skipTest('requires native match')
        Path('a\nline').write_text('one\nneedle\nneedle\nlast\n')
        Path('other').write_text('before café\nneedle\nafter 🎵\n')
        Path('empty').touch()
        files = ['other', 'empty', 'input', 'a\nline', 'a\nline']
        for code in ('10', '510'):
            for flags in (['-wC1'], ['-n2', '-C3'], ['-FC1'], ['-C2', '-n5']):
                args = [code, *flags, 'needle', *files]
                expected = self.invoke(*args)
                proc = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, expected.encode(), b''), args)
        # A Unicode word boundary or BOM in a later file must discard the
        # provisional first file before going through ripgrep.
        Path('accent').write_text('needleé\nKneedle\nneedle\n')
        Path('bom').write_text('\ufeffneedle\n')
        self.invoke('510', '-wC1', 'needle', 'input', 'accent')
        self.invoke('10', '-C1', 'needle', 'other', 'bom')

    def test_unicode_word_case_and_bom(self):
        Path('utf8').write_text('\ufeffk\nK\nak\nké\n')
        self.assertEqual(self.invoke('10', '-iw', 'k', 'utf8'), '1:k\n2:K\n')
        self.assertEqual(self.invoke('10', 'k', 'utf8'), '1:k\n3:ak\n4:ké\n')

    def test_large_literal_blocks_split_hits_windows_and_final_partial_lines(self):
        if not self.native:
            self.skipTest('requires native match')
        # Hits straddle 64 KiB boundaries. One falls just before a window's
        # trailing context, one after a long, unselected line.
        data = bytearray(b'header\n' + b'\n' * (17 * 65536 - 7 - 13))
        data += b'begin\nxy\nneedle\nneedle two\nend\n\n\n\n\n'
        data += b'x' * 180000 + b'\n'
        data += b'\n' * (22 * 65536 - len(data) - 8)
        data += b'needle\n\nbefore\nneedle\r\nafter\nneedleX\nneedle'
        Path('large').write_bytes(data)
        Path('extra').write_text('first\nneedle\nlast\n')
        for code in ('10', '510'):
            for opts in (['-wC2'], ['-C1', '-n1'], ['-iwC1', '-n3'], ['-C4', '-n4'],
                         ['-C0'], ['-C3', '-n7']):
                args = [code, *opts, 'needle', 'large']
                if '-C0' not in opts:
                    args.append('extra')
                expected = self.invoke(*args)
                proc = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, expected.encode(), b''), args)

    def test_case_insensitive_literals_verify_punctuation_and_repeated_prefixes(self):
        Path('log').write_bytes(b'{Foo} ' * 200 + b'[FOO]\n' + b'a' * 65536 + b'AbcdA\n' + b'{foo}\n[F[o]\n[Foo]')
        self.assertEqual(self.invoke('10', '-iFl', '[Foo]', 'log'), 'log:1,5\n')
        self.assertEqual(self.invoke('10', '-iFl', 'abcda', 'log'), 'log:2\n')
        self.assertEqual(self.invoke('10', '-iFtl', '-n1', '[foo]', 'log'), 'log:5\n+ -s 1\n')

    def test_preserves_undecodable_bytes_and_reports_partial_results(self):
        Path('input').write_bytes(b'\xfe\nneedle\n')
        run = self.invoke('510', '-C2', 'needle', 'input', standalone=False)
        self.assertEqual(os.fsencode(json.loads(run)['blocks'][0]['lines'][0]), b'\xfe')
        result = json.loads(self.invoke('510', '-C2', 'needle', 'input', 'missing', status=2, standalone=False))
        self.assertTrue(result['partial'])
        self.assertEqual(result['blocks'][0]['matches'], [2])

    def test_sparse_search_keeps_the_line_after_an_incomplete_block(self):
        if not self.native:
            self.skipTest('requires native match')
        for needle in ('q', 'aaaz', '森林', 'a' * 255 + 'z'):
            for offset in (0, 1, 31):
                start = 2 * 65536 - offset
                stub = b'aaaaa\n' * ((start - 24) // 6)
                text = stub + b'a' * (start - len(stub)) + needle.encode() + b'\nnext\n'
                Path('edge').write_bytes(text)
                with self.subTest(needle=needle, offset=offset):
                    args = ['510', '-C2', needle, 'edge']
                    expected = self.invoke(*args)
                    proc = subprocess.run([BINARY, *args], env=dict(os.environ, PATH=''), capture_output=True)
                    self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, expected.encode(), b''))
