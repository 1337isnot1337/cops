# jq -ef check.jq measurements.json
def require($ok; $message): if $ok then . else error($message) end;

def totals:
  . as $rows
  | reduce ["stock", "last1", "last5", "last10", "last20", "reporter"][] as $view
      ({}; .[$view] = {
        bytes: ($rows | map(.output[$view][0]) | add),
        output_tokens: ($rows | map(.output[$view][1]) | add),
        exact_ids: ($rows | map(.output[$view][3]) | add),
        locations: ($rows | map(.output[$view][4]) | add)
      })
  | . + {counts: (["passed","failed","skipped","xfailed","warnings"] |
                  map(. as $key | $rows | map(.counts[$key] // 0) | add)),
         command_and_output: (
      ["stock", "reporter"] | map(. as $view |
        [0,1] | map(. as $i | $rows | map(.command_tokens[$i] + .output[$view][$i+1]) | add))
    )};

require((map([.project, .selection]) | sort) ==
        [["click","packaging","wheel"][] as $p | ["changed","clean","full"][] | [$p, .]];
        "expected one pair per project and selection")
| require(all(.[];
    .status == (if .selection == "changed" then 1 else 0 end) and
    (.output | keys) == ["last1","last10","last20","last5","reporter","stock"] and
    (.command_tokens | length == 2 and all(.[]; type == "number" and . > 0)) and
    all(.output[]; length == 5 and all(.[]; type == "number" and . >= 0)) and
    .output.stock[3] == (.counts.failed // 0) and
    .output.stock[4] == .output.reporter[4]
  ); "invalid counts, failure IDs or source locations")
| require(all(.[]; (.sha256 | keys) == ["reporter","stock"] and
                  all(.sha256[]; test("^[0-9a-f]{64}$")));
          "missing capture digest")
| require(all(group_by(.project)[];
              ([.[] | select(.selection != "full") | .command] | unique | length) == 1);
          "single-file commands differ")
| require(([.[] | select(.project == "packaging" and .selection == "full")][0].output.stock[0]) == 33071;
          "Packaging byte count changed")
| group_by(.selection)
| map({key: .[0].selection, value: totals}) | from_entries
| require(.full.counts == [27681,0,21,1,6] and .clean.counts == [216,0,0,0,0] and
          .changed.counts == [207,9,0,0,0]; "test counts changed")
| require([.full | .stock.bytes, .last1.bytes, .reporter.bytes] == [34094,98,99];
          "passing output sizes changed")
| require(.full.command_and_output == [[3626,3605],[84,80]] and
          .clean.command_and_output == [[103,100],[57,54]] and
          .changed.command_and_output == [[2500,2477],[557,551]];
          "command and output counts changed")
| require([.changed | .stock, .last1, .last5, .last10, .last20, .reporter |
           [.bytes, .output_tokens, .exact_ids, .locations]] ==
          [[9980,2452,9,6], [88,39,0,0], [1042,274,8,0], [2100,560,9,2], [3213,823,9,3], [1612,509,8,6]];
          "failure comparison changed")
