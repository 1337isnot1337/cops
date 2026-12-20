"""Prepare the pinned parser wheels, keeping large grammars compressed."""
from contextlib import ExitStack
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile


def compact_debug(binding, scratch):
    """Leave loadable sections in place. Require byte-exact reversibility."""
    objcopy = shutil.which('objcopy')
    if not objcopy:
        return
    packed, restored = scratch / 'packed', scratch / 'restored'
    for option, src, dest in [('--compress-debug-sections=zstd', binding, packed),
                              ('--decompress-debug-sections', packed, restored)]:
        if subprocess.run([objcopy, option, src, dest], stderr=subprocess.DEVNULL).returncode:
            return
    if packed.stat().st_size < binding.stat().st_size and restored.read_bytes() == binding.read_bytes():
        packed.replace(binding)


def main():
    if (sys.platform != 'linux' or platform.machine() != 'x86_64'
            or sys.implementation.name != 'cpython' or sys.version_info[:2] != (3, 14)):
        raise SystemExit('The pinned parser wheels require CPython 3.14 on Linux x86-64')
    try:
        from compression import zstd
    except ImportError:
        raise SystemExit('The parser installer requires Python with zstd support') from None
    root = Path(__file__).resolve().parents[1]
    target = root / 'build/grammars'
    target.parent.mkdir(exist_ok=True)
    if target.is_symlink():
        raise SystemExit(f'Refusing to replace symlink {target}')
    param = zstd.CompressionParameter
    # A small decode window bounds temporary memory even for C#'s large table.
    options = {param.compression_level: 10, param.window_log: 17, param.checksum_flag: 1}
    with ExitStack() as cleanup:
        # Ctrl-C can arrive between mkdir and registration of its cleanup.
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
        try:
            temp = cleanup.enter_context(tempfile.TemporaryDirectory(dir=target.parent))
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        ready = Path(temp) / 'ready'
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--only-binary=:all:', '--no-compile', '--no-deps', '--require-hashes', '--target', ready,
                        '-r', root / 'requirements-parsers.txt'], check=True)
        for binding in ready.glob('tree_sitter*/_binding*.so'):
            if binding.name == '_binding.abi3.so' and binding.stat().st_size > 1024 * 1024:
                # Keep the package's license, query files and metadata alongside it.
                binding.with_suffix('.so.zst').write_bytes(zstd.compress(binding.read_bytes(), options=options))
                binding.unlink()
            else:
                compact_debug(binding, Path(temp))
        if not target.exists():
            ready.rename(target)
            return
        for entry in target.rglob('*'):
            other = ready / entry.relative_to(target)
            if '__pycache__' in entry.parts or other.exists():
                continue
            if entry.name == '_binding.abi3.so' and other.with_suffix('.so.zst').exists():
                continue
            raise SystemExit(f'Unexpected parser file, leaving installation unchanged: {entry}')
        # Atomically swap on the same filesystem. Failed installs leave all
        # active readers with the previous set, even across interruptions.
        subprocess.run(['mv', '--no-copy', '--exchange', '-T', ready, target], check=True)


if __name__ == '__main__':
    main()
