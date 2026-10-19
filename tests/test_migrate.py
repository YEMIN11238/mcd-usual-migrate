import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
module = importlib.util.spec_from_file_location("migrate", ROOT / "scripts/migrate.py")
m = importlib.util.module_from_spec(module)
module.loader.exec_module(m)


def choice(code, name, values=None):
    item = {"code": code, "name": name, "maxQuantity": -1, "supportModify": bool(values)}
    if values:
        item["modification"] = {"items": values}
    return item


def detail():
    # Synthetic contract fixture, deliberately different keys from live examples.
    sauce = [{"minValues": 0, "maxValues": 2, "values": [
        {"code": "s", "name": "烤味酱", "selectedQuantity": 1, "selectedKey": "s-on", "unselectedKey": "s-off"},
        {"code": "l", "name": "生菜", "selectedQuantity": 1, "selectedKey": "l-on", "unselectedKey": "l-off"}]}]
    ice = [{"minValues": 1, "maxValues": 1, "values": [
        {"code": "ice", "name": "标准", "selectedQuantity": 1, "selectedKey": "standard"},
        {"code": "ice", "name": "去冰", "selectedQuantity": 0, "selectedKey": "none"}]}]
    return {"code": "combo", "name": "板烧鸡腿堡三件套", "rounds": [
        {"id": 9, "name": "主食", "quantity": 1, "minQuantity": 1, "maxQuantity": 1, "choices": [choice("burger", "板烧鸡腿堡", sauce)]},
        {"id": 8, "name": "小食", "quantity": 1, "minQuantity": 1, "maxQuantity": 1, "choices": [choice("large", "大薯条"), choice("medium", "中薯条")]},
        {"id": 7, "name": "饮料", "quantity": 1, "minQuantity": 1, "maxQuantity": 1, "choices": [choice("zero", "无糖可口可乐中杯", ice)]}]}


class FakeClient:
    mode = "live"

    def __init__(self, prices=None, hard_missing=False, failed=None):
        self.calls = []
        self.prices = prices or {"A": 3700, "B": 3600, "C": 3800}
        self.hard_missing, self.failed = hard_missing, failed

    def call(self, tool, args):
        if tool not in m.ALLOWED:
            raise m.PlanError("rejected")
        self.calls.append((tool, copy.deepcopy(args)))
        if tool == "query-meals":
            if args["storeCode"] == self.failed:
                raise m.PlanError("synthetic network failure")
            data = {"categories": [{"meals": [{"code": "combo"}]}], "meals": {"combo": {"name": "板烧鸡腿堡三件套"}}}
        elif tool == "query-meal-detail":
            data = detail()
            if self.hard_missing:
                data["rounds"][2]["choices"][0].pop("modification")
        elif tool == "calculate-price":
            extra = 0 if args["items"][0]["roundList"][1]["comboItemList"][0]["code"] == "large" else -150
            data = {"price": self.prices[args["storeCode"]] + extra, "productList": [{"productCode": "combo", "quantity": 1}]}
        else:
            raise AssertionError(tool)
        return {"success": True, "data": data, "datetime": "2026-10-18 12:00:00", "traceId": "synthetic-test"}


class MigrateTests(unittest.TestCase):
    def setUp(self):
        self.spec = m.load_json(ROOT / "examples/meal.json")
        self.stores = [{"storeCode": "A"}, {"storeCode": "B"}]

    def test_current_keys_and_full_toggle_group(self):
        variants, truncated = m.payload_variants(detail(), self.spec)
        values = variants[0]["item"]["roundList"][0]["comboItemList"][0]["modification"]["values"]
        self.assertEqual({x["code"]: x["key"] for x in values}, {"s": "s-off", "l": "l-on"})
        self.assertFalse(truncated)

    def test_single_choice_only_sends_no_ice(self):
        variants, _ = m.payload_variants(detail(), self.spec)
        values = variants[0]["item"]["roundList"][2]["comboItemList"][0]["modification"]["values"]
        self.assertEqual(values, [{"code": "ice", "key": "none", "quantity": 1}])

    def test_required_missing_never_quoted(self):
        client = FakeClient(hard_missing=True)
        report = m.compare(client, self.spec, self.stores)
        self.assertEqual(report["plans"], [])
        self.assertFalse(any(t == "calculate-price" for t, _ in client.calls))

    def test_only_explicit_alternatives(self):
        variants, _ = m.payload_variants(detail(), self.spec)
        self.assertEqual(len(variants), 2)
        no_alt = copy.deepcopy(self.spec)
        no_alt["components"][1].pop("alternatives")
        variants, _ = m.payload_variants(detail(), no_alt)
        self.assertEqual(len(variants), 1)
        self.assertFalse(variants[0]["changes"])

    def test_optional_missing_is_visible_change(self):
        d = detail()
        d["rounds"][2]["choices"][0].pop("modification")
        self.spec["components"][2]["modifications"][0]["required"] = False
        variants, _ = m.payload_variants(d, self.spec)
        self.assertTrue(any("去冰" in x for x in variants[0]["changes"]))

    def test_conflicting_ice_rules_rejected(self):
        rules = [{"action": "set", "target": x, "required": True} for x in ["标准", "去冰"]]
        with self.assertRaises(m.PlanError):
            m.compile_modification(detail()["rounds"][2]["choices"][0], rules)

    def test_hard_components_cannot_have_alternatives(self):
        self.spec["components"][0]["alternatives"] = ["其他汉堡"]
        with self.assertRaises(m.PlanError):
            m.validate_spec(self.spec)

    def test_ranking_preserves_meal_before_saving_money(self):
        report = m.compare(FakeClient(), self.spec, self.stores)
        self.assertEqual([p["store_code"] for p in report["plans"][:2]], ["B", "A"])
        self.assertTrue(all(not p["changes"] for p in report["plans"][:2]))
        self.assertGreater(report["plans"][1]["price_fen"], report["plans"][2]["price_fen"])

    def test_budget_failure_not_presented_as_valid(self):
        self.spec["budget_yuan"] = "1.00"
        report = m.compare(FakeClient(), self.spec, self.stores)
        self.assertEqual(report["valid_plan_count"], 0)
        self.assertTrue(all(not p["within_budget"] for p in report["plans"]))

    def test_failed_store_does_not_hide_other_store(self):
        report = m.compare(FakeClient(failed="A"), self.spec, self.stores)
        self.assertEqual({p["store_code"] for p in report["plans"]}, {"B"})
        self.assertTrue(report["stores"][0]["issues"])

    def test_quote_limit_fair_to_stores(self):
        stores = self.stores + [{"storeCode": "C"}]
        report = m.compare(FakeClient(), self.spec, stores, max_quotes=3)
        self.assertEqual(report["quote_attempts"], 3)
        self.assertEqual({p["store_code"] for p in report["plans"]}, {"A", "B", "C"})
        self.assertTrue(all(s["search_truncated"] for s in report["stores"]))

    def test_closed_store_not_queried_without_reservation(self):
        client = FakeClient()
        report = m.compare(client, self.spec, [{"storeCode": "A", "businessStatus": False}])
        self.assertFalse(client.calls)
        self.assertTrue(report["stores"][0]["issues"])

    def test_all_write_tools_rejected_before_network(self):
        client = m.LiveClient.__new__(m.LiveClient)
        client.sequence, client.headers = 0, {}
        with patch("urllib.request.Request") as network:
            for tool in ["create-order", "cancel-order", "auto-bind-coupons", "mall-create-order", "draw-lottery", "delivery-create-address", "party-order-create"]:
                with self.assertRaises(m.PlanError):
                    client.call(tool, {})
                with self.assertRaises(m.PlanError):
                    client.rpc("tools/call", {"name": tool, "arguments": {}})
            network.assert_not_called()

    def test_replay_exact_request_only_and_write_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.json"
            m.write_json(path, {"captured_at": "test", "calls": [{"tool": "query-meals", "arguments": {"storeCode": "A"}, "response": {"success": True}}]})
            client = m.ReplayClient(path)
            self.assertTrue(client.call("query-meals", {"storeCode": "A"})["success"])
            for tool, args in [("query-meals", {"storeCode": "B"}), ("create-order", {})]:
                with self.assertRaises(m.PlanError):
                    client.call(tool, args)

    def test_atomic_private_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "private/meals.json"
            m.write_json(path, {"name": "test"}, private=True)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(m.load_json(path), {"name": "test"})

    def test_money_is_integer_fen(self):
        self.assertEqual(m.yuan_to_fen("38.01"), 3801)
        for value in ["NaN", "Infinity", "-1", "0.001"]:
            with self.assertRaises(m.PlanError):
                m.yuan_to_fen(value)

    def test_unsupported_quantity_never_silently_ignored(self):
        self.spec["components"][0]["quantity"] = 2
        with self.assertRaises(m.PlanError):
            m.validate_spec(self.spec)

    def test_cannot_remove_mandatory_ingredient(self):
        c = detail()["rounds"][0]["choices"][0]
        c["modification"]["items"][0]["values"][0]["minQuantity"] = 1
        with self.assertRaises(m.PlanError):
            m.compile_modification(c, [{"action": "remove", "target": "烤味酱", "required": True}])

    def test_unknown_default_never_guessed(self):
        c = detail()["rounds"][0]["choices"][0]
        c["modification"]["items"][0]["values"][1].pop("selectedQuantity")
        with self.assertRaises(m.PlanError):
            m.compile_modification(c, [{"action": "remove", "target": "烤味酱", "required": True}])

    def test_excessive_combinations_bounded(self):
        d = detail()
        # Same name on multiple choices creates many payload variants; must be bounded.
        for rd in d["rounds"]:
            original = rd["choices"][0]
            rd["choices"] = [dict(copy.deepcopy(original), code=str(i)) for i in range(20)]
        self.spec["components"][1]["alternatives"] = []
        variants, truncated = m.payload_variants(d, self.spec, limit=3)
        self.assertEqual(len(variants), 3)
        self.assertTrue(truncated)


if __name__ == "__main__":
    unittest.main()
