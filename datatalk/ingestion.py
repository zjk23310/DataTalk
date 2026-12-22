"""Validate one local sales CSV and infer the schema shared with the SQL generator."""

import csv
from dataclasses import dataclass, field
from datetime import date
from io import StringIO
from pathlib import PureWindowsPath
import re

from .errors import DataError
from .sql_generator import Column, SAMPLE_SALES_SCHEMA, TableSchema

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_COLUMNS = 256
TOO_LARGE = "文件超过 100 MB 上限，请拆分后再上传。"
PUBLIC_TYPES = {"INTEGER": "number", "DECIMAL": "number", "DATE": "date", "VARCHAR": "string"}
_NUMBER = re.compile(r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True)
class SalesFile:
    filename: str
    schema: TableSchema
    row_count: int
    warnings: tuple[str, ...]
    decimal_scales: tuple[int, ...]
    # Keep the validated CSV, not a list of millions of individual Python objects.
    text: str = field(repr=False)
    size_bytes: int = 0

    def metadata(self, file_id: str) -> dict:
        return {
            "file_id": file_id,
            "filename": self.filename,
            "row_count": self.row_count,
            "size_bytes": self.size_bytes,
            "columns": [{"name": c.name, "type": PUBLIC_TYPES[c.type]} for c in self.schema.columns],
            "warnings": list(self.warnings),
        }


def _decode(content: bytes) -> tuple[str, list[str]]:
    if len(content) > MAX_FILE_BYTES:
        raise DataError("RESOURCE_EXCEEDED", TOO_LARGE, 413)
    if b"\x00" in content:
        raise DataError("INVALID_ARGUMENT", "文件包含二进制内容，请导出为 UTF-8 CSV。")
    try:
        return content.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        try:
            return content.decode("gbk"), ["已按 GBK 编码读取文件。"]
        except UnicodeDecodeError:
            raise DataError("INVALID_ARGUMENT", "无法识别文件编码，请另存为 UTF-8 CSV。") from None


def _header(row: list[str]) -> list[str]:
    names = [name.strip() for name in row]
    if len(names) > MAX_COLUMNS:
        raise DataError("RESOURCE_EXCEEDED", f"列数超过 {MAX_COLUMNS}，请减少列数。")
    if not names or not all(names):
        raise DataError("INVALID_ARGUMENT", "缺少表头或列名为空，请补全第一行。")
    if any(len(n) > 128 or not n.isprintable() for n in names):
        raise DataError("INVALID_ARGUMENT", "列名须为单行可打印文字，最多 128 个字符。")
    if len({n.casefold() for n in names}) != len(names):
        raise DataError("INVALID_ARGUMENT", "列名重复，请将重复列重命名后再上传。")
    # Numeric and ISO date cells in the header usually indicate a headerless export.
    if any(_NUMBER.fullmatch(n) or _DATE.fullmatch(n) for n in names):
        raise DataError("INVALID_ARGUMENT", "疑似缺少表头，请在第一行填写文字列名。")
    if len(names) == 1 and any(sep in names[0] for sep in ("\t", ";", "，")):
        raise DataError("INVALID_ARGUMENT", "请使用英文逗号分隔 CSV 列。")
    return names


def _infer(previous: str | None, cell: str) -> str | None:
    value = cell.strip()
    if not value or previous == "VARCHAR":
        return previous
    if _NUMBER.fullmatch(value):
        if previous == "DATE":
            return "VARCHAR"
        if "." in value or previous == "DECIMAL":
            return "DECIMAL"
        if len(value) > 11 or not -(2**31) <= int(value) < 2**31:
            return "VARCHAR"
        return "INTEGER"
    if previous in (None, "DATE") and _DATE.fullmatch(value):
        try:
            date.fromisoformat(value)
            return "DATE"
        except ValueError:
            pass
    return "VARCHAR"


def parse_csv(filename: str, content: bytes) -> SalesFile:
    name = PureWindowsPath(filename).name
    if not name.lower().endswith(".csv") or not name.isprintable() or len(name) > 255:
        raise DataError("INVALID_ARGUMENT", "请上传文件名有效的 .csv 文件。")
    text, warnings = _decode(content)
    if not text.strip():
        raise DataError("INVALID_ARGUMENT", "文件为空，请上传含表头和数据的 CSV。")

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        names = _header(next(reader))
        types = ["VARCHAR" if n.endswith(("编号", "编码")) else None for n in names]
        scales = [0] * len(names)
        count = 0
        for row in reader:
            if not row:
                continue
            if len(row) != len(names):
                raise DataError("INVALID_ARGUMENT", f"第 {reader.line_num} 行的列数与表头不一致。")
            if not any(s.strip() for s in row):
                raise DataError("INVALID_ARGUMENT", f"第 {reader.line_num} 行没有有效数据。")
            count += 1
            for i, cell in enumerate(row):
                types[i] = _infer(types[i], cell)
                if types[i] == "DECIMAL":
                    scales[i] = max(scales[i], len(cell.strip().partition(".")[2]))
    except csv.Error:
        raise DataError("INVALID_ARGUMENT", f"第 {reader.line_num} 行 CSV 格式异常，请检查引号或字段长度。") from None
    if not count:
        raise DataError("INVALID_ARGUMENT", "文件只有表头，请添加数据行。")

    columns = tuple(Column(n, "DECIMAL" if n == "订单金额" and t == "INTEGER" else t or "VARCHAR")
                    for n, t in zip(names, types))
    missing = [c.name for c in SAMPLE_SALES_SCHEMA.columns if c.name not in names]
    if missing:
        warnings.append("缺少销售表字段：" + "、".join(missing) + "。相关问题可能无法回答。")
    if any(c.type == "DECIMAL" and s > 38 for c, s in zip(columns, scales)):
        raise DataError("INVALID_ARGUMENT", "小数精度超出范围，请减少小数位或改用文本。")
    return SalesFile(name, TableSchema("sales", columns), count, tuple(warnings), tuple(scales), text, len(content))
