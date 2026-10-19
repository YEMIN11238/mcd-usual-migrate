#!/usr/bin/env python3
"""Replay the recorded technical sample in a temporary private database."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=".mcd-private/demo-comparison.json")
    args = parser.parse_args()
    print("历史真实数据演示，非实时；不使用你的 Token，不保存为你的口味习惯。", flush=True)
    with tempfile.TemporaryDirectory(prefix="mcd-sample-") as temp:
        command = [sys.executable, str(ROOT / "scripts/migrate.py"), "--db", str(Path(temp) / "meals.json")]
        subprocess.run(command + ["save", "--spec", str(ROOT / "examples/meal.json"), "--confirmed"], check=True)
        subprocess.run(command + ["compare", "--meal", "演示餐单：板烧去酱无糖去冰", "--city", "上海", "--keyword", "南京东路", "--stores", "1450104", "1450056", "--replay", str(ROOT / "examples/replay-20261018.json"), "--out", args.out], check=True)


if __name__ == "__main__":
    main()
