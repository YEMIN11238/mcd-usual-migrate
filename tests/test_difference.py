"""Cross-store decisions replayed from reviewed official replies, without network."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.util.spec_from_file_location("migrate", ROOT / "scripts/migrate.py")
m = importlib.util.module_from_spec(loader)
loader.loader.exec_module(m)
FIXTURE = ROOT / "examples/replay-difference-20261020.json"


class DifferenceTests(unittest.TestCase):
    def replay(self, kind):
        client = m.ReplayClient(FIXTURE)
        stores = client.call("query-nearby-stores", {"beType": 1, "searchType": 2, "city": "上海", "keyword": "南京东路"})["data"]
        stores = [next(s for s in stores if s["storeCode"] == code) for code in ["1450104", "1450056"]]
        spec = m.load_json(ROOT / ("examples/meal-difference-" + kind + ".json"))
        return m.compare(client, spec, stores)

    def test_required_side_stops_second_store_without_quote(self):
        report = self.replay("strict")
        self.assertEqual(report["quote_attempts"], 1)
        self.assertEqual([(p["store_code"], p["price_fen"], p["changes"]) for p in report["plans"]], [("1450104", 3700, [])])
        blocked = report["stores"][1]
        self.assertEqual(blocked["candidate_count"], 0)
        self.assertEqual(blocked["quoted_count"], 0)
        self.assertTrue(blocked["issues"])

    def test_explicit_side_permission_unlocks_second_store(self):
        report = self.replay("flexible")
        self.assertEqual(report["quote_attempts"], 3)
        self.assertEqual([p["price_fen"] for p in report["plans"]], [3700, 3600, 3700])
        changed = report["plans"][1]
        self.assertEqual(changed["store_code"], "1450056")
        self.assertEqual(changed["changes"], ["小食：马来咖喱风味薄皮肉骨鸡3块 → 大薯条"])
        self.assertIn("移除烤味酱", changed["components"][0]["applied_modifications"])
        self.assertIn("选择去冰", changed["components"][2]["applied_modifications"])

    def test_difference_exists_in_both_recorded_detail_rounds(self):
        fixture = m.load_json(FIXTURE)
        for call in fixture["calls"]:
            if call["tool"] != "query-meal-detail":
                continue
            names = [c["name"] for r in call["response"]["data"]["rounds"] for c in r["choices"]]
            self.assertEqual("马来咖喱风味薄皮肉骨鸡3块" in names, call["arguments"]["storeCode"] == "1450104")

    def test_each_published_quote_has_exact_request_response_evidence(self):
        quotes = [c for c in m.load_json(FIXTURE)["calls"] if c["tool"] == "calculate-price"]
        self.assertEqual(len(quotes), 4)
        for kind in ["strict", "flexible"]:
            report = m.load_json(ROOT / ("examples/difference-" + kind + "-20261020.json"))
            self.assertEqual(report["mode"], "recorded")
            for plan in report["plans"]:
                match = [c for c in quotes if c["arguments"] == plan["quote_request"] and c["response"]["traceId"] == plan["trace_id"]]
                self.assertEqual(len(match), 1)
                self.assertTrue(match[0]["response"]["success"])
                self.assertEqual(match[0]["response"]["data"]["price"], plan["price_fen"])
                self.assertEqual(match[0]["response"]["datetime"], plan["quoted_at"])


if __name__ == "__main__":
    unittest.main()
