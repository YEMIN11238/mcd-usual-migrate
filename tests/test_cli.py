"""Real subprocess workflow against captured official replies; no network or Token."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = str(Path(self.temp.name) / "private/meals.json")

    def run_cli(self, *args):
        env = dict(os.environ)
        env.pop("MCD_MCP_TOKEN", None)
        return subprocess.run([sys.executable, str(ROOT / "scripts/migrate.py"), "--db", self.db, *args], capture_output=True, text=True, env=env)

    def save(self, spec=None):
        return self.run_cli("save", "--spec", str(spec or ROOT / "examples/meal.json"), "--confirmed")

    def test_save_requires_confirmation_and_overwrite_is_explicit(self):
        result = self.run_cli("save", "--spec", str(ROOT / "examples/meal.json"))
        self.assertEqual(result.returncode, 1)
        self.assertFalse(Path(self.db).exists())
        self.assertEqual(self.save().returncode, 0)
        self.assertEqual(self.save().returncode, 1)
        result = self.run_cli("list")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(json.loads(result.stdout)["meals"]), 1)

    def test_full_workflow_replays_official_prices(self):
        self.assertEqual(self.save().returncode, 0)
        out = Path(self.temp.name) / "report/result.json"
        result = self.run_cli("compare", "--meal", "演示餐单：板烧去酱无糖去冰", "--city", "上海", "--keyword", "南京东路", "--stores", "1450104", "1450056", "--replay", str(ROOT / "examples/replay-20261018.json"), "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(out.read_text())
        self.assertEqual(report["mode"], "recorded")
        self.assertEqual(report["valid_plan_count"], 4)
        self.assertEqual([p["price_fen"] for p in report["plans"]], [3600, 3700, 3450, 3450])
        self.assertEqual(report["quote_attempts"], 4)
        self.assertIn("移除烤味酱", out.with_suffix(".md").read_text())
        self.assertIn("非实时", out.with_suffix(".md").read_text())

    def test_required_impossible_replay_does_not_fabricate_quote(self):
        spec = json.loads((ROOT / "examples/meal.json").read_text())
        spec["components"][0]["modifications"][0]["target"] = "测试专用不存在配料"
        path = Path(self.temp.name) / "impossible.json"
        path.write_text(json.dumps(spec))
        self.assertEqual(self.save(path).returncode, 0)
        out = Path(self.temp.name) / "report.json"
        result = self.run_cli("compare", "--meal", spec["name"], "--stores", "1450104", "1450056", "--replay", str(ROOT / "examples/replay-20261018.json"), "--out", str(out))
        self.assertEqual(result.returncode, 2)
        report = json.loads(out.read_text())
        self.assertEqual(report["plans"], [])
        self.assertEqual(report["quote_attempts"], 0)
        self.assertTrue(all(s["issues"] for s in report["stores"]))

    def test_live_without_token_fails_before_call(self):
        self.assertEqual(self.save().returncode, 0)
        result = self.run_cli("compare", "--meal", "演示餐单：板烧去酱无糖去冰", "--stores", "1450104", "--live", "--out", str(Path(self.temp.name) / "never.json"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("MCD_MCP_TOKEN", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
