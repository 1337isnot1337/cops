"""Compile and execute an independent C++ consumer of the public interface."""
from pathlib import Path
import subprocess

import pytest


SOURCE = r'''
#include <fmt/bytes.h>
#include <cassert>
#include <cstdint>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <string>
int main() {
  using fmt::file_size;
  using fmt::transfer_rate;
  using fmt::format;
  constexpr auto max = std::numeric_limits<std::uint64_t>::max();
  assert(format("{}", file_size(0)) == "0 B");
  assert(format("{}", file_size(1023)) == "1023 B");
  assert(format("{}", file_size(1536)) == "1.5 KiB");
  assert(format("{}", file_size(max)) == "16.0 EiB");
  assert(format("{:s}", file_size(1000)) == "1.0 kB");
  assert(format("{:.2s}", file_size(2500000)) == "2.50 MB");
  assert(format("{:.2}", file_size(9)) == "9.00 B");
  assert(format("{:b}", file_size(max)) == "18446744073709551615 B");
  assert(format("{:.6i}", file_size(1025)) == "1.000977 KiB");
  assert(format("{:8}", file_size(9)) == "     9 B");
  assert(format("{:*^8}", file_size(9)) == "**9 B***");
  assert(format("{:.<10.1i}", file_size(1536)) == "1.5 KiB...");
  std::string out;
  fmt::format_to(std::back_inserter(out), "{:>9s}|{:.0i}", file_size(2100), file_size(2560));
  assert(out == "   2.1 kB|2 KiB");
  assert(format("{}", file_size(1048575)) == "1.0 MiB");
  assert(format("{:.0s}", file_size(999500)) == "1 MB");
  assert(format("{:.0i}", file_size(3584)) == "4 KiB");
  assert(format("{}", transfer_rate(1536, 500)) == "3.0 KiB/s");
  assert(format("{:.3b}", transfer_rate(1, 3000)) == "0.333 B/s");
  assert(format("{:_>10.1s}", transfer_rate(2500, 2000)) == "__1.2 kB/s");
  assert(format("{}", transfer_rate(max, 1000)) == "16.0 EiB/s");
  assert(format("{}", transfer_rate(max, max)) == "1000 B/s");
  bool caught = false;
  try { (void)format("{}", transfer_rate(5, 0)); }
  catch (const std::invalid_argument&) { caught = true; }
  assert(caught);
  for (auto spec : {"{:.7s}", "{:.}", "{:x}", "{:i?}", "{:+5}", "{:.2.2}", "{:{}}"}) {
    bool invalid = false;
    try { (void)format(fmt::runtime(spec), file_size(50), 5); }
    catch (const fmt::format_error&) { invalid = true; }
    assert(invalid);
  }
}
'''


@pytest.mark.parametrize('standard', ['c++17', 'c++20'])
def test_consumer(tmp_path, standard):
    source = tmp_path / 'consumer.cpp'
    source.write_text(SOURCE)
    binary = tmp_path / 'consumer'
    args = ['c++', '-std=' + standard, '-Iinclude', str(source), '-o', str(binary)]
    if standard == 'c++17':
        args += ['src/format.cc']
    else:
        args.append('-DFMT_HEADER_ONLY')
    subprocess.run(args, timeout=180, check=True)
    subprocess.run([str(binary)], timeout=15, check=True)
