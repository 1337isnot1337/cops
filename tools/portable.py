"""Build an offline COPS ZIP. Extract it and run python cops.py COMMAND."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
# Only the public entry points and their dependencies. Local cops_*.py files
# may include private commands, so do not discover modules by globbing.
MODULES = (
    'cops.py', 'src/cops_batch.py', 'src/cops_brief.py', 'src/cops_codes.py', 'src/cops_core.py', 'src/cops_frame.py',
    'src/cops_github.py', 'src/cops_github_reads.py', 'src/cops_index.py', 'src/cops_inspect.py',
    'src/cops_local_reads.py', 'src/cops_lookup.py', 'src/cops_mail.py', 'src/cops_pytest.py',
    'src/cops_relevance.py',
    'src/cops_reads.py', 'src/cops_remote.py', 'src/cops_review.py', 'src/cops_sections.py',
    'src/cops_source.py', 'src/cops_symbol.py', 'src/cops_tables.py', 'src/cops_tokens.py', 'src/cops_trees.py',
    'src/cops_verify.py',
    'tools/checked_task.py', 'tools/checked_patch.py', 'tools/codex_reply.py', 'tools/read_batch.py',
)


def public_files(directory):
    # Generate from exactly the sources we ship, isolated from local modules
    # and any stale worker index. The generator itself stays out of the ZIP.
    generator = 'native/worker_index.py'
    files = {}
    for name in (*MODULES, 'LICENSE.md', 'NOTICE', generator,
                 'native/install_parsers.py', 'requirements-parsers.txt'):
        source = ROOT / name
        if not source.is_file() or source.resolve() != source:
            raise ValueError(f'expected a regular file: {source}')
        target = directory / name
        target.parent.mkdir(exist_ok=True)
        files[name] = source.read_bytes()
        target.write_bytes(files[name])
    del files[generator]
    # The generator prints sorted, compact JSON. Normalize the final LF on Windows.
    index = subprocess.check_output([sys.executable, '-IBS', generator], cwd=directory,
                                    text=True, encoding='utf-8')
    files['build/worker-index.json'] = index.encode('utf-8')
    return files


def build_archive(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as work:
        files = public_files(Path(work))
        archive = Path(work) / 'cops.zip'
        with ZipFile(archive, 'w') as bundle:
            for name in sorted(files):
                # ZipInfo defaults to 1980-01-01. Fix the host and mode too.
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                bundle.writestr(info, files[name], ZIP_DEFLATED, compresslevel=9)
        archive.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='destination ZIP file')
    args = parser.parse_args()
    if args.output.suffix.lower() != '.zip':
        parser.error('output must end in .zip')
    try:
        build_archive(args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
