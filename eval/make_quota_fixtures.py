#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成文件配额评测需要的 CSV；生成结果不提交到仓库。"""

import argparse
import json
import tempfile
from pathlib import Path

MB = 1024 * 1024
HEADER = b"id,payload\n"
TINY = 4 * 1024

SIZES = {
    "csv_10mb_plus_1.csv": 10 * MB + 1,
    "csv_30mb_a.csv": 30 * MB,
    "csv_30mb_b.csv": 30 * MB,
    "csv_40mb.csv": 40 * MB,
    "csv_41mb.csv": 41 * MB,
    "csv_60mb.csv": 60 * MB,
    "csv_100mb.csv": 100 * MB,
    "csv_100mb_plus_1.csv": 100 * MB + 1,
    "csv_tiny.csv": TINY,
}
ROW = b"r," + b"a" * 997 + b"\n"


def write_sized_csv(path, target_bytes):
    """写一个两列 CSV，使文件大小精确等于 target_bytes。"""
    minimum = len(HEADER) + 3
    if target_bytes < minimum:
        raise ValueError(f"目标大小至少为 {minimum} 字节")
    remaining = target_bytes - len(HEADER)
    full, rem = divmod(remaining, len(ROW))
    if rem == 0:
        tail = None
    elif rem >= 3:
        tail = b"r," + b"a" * (rem - 3) + b"\n"
    else:
        if full == 0:
            raise ValueError("目标大小无法用当前行格式精确生成")
        full -= 1
        tail = b"r," + b"a" * (len(ROW) - 3 + rem) + b"\n"

    with open(path, "wb") as f:
        f.write(HEADER)
        for _ in range(full):
            f.write(ROW)
        if tail:
            f.write(tail)
    actual = path.stat().st_size
    if actual != target_bytes:
        raise AssertionError(f"{path}: 期望 {target_bytes} 字节，实际 {actual}")


def main():
    parser = argparse.ArgumentParser(description="生成文件配额评测用 CSV")
    parser.add_argument(
        "--out",
        default=str(Path(tempfile.gettempdir()) / "datatalk_quota_fixtures"),
        help="输出目录，默认使用系统临时目录",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="只生成这些文件名；不填则生成全部",
    )
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    names = args.only or list(SIZES)
    manifest = {}
    for name in names:
        if name not in SIZES:
            raise SystemExit(f"未知文件：{name}")
        path = out / name
        write_sized_csv(path, SIZES[name])
        manifest[name] = SIZES[name]
        print(f"{path}  {SIZES[name]} 字节")
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
