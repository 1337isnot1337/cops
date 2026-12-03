import tempfile
import unittest
from pathlib import Path

from preflight import SPEC
from budget import ReceiptLimit, ReceiptMeter


class Limits(unittest.TestCase):
    def test_duplicates_foreign_threads_durable_crossing_and_two_stop_conditions(self):
        for tokens, count in [(100, 90), (10_000, 2)]:
            with tempfile.TemporaryDirectory() as td:
                meter = ReceiptMeter({"max_observed_tokens": tokens, "max_observed_responses": count},
                                     Path(td), "active")
                def receipt(thread, value):
                    return {"method":"thread/tokenUsage/updated","params":{"threadId":thread, "turnId":"turn",
                            "tokenUsage":{"total":{"inputTokens":value,"outputTokens":5}}}}
                meter.observe(receipt("other",100))
                meter.observe(receipt("active", 40))
                meter.observe(receipt("active", 40))
                self.assertEqual(meter.count, 1)
                with self.assertRaises(ReceiptLimit):
                    meter.observe(receipt("active",95))
                self.assertTrue((Path(td)/"budget.json").exists())


if __name__ == "__main__":
    unittest.main()
