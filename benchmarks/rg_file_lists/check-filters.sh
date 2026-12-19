#!/usr/bin/env bash
# check-filters.sh CHECKOUT_PARENT [--tokens] needs g, 21, rg, jq, Git and sha256sum or shasum.
# --tokens also uses tiktoken.
set -euo pipefail
export LC_ALL=C GIT_OPTIONAL_LOCKS=0
unset RIPGREP_CONFIG_PATH
base=$(cd "${1:?expected checkout parent}" && pwd -P)
here=$(cd "$(dirname "$0")" && pwd -P)
tmp=$(mktemp -d)
tmp=$(cd "$tmp" && pwd -P)
cleanup() {
    local file
    for file in "$tmp"/*; do
        if [[ -f "$file" ]]; then unlink "$file"; fi
    done
    rmdir "$tmp"
}
trap cleanup EXIT

check_digest() {
    local digest
    if command -v sha256sum >/dev/null; then
        digest=$(sha256sum <"$2")
    else
        digest=$(shasum -a 256 <"$2")
    fi
    jq -e --arg key "$1" --arg digest "${digest%% *}" \
        '.sha256[$key] == $digest' "$here/measurements.json" >/dev/null ||
        { echo "Changed $1" >&2; exit 1; }
}
check_digest filters.tsv "$here/filters.tsv"

for project in click packaging wheel; do
    pin=$(jq -er --arg p "$project" '.projects[$p][1]' "$here/measurements.json")
    cd "$base/$project"
    [[ $(git rev-parse HEAD) == "$pin" && -z $(git status --porcelain) ]] ||
        { echo "Expected clean $project at $pin" >&2; exit 1; }
done

i=0 calls=0 paths=0 rows=0
{
    read -r _
    while IFS=$'\t' read -r project dir syntax pattern n count lines _; do
        cd "$base/$project"
        i=$((i + 1))
        flags=()
        if [[ $syntax == ERE ]]; then flags=(-E); fi
        rg --files --sort path "$dir" >"$tmp/raw"
        g --paths --sort path "$dir" >"$tmp/packed"
        g --unpack <"$tmp/packed" | cmp "$tmp/raw" -
        grep "${flags[@]}" -- "$pattern" "$tmp/raw" >"$tmp/$i.rg"
        grep "${flags[@]}" -- "$pattern" "$tmp/packed" >"$tmp/$i.g"
        21 "$pattern" "$dir" >"$tmp/$i.21"
        # sort supplies a missing final newline.
        [[ $(wc -l <"$tmp/$i.21") -eq $count ]] ||
            { echo "Incomplete reply for query $i" >&2; exit 1; }
        sort "$tmp/$i.rg" >"$tmp/expected"
        sort "$tmp/$i.g" >"$tmp/grouped"
        sort "$tmp/$i.21" | diff -u "$tmp/expected" -
        [[ $(wc -l <"$tmp/expected") -eq $count && $(wc -l <"$tmp/grouped") -eq $lines ]]
        cat "$tmp/expected" "$tmp/grouped" >>"$tmp/paths"
        comm -12 "$tmp/expected" "$tmp/grouped" >"$tmp/common"
        [[ ! -s "$tmp/common" ]]
        calls=$((calls + n))
        paths=$((paths + n * count))
        rows=$((rows + n * lines))
    done
} <"$here/filters.tsv"
check_digest sorted_paths "$tmp/paths"

jq -e --argjson values "[$i,$calls,$paths,$rows]" \
    '[.unique_queries, (.weighted_totals | .repeats,.count,.grouped_rows)] == $values' "$here/measurements.json" >/dev/null
printf 'weighted calls=%d complete paths=%d grouped rows=%d full paths after grep on grouped output=0\n' "$calls" "$paths" "$rows"

if [[ ${2:-} == --tokens ]]; then
    cd "$here"
    python3 - "$tmp" <<'PY'
import csv, json, shlex, sys, tiktoken
from collections import Counter
from pathlib import Path
meta = json.loads(Path("measurements.json").read_text())
sums, sizes = Counter(), Counter()
for i, row in enumerate(csv.DictReader(open("filters.tsv"), delimiter="\t"), 1):
    d, p = row["directory"], shlex.quote(row["filter"])
    pipe = " | " + shlex.join(["grep", *meta["grep_flags"][row["grep"]], row["filter"]])
    cmds = {"rg": f"rg --files {d}{pipe}", "g": f"g --paths {d}{pipe}", "21": f"21 {p} {d}"}
    for tool, command in cmds.items():
        reply = Path(sys.argv[1], f"{i}.{tool}").read_bytes()
        sizes[tool] += int(row["repeats"]) * len(reply)
        for tag in ("o200k", "cl100k"):
            encode = tiktoken.get_encoding(tag + "_base").encode_ordinary
            for part, text in (("command", command), ("output", reply.decode())):
                key = f"{tool}_{part}_{tag}"
                value = len(encode(text))
                if value != int(row[key]):
                    sys.exit(f"row {i} {key} changed to {value}")
                sums[key] += int(row["repeats"]) * value
for key, value in sums.items():
    if value != meta["weighted_totals"][key]:
        sys.exit(f"total {key} changed to {value}")
if sizes != meta["weighted_output_bytes"]:
    sys.exit("stdout byte totals changed")
combined = {tag: {k: sums[f"{k}_command_{tag}"] + sums[f"{k}_output_{tag}"] for k in sizes}
            for tag in ("o200k", "cl100k")}
if combined != meta["weighted_combined_tokens"]:
    sys.exit("combined token totals changed")
print(json.dumps(combined, sort_keys=True))
PY
fi
