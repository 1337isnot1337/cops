"""Compile and execute an independent C++ consumer of the public interface."""
from pathlib import Path
import subprocess

import pytest


SOURCE = r'''
#include <yaml-cpp/yaml.h>
#include <cassert>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>
using namespace YAML;
int main() {
  auto a = Load("db: {port: 1, host: old}\nworkers: [a, b]\nkey: old");
  auto b = Load("db: {port: 2}\nworkers: [c]\nkey: null");
  auto x = Overlay(a, b);
  assert(x["key"].IsNull() && x["db"]["port"].as<int>() == 2);
  assert(x["db"]["host"].as<std::string>() == "old");
  assert(x["workers"].size() == 1);
  x["workers"][0] = "d";
  x["db"]["host"] = "new";
  assert(a["db"]["host"].as<std::string>() == "old");
  assert(b["workers"][0].as<std::string>() == "c");
  OverlayOptions options;
  assert(!options.append_sequences && !options.delete_nulls && !options.reject_type_changes);
  options.delete_nulls = options.append_sequences = true;
  auto y = Overlay(a, b, options);
  assert(!y["key"].IsDefined() && y["workers"].size() == 3);
  assert(y["workers"][2].as<std::string>() == "c");
  assert(Overlay(a, Load("null"), options).IsNull());
  auto c = Load("\"a/~b\": [null, {x: 1}]\nextra: {discard: null, keep: true}");
  auto result = OverlayLayers({a, b, c}, options);
  assert(result.value["extra"].size() == 1);
  const std::map<std::string, std::size_t> expected = {
    {"/db/host", 0}, {"/db/port", 1}, {"/workers/0", 0}, {"/workers/1", 0},
    {"/workers/2", 1}, {"/a~1~0b/0", 2}, {"/a~1~0b/1/x", 2}, {"/extra/keep", 2}};
  assert(result.sources == expected);
  auto removed = OverlayLayers({Load("{a: 1}"), Load("{a: null}")}, options);
  assert(removed.value.size() == 0 && removed.sources.size() == 1 && removed.sources.at("") == 1);
  auto replaced = OverlayLayers({a, Load("workers: off")});
  assert(replaced.sources.at("/workers") == 1 && replaced.sources.count("/workers/0") == 0);
  auto first = OverlayLayers({Load("skip: null\nkeep: ok")}, options);
  assert(first.value.size() == 1 && first.sources.at("/keep") == 0);
  auto expect = [](auto f, const std::string& path) {
    try { f(); }
    catch (const std::invalid_argument& err) {
      assert(std::string(err.what()).find(path) != std::string::npos); return;
    }
    assert(false);
  };
  expect([&] { OverlayLayers({}); }, "");
  expect([&] { Overlay(a, Load("? [x, y]\n: value")); }, "");
  expect([&] { Overlay(Load("nested: {d: 1, d: 2}"), b); }, "/nested/d");
  options.reject_type_changes = true;
  expect([&] { Overlay(a, Load("[1]"), options); }, "<root>");
  expect([&] { OverlayLayers({c, Load("\"a/~b\": true")}, options); }, "/a~1~0b");
  auto ok = Overlay(Load("k: 1"), Load("k: true"), options);
  assert(ok["k"].as<bool>());
  auto unchanged = Overlay(a, Node(NodeType::Undefined), options);
  assert(unchanged["db"]["port"].as<int>() == 1 && a["db"]["port"].as<int>() == 1);
}
'''


@pytest.mark.parametrize('standard', ['c++17', 'c++20'])
def test_consumer(tmp_path, standard):
    source = tmp_path / 'consumer.cpp'
    source.write_text(SOURCE)
    binary = tmp_path / 'consumer'
    args = ['c++', '-std=' + standard, '-Iinclude', str(source), '-o', str(binary)]
    args += ['/tmp/build/libyaml-cpp.a', '-pthread']
    subprocess.run(args, timeout=180, check=True)
    subprocess.run([str(binary)], timeout=15, check=True)
