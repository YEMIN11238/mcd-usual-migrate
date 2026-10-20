#!/usr/bin/env python3
"""Export the reviewed recorded reports for the public, account-free web demo."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


def compact(report):
    result = {"stores": [], "plans": []}
    for store in report["stores"]:
        result["stores"].append({key: copy.deepcopy(store[key]) for key in ["store_code", "store_name", "issues", "search_truncated"]})
    for plan in report["plans"]:
        assert isinstance(plan["price_fen"], int)
        result["plans"].append({key: copy.deepcopy(plan[key]) for key in ["store_code", "store_name", "price_fen", "changes", "components", "quoted_at", "trace_id", "product_name"]})
    return result


def build():
    strict = read("difference-strict-20261020.json")
    flexible = read("difference-flexible-20261020.json")
    original = read("comparison-20261018.json")
    original_strict = copy.deepcopy(original)
    original_strict["plans"] = [p for p in original["plans"] if not p["changes"]]
    payload = {
        "version": 1,
        "mode": "recorded",
        "repo": "https://github.com/YEMIN11238/mcd-usual-migrate",
        "cases": [
            {
                "id": "difference", "title": "一道小食，两家店的选择不同", "tab": "真实换店差异", "date": "2026-10-20",
                "intro": "同一份板烧三件套，咖喱风味肉骨鸡在两家店的套餐选项不同。先坚持原样，再试试明确允许的调整。",
                "budget_yuan": 45,
                "components": [
                    {"slot": "主食", "name": "板烧鸡腿堡", "note": "去烤味酱 · 必须保留", "icon": "burger"},
                    {"slot": "小食", "name": "咖喱风味肉骨鸡3块", "note": "默认必须保留", "icon": "side"},
                    {"slot": "饮料", "name": "中杯无糖可乐", "note": "去冰 · 必须保留", "icon": "drink"}
                ],
                "toggle_label": "允许小食换成大薯条",
                "toggle_detail": "只在这个技术示例中许可调整小食。主食去酱、无糖可乐去冰始终保留。",
                "blocked_detail": "本次查询的板烧三件套可选项中未找到咖喱风味肉骨鸡，停止该候选，未提交核价。",
                "source": "docs/case-difference-20261020.md",
                "reports": {"strict": compact(strict), "flexible": compact(flexible)}
            },
            {
                "id": "original", "title": "保留老样子，或调整一点点", "tab": "原样与价格取舍", "date": "2026-10-18",
                "intro": "两家店都能构造原餐单。比较保留大薯条，或明确允许换成中薯条后的历史报价。",
                "budget_yuan": 38,
                "components": [
                    {"slot": "主食", "name": "板烧鸡腿堡", "note": "去烤味酱 · 必须保留", "icon": "burger"},
                    {"slot": "小食", "name": "大薯条", "note": "默认必须保留", "icon": "side"},
                    {"slot": "饮料", "name": "中杯无糖可乐", "note": "去冰 · 必须保留", "icon": "drink"}
                ],
                "toggle_label": "允许大薯条换成中薯条",
                "toggle_detail": "许可替代后仍优先保留原样；金额上限较低时，才显示符合上限的调整方案。",
                "blocked_detail": "该记录中没有满足所选要求的方案。",
                "source": "examples/comparison-20261018.md",
                "reports": {"strict": compact(original_strict), "flexible": compact(original)}
            }
        ]
    }
    target = ROOT / "web/data.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    print("Exported", len(build()["cases"]), "recorded cases")
