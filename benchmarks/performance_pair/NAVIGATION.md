# What a shorter source read saves

We ran the same 532 COPS commands on two builds. The commands and replies
cost **176,818 tokens before and 170,067 after**, a 3.8% reduction. Of the
532 replies, 308 got shorter and 224 stayed the same size. We expanded the
new labels to check each old text page and compared the corresponding JSON
commands byte for byte, including empty results. Exit codes matched.

| Command | Calls | Before | After | Shorter |
| --- | ---: | ---: | ---: | ---: |
| `10 -F` | 84 | 24,861 | 24,444 | 19 |
| `10 -FC2` | 84 | 60,527 | 58,499 | 78 |
| `28` | 306 | 75,177 | 71,523 | 174 |
| `29 -s` | 29 | 5,599 | 5,163 | 13 |
| `29 -sC2` | 29 | 10,654 | 10,438 | 24 |

We used the seven source trees and search terms pinned in the existing replay.
We kept the default page sizes, with 12 terms per tree. The outlines cover
every Python file under `src` and `tests` in COPS, Click, wheel, python-dotenv
and packaging. For each test suite we counted calls by their final name,
kept names also declared in the suite and queried up to eight of the most
frequent. Ties go in alphabetical order. These are lexical lookups. Different
methods can share a name.

## Finding fixtures in one call

In wheel, `28 -x @fixture tests/cli/test_tags.py` shows the eight lines of
the `wheelpath` fixture and ten test signatures. This is useful when adding
a test that needs the same setup. Read individual tests with `27` when
their assertions matter.

Across all 12 modules that defined fixtures in the Python test trees, the
selector found 26 fixtures. We used `-n500` throughout to fit every declaration
on one result page. The outlines and bodies matched the old name-based JSON.

| Information available to the caller | Calls | Tokens |
| --- | ---: | ---: |
| Find names with `10 -FSl @pytest.fixture FILE`, then `28 -n500 -x NAMES FILE` on the old build | 25 | 7,453 |
| Already know the names and run the second command alone on the old build | 13 | 7,072 |
| Run `28 -n500 -x @fixture FILE` on the new build | 13 | 6,752 |
| Read all source with `cat FILE` | 12 | 35,150 |

The selector saved **9.4%** against discovery followed by expansion.
Compared with knowing the names, seven calls shrank, four tied and one
grew by a token. One outline exceeded the display limit on both builds.
The token counts include its preview, the command to read the rest and
the remaining bytes. Each outline strategy includes that one extra call.

The outline omits imports, module statements and unselected bodies. Asking
for every full file afterward would cost **41,902 tokens** including the
outlines, 19.2% more than reading all the files up front.

## Numbered searches and diagnostics

For each project and term we selected the file with the most matching
lines, breaking ties by the lexicographically last path. Six terms had
no match. On the other 78, `g -n -F TERM FILE` fell from **232,149 to
209,320 tokens** (9.8%). Forty-five searches shrank and 33 tied. The
selection step sets up the benchmark and is excluded from both costs.
This sample favors files with many matches.

| Input | Before | After |
| --- | ---: | ---: |
| GCC, 80 includes of a header with a long warning | 1,234 | 1,076 |
| GCC, same setup with a short warning | 1,225 | 1,067 |
| 500 identical progress lines | 73 | 19 |
| 500 distinct progress lines | 2,503 | 2,503 |

These four rows include `g --blocks` and the packed stdout. For searches
and diagnostics, the new decoder restored the original bytes from both
builds. Token counts exclude these verification calls. Keep a matching
decoder if you save packed output. Older decoders may reject new frames.

We also ran `10 -n80 warning build.log` on three synthetic logs. Eighty
identical warnings fell from 1,527 tokens to 28. With an unrelated line
between warnings the same hits took 184 tokens because all 80 locations
had to be listed. Eighty distinct warnings cost 1,607 tokens on both builds.

## Reproduction

We used Linux x86-64, Python 3.14.10, GCC 16.2.1, ripgrep 16.0.0 and
`o200k_base` from tiktoken 0.14.0. A token count includes the shell command
and its reply. The continuation calculation replaces the generated
artifact path with `FILE`. These offline replays measure text size. They
do not measure task success, follow-up requests, cache use or billing.

Use a full COPS clone containing these scripts and the revisions below.
Set `REPO` to its absolute path and `OUT` to a new empty directory.
Install tiktoken and the native dependencies listed in
<https://github.com/1337isnot1337/cops/blob/main/Makefile>.

Set `FIXTURES` to the directory of the other six Git repositories. The
scripts read snapshots without importing the projects. The repository
names and pinned revisions are in
<https://github.com/1337isnot1337/cops/blob/main/benchmarks/performance_pair/TOKENS.md#repeat-the-runs>.

```bash
set -eu -o pipefail
export CFLAGS=-O0
before=2fee8cafbb5874888ffd89f2cd305fdfa147b2c1
after=fd9174e9dc377a42e579697f08bcca2475015585
for rev in "$before" "$after"; do
    mkdir "$OUT/$rev"
    git -C "$REPO" archive "$rev" | tar -x -C "$OUT/$rev"
    make -C "$OUT/$rev" -j1 build/cops build/cops-context
done
scripts="$REPO/benchmarks/performance_pair"
python "$scripts/navigation.py" "$OUT/$before" "$OUT/$after" --repo "$REPO" \
    --fixtures "$FIXTURES" --rows "$OUT/navigation.jsonl"
python "$scripts/tokens.py" "$OUT/$before" "$OUT/$after" --repo "$REPO" \
    --fixtures "$FIXTURES" --single --rows "$OUT/search.jsonl"
```
