# jq -es --slurpfile study search-rules.json -f check-rules.jq sessions.jsonl
def check($ok; $msg): if $ok then . else error($msg) end;
def sums:
  {sessions:length, answers:map(.passed)|add, fields:map(.correct)|add,
   input:map(.input)|add, cached:map(.cached)|add, output:map(.output)|add,
   total:map(.total)|add, excluding:map(.excluding)|add,
   first_input:map(.first_input)|add, first_cached:map(.first_cached)|add,
   after_first:map(.total-.first_input-.first_output)|add,
   excluding_after_first:map(.excluding-.first_input-.first_output+.first_cached)|add,
   seconds:map(.seconds)|add, calls:map(.shell_calls)|add, grep_pipes:map(.piped_matcher)|add,
   g:map(.dispatch_g)|add, g_nonzero:map(.nonzero_g)|add, files:map(.dispatch_21)|add,
   files_nonzero:map(.nonzero_21)|add, other:map(.dispatch_other)|add,
   other_nonzero:map(.nonzero_other)|add, successful_shell_calls:map(.successful_shell_calls)|add};
def by_rule: group_by(.rule) | map({key:.[0].rule,value:sums}) | from_entries;
def valid:
  (keys == (["project","ordinal","rule","passed","correct","clean","input","cached","output","total",
    "excluding","first_input","first_cached","first_output","seconds","tool_calls","shell_calls",
    "successful_shell_calls","dispatches","dispatch_21","nonzero_21","dispatch_g","nonzero_g",
    "dispatch_other","nonzero_other","piped_matcher"]|sort)) and
  (.seconds|type == "number" and isfinite and .>=0) and
  .cached <= .input and .input+.output == .total and .total-.cached == .excluding and
  .first_cached <= .first_input and .first_cached <= .cached and .first_output <= .output and
  .first_input-.first_cached <= .input-.cached and
  .successful_shell_calls <= .shell_calls and .shell_calls <= .tool_calls and
  .nonzero_g <= .dispatch_g and .nonzero_21 <= .dispatch_21 and
  .nonzero_other <= .dispatch_other and .piped_matcher <= .dispatch_g and
  .dispatch_g+.dispatch_21+.dispatch_other == .dispatches and
  .passed == 1 and .clean == 1 and .correct == 6 and
  (del(.project,.rule,.seconds) | all(.[]; type=="number" and isfinite and .>=0 and .==floor));
$study[0] as $plan
| check(length == 36 and map([.project,.ordinal,.rule]) == $plan.schedule; "unexpected session order")
| check((map(.project)|unique) == ($plan.tasks|keys) and
        (($plan.inventory + $plan.matching)|sort) == ($plan.tasks|keys) and
        all($plan.tasks[]; (.answer|length)==6); "inconsistent tasks")
| check(all(.[]; valid); "inconsistent counters or failed check")
| check(all(group_by(.project)[];
    map(.ordinal) == [1,2,3,4,5,6] and (.[0:3]|map(.rule)|sort) == ($plan.rules|keys)
    and (.[3:]|map(.rule)) == (.[0:3]|map(.rule)|reverse)); "incomplete crossover")
| {pooled:by_rule,
   matching:(map(select(.project as $p | $plan.matching|index($p))) | by_rule),
   inventory:(map(select(.project as $p | $plan.inventory|index($p))) | by_rule),
   projects:(group_by(.project) | map({key:.[0].project,value:by_rule})|from_entries),
   first:(map(select(.ordinal<=3))|by_rule), reversed:(map(select(.ordinal>3))|by_rule),
   without_click:(map(select(.project!="click"))|by_rule),
   filter_deltas:(group_by(.project,.ordinal>3) | map(
     (map(select(.rule=="filter"))[0].total) - (map(select(.rule=="usual"))[0].total)))}
