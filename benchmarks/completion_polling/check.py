"""Check the published panel, horizon, and provider token arithmetic."""
import json
from pathlib import Path


def verify(data):
    for panel in ("development", "holdout"):
        for row in data[panel].values():
            assert sum(row["launch"].values()) == row["adjacent_pairs"]
            assert sum(row["task_families"].values()) == row["confirmed_noninteractive_without_concurrency"]
            assert row["confirmed_noninteractive_without_concurrency"] <= row["launch"].get("noninteractive", 0)
            for window in row["horizons"].values():
                assert window["disjoint_silent_completion_or_still_running"] <= (
                    window["strict_empty_completion"] + window["disjoint_silent_still_running"]
                )
                for name in ("actual_second_receipt_usage_strict_completion", "actual_second_receipt_usage_disjoint_silent"):
                    usage = window[name]
                    assert usage["input_tokens"] == usage["cached_input_tokens"] + usage["uncached_input_tokens"]
                    assert usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"]

    panels = list(data["holdout"].values())
    total = data["holdout_totals"]
    for name in ("sessions", "provider_responses", "adjacent_pairs"):
        assert total[name] == sum(row[name] for row in panels)
    assert total["test_build_job_pairs"] == sum(row["task_families"]["known_build_test_job"] for row in panels)
    assert total["test_build_job_sessions"] == sum(row["confirmed_task_sessions"] for row in panels)
    assert total["test_build_job_pairs"] <= total["distinct_responses_in_test_build_job_pairs"] <= 2 * total["test_build_job_pairs"]
    horizons = [
        ("ten_second_silent_completions", "10", "strict_empty_completion"),
        ("thirty_second_silent_completions", "30", "strict_empty_completion"),
        ("thirty_second_disjoint_silent_intermediate", "30", "disjoint_silent_still_running"),
        ("thirty_second_completions_with_new_output", "30", "timed_completion_with_second_output"),
    ]
    for name, seconds, count in horizons:
        assert total[name] == sum(row["horizons"][seconds][count] for row in panels)
    for name, value in total["thirty_second_actual_second_receipts"].items():
        assert value == sum(row["horizons"]["30"]["actual_second_receipt_usage_disjoint_silent"][name] for row in panels)


if __name__ == "__main__":
    verify(json.loads(Path(__file__).with_name("results.json").read_text()))
    print("Polling counts and provider token totals verified.")
