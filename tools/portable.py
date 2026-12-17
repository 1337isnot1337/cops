"""Build an offline COPS ZIP. Extract it and run python cops.py COMMAND."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
# Only the Python entry point and its dependencies. Local cops_*.py files
# may include private commands, so do not discover modules by globbing.
MODULES = (
    'cops.py', 'cops_brief.py', 'cops_codes.py', 'cops_frame.py',
    'cops_github.py', 'cops_github_reads.py', 'cops_index.py', 'cops_inspect.py',
    'cops_local_reads.py', 'cops_lookup.py', 'cops_mail.py', 'cops_pytest.py',
    'cops_reads.py', 'cops_remote.py', 'cops_review.py', 'cops_sections.py',
    'cops_source.py', 'cops_symbol.py', 'cops_tables.py', 'cops_trees.py',
)


def build_archive(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as work:
        archive = Path(work) / 'cops.zip'
        with ZipFile(archive, 'w') as bundle:
            for name in MODULES:
                source = ROOT / name
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f'expected a regular file: {source}')
                # ZipInfo defaults to 1980-01-01. Fix the host and mode too.
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                bundle.writestr(info, source.read_bytes(), ZIP_DEFLATED, compresslevel=9)
        archive.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='destination ZIP file')
    args = parser.parse_args()
    if args.output.suffix.lower() != '.zip':
        parser.error('output must end in .zip')
    try:
        build_archive(args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
