import json
import tempfile
import unittest
from pathlib import Path

from trajectory import request_replay


class RequestChronology(unittest.TestCase):
    def test_retention_guidance_compaction_and_order(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            observe = {}
            for variant in range(3):
                session = f"00000000-0000-0000-0000-{variant:012}"
                stamp = "2026-01-02T00:00:00Z"
                events = [("session_meta", {"id": session, "source": "cli", "timestamp": stamp}),
                          ("event_msg", {"type": "task_started"})]
                for i in range(8):
                    key = f"{variant}-{i}"
                    if i < 3:
                        observe[key] = (2, 9, 5000 if i == 0 else 99)
                        events.append(("response_item", {"type": "custom_tool_call", "call_id": key}))
                    usage = ("token_usage_record", {"response_id": str(i), "thread_id": session, "usage": {}})
                    events.append(usage)
                    if i < 3:
                        events.append(("response_item", {"type": "custom_tool_call_output", "call_id": key}))
                    if variant == 1 and i == 0:
                        events[-1], events[-2] = events[-2], events[-1]
                if variant == 2:
                    events.append(("compacted", {}))
                events.append(("event_msg", {"type": "task_complete"}))
                rows = [{"type": kind, "payload": body, "timestamp": stamp} for kind, body in events]
                rows.append({"type": "compacted", "payload": {}, "timestamp": "2026-01-04T00:00:00Z"})
                (root / (session + ".jsonl")).write_text("".join(json.dumps(row) + "\n" for row in rows))
            summary = request_replay([root], "2026-01-01", "2026-01-03", observe, 4)
            self.assertEqual(summary["classification"], {"enrolled": 1, "compacted": 1, "ambiguous_request_join": 1})
            scenarios = summary["scenarios"]
            self.assertEqual(scenarios["all_later"]["net"], (7 + 6 + 5) * (9 - 2) - 6 - 8 * 4)
            self.assertEqual(scenarios["first_next_only"]["net"], 3 * (9 - 2) - 6 - 8 * 4)
            self.assertEqual(scenarios["all_later_small_receipts_only"]["net"], scenarios["all_later"]["net"] - 7 * 9)


if __name__ == "__main__":
    unittest.main()
