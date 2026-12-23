"""Validate CSV or Excel files and infer the schema shared with the SQL generator."""

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import math
from pathlib import PureWindowsPath
import re

from openpyxl import load_workbook

from .errors import DataError
from .sql_generator import Column, TableSchema

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_COLUMNS = 256
TOO_LARGE = "文件超过 100 MB 上限，请拆分后再上传。"
PUBLIC_TYPES = {"INTEGER": "number", "DECIMAL": "number", "DATE": "date", "VARCHAR": "string"}
_NUMBER = re.compile(r"[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_EXCEL_ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA"}


@dataclass(frozen=True)
class SalesFile:
    filename: str
    schema: TableSchema
    row_count: int
    warnings: tuple[str, ...]
    decimal_scales: tuple[int, ...]
    # Keep the normalized table text, not millions of individual Python objects.
    text: str = field(repr=False)
    size_bytes: int = 0
    format: str = "csv"
    sheet: str | None = None
    sheets: tuple[str, ...] = ()

    def metadata(self, file_id: str) -> dict:
        return {
            "file_id": file_id,
            "filename": self.filename,
            "row_count": self.row_count,
            "size_bytes": self.size_bytes,
            "columns": [{"name": c.name, "type": PUBLIC_TYPES[c.type]} for c in self.schema.columns],
            "warnings": list(self.warnings),
            "format": self.format,
            "sheet": self.sheet,
            "sheets": list(self.sheets),
        }


def _validate_filename(filename: str, suffix: str) -> str:
    name = PureWindowsPath(filename).name
    if not name.lower().endswith(suffix) or not name.isprintable() or len(name) > 255:
        raise DataError("INVALID_ARGUMENT", f"请上传文件名有效的 {suffix} 文件。")
    return name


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


def _header(row: list[str], *, csv_format: bool = True) -> list[str]:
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
    if csv_format and len(names) == 1 and any(sep in names[0] for sep in ("\t", ";", "，")):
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


def _parse_tabular(
    name: str,
    text: str,
    warnings: list[str],
    size_bytes: int,
    *,
    file_format: str,
    sheet: str | None,
    sheets: tuple[str, ...],
    csv_format: bool,
) -> SalesFile:
    label = "Excel 工作表" if file_format == "xlsx" else "CSV"
    if not text.strip():
        raise DataError("INVALID_ARGUMENT", f"文件为空，请上传含表头和数据的 {label}。")

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        names = _header(next(reader), csv_format=csv_format)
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
        raise DataError("INVALID_ARGUMENT", f"第 {reader.line_num} 行格式异常，请检查引号或字段长度。") from None
    if not count:
        raise DataError("INVALID_ARGUMENT", "文件只有表头，请添加数据行。")

    columns = tuple(Column(n, "DECIMAL" if n == "订单金额" and t == "INTEGER" else t or "VARCHAR")
                    for n, t in zip(names, types))
    if any(c.type == "DECIMAL" and s > 38 for c, s in zip(columns, scales)):
        raise DataError("INVALID_ARGUMENT", "小数精度超出范围，请减少小数位或改用文本。")
    return SalesFile(
        name,
        TableSchema("sales", columns),
        count,
        tuple(warnings),
        tuple(scales),
        text,
        size_bytes,
        format=file_format,
        sheet=sheet,
        sheets=sheets,
    )


def parse_csv(filename: str, content: bytes) -> SalesFile:
    name = _validate_filename(filename, ".csv")
    text, warnings = _decode(content)
    return _parse_tabular(
        name,
        text,
        warnings,
        len(content),
        file_format="csv",
        sheet=None,
        sheets=(),
        csv_format=True,
    )


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
            return value.date().isoformat()
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        try:
            return format(Decimal(str(value)), "f")
        except InvalidOperation:
            return str(value)
    return str(value)


def parse_xlsx(filename: str, content: bytes, *, sheet: str | None = None) -> SalesFile:
    name = _validate_filename(filename, ".xlsx")
    if len(content) > MAX_FILE_BYTES:
        raise DataError("RESOURCE_EXCEEDED", TOO_LARGE, 413)
    if not isinstance(sheet, str) or not sheet.strip():
        requested = None
    else:
        requested = sheet.strip()
    try:
        workbook = load_workbook(
            BytesIO(content), read_only=True, data_only=True, keep_links=False,
        )
    except MemoryError:
        raise DataError("RESOURCE_EXCEEDED", "Excel 文件过大，无法解析。", 413) from None
    except Exception as exc:
        raise DataError(
            "INVALID_ARGUMENT",
            "无法读取 .xlsx 文件，请确认文件未损坏、未加密且为有效的 Excel 工作簿。",
        ) from exc

    try:
        visible = [ws for ws in workbook.worksheets if ws.sheet_state == "visible"]
        visible_names = tuple(ws.title for ws in visible)
        if not visible:
            raise DataError("INVALID_ARGUMENT", "工作簿没有可见工作表。")
        if requested is not None:
            selected = next((ws for ws in visible if ws.title == requested), None)
            if selected is None:
                raise DataError("INVALID_ARGUMENT", f"工作表「{requested}」不存在或不可见。")
        else:
            selected = visible[0]
        selected_name = selected.title
        warnings: list[str] = []
        saw_excel_error = False
        output = StringIO(newline="")
        writer = csv.writer(output, lineterminator="\n")
        width = 0
        header_written = False
        for row_number, raw in enumerate(selected.iter_rows(values_only=True), start=1):
            values = [_cell_text(value) for value in raw]
            if any(value.strip() in _EXCEL_ERRORS for value in values):
                saw_excel_error = True
            while values and values[-1] == "":
                values.pop()
            if not any(values):
                continue
            if not header_written:
                if len(values) > MAX_COLUMNS:
                    raise DataError("RESOURCE_EXCEEDED", f"列数超过 {MAX_COLUMNS}，请减少列数。")
                width = len(values)
                writer.writerow(values)
                header_written = True
                continue
            if len(values) < width:
                values.extend([""] * (width - len(values)))
            elif len(values) > width:
                raise DataError("INVALID_ARGUMENT", f"工作表第 {row_number} 行的列数超过表头。")
            writer.writerow(values)
        if not header_written:
            raise DataError("INVALID_ARGUMENT", "Excel 工作表为空，请提供含表头和数据的表。")
        if saw_excel_error:
            warnings.append("Excel 中存在错误值（如 #N/A、#VALUE!），已按文本保留。")
        return _parse_tabular(
            name,
            output.getvalue(),
            warnings,
            len(content),
            file_format="xlsx",
            sheet=selected_name,
            sheets=visible_names,
            csv_format=False,
        )
    except DataError:
        raise
    except MemoryError:
        raise DataError("RESOURCE_EXCEEDED", "Excel 文件过大，无法解析。", 413) from None
    except Exception as exc:
        raise DataError(
            "INVALID_ARGUMENT",
            "无法读取 .xlsx 工作表，请确认文件未损坏且格式正确。",
        ) from exc
    finally:
        workbook.close()


def parse_file(filename: str, content: bytes, *, sheet: str | None = None) -> SalesFile:
    suffix = PureWindowsPath(filename).suffix.lower()
    if suffix == ".csv":
        if isinstance(sheet, str) and sheet.strip():
            raise DataError("INVALID_ARGUMENT", "CSV 文件不支持指定工作表。")
        return parse_csv(filename, content)
    if suffix == ".xlsx":
        return parse_xlsx(filename, content, sheet=sheet)
    raise DataError("INVALID_ARGUMENT", "仅支持 .csv 或 .xlsx 文件。")


def list_xlsx_sheets(filename: str, content: bytes) -> list[str]:
    """Return visible sheet names without parsing rows or persisting the file."""
    _validate_filename(filename, ".xlsx")
    if len(content) > MAX_FILE_BYTES:
        raise DataError("RESOURCE_EXCEEDED", TOO_LARGE, 413)
    try:
        workbook = load_workbook(
            BytesIO(content), read_only=True, data_only=True, keep_links=False,
        )
    except MemoryError:
        raise DataError("RESOURCE_EXCEEDED", "Excel 文件过大，无法解析。", 413) from None
    except Exception as exc:
        raise DataError(
            "INVALID_ARGUMENT",
            "无法读取 .xlsx 文件，请确认文件未损坏、未加密且为有效的 Excel 工作簿。",
        ) from exc
    try:
        visible = [ws.title for ws in workbook.worksheets if ws.sheet_state == "visible"]
        if not visible:
            raise DataError("INVALID_ARGUMENT", "工作簿没有可见工作表。")
        return visible
    finally:
        workbook.close()
