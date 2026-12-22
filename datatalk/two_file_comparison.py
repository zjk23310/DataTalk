"""Two independent, confirmed aggregates over session-owned data files."""

import csv
from decimal import Decimal, InvalidOperation
from io import StringIO
import re

from .database import open_database, query
from .errors import DataError
from .ingestion import parse_file

_DURATION = re.compile(r"^(\d+):([0-5]\d):([0-5]\d(?:\.\d{1,6})?)$")


def _selected_files(files: list[dict], planned_ids) -> list[dict]:
    if not isinstance(planned_ids, list) or len(planned_ids) < 2:
        raise DataError("INVALID_ARGUMENT", "比较至少需要两个数据表，请重新选择后提问。", 409)
    by_id = {file["file_id"]: file for file in files}
    if any(not isinstance(file_id, str) or file_id not in by_id for file_id in planned_ids):
        raise DataError("INVALID_ARGUMENT", "会话关联文件已改变，请重新提问。", 409)
    return [by_id[file_id] for file_id in planned_ids]


def prepare_application_duration(files, store):
    """Offer only the explicit ManicTime Name/Duration format, without guessing units."""
    if len(files) < 2:
        raise DataError("INVALID_ARGUMENT", "请先为会话关联至少两份数据表。")
    common = None
    for file in files:
        record, content = store.read_file(file["file_id"])
        data = parse_file(record["filename"], content, sheet=record.get("sheet"))
        if not {"Name", "Duration"}.issubset({c.name for c in data.schema.columns}):
            raise DataError("OUT_OF_SCOPE", "当前按应用比较要求每个文件均含 Name 和 Duration 字段；请核对字段或重新提问。")
        columns = {c.name for c in data.schema.columns}
        common = columns if common is None else common & columns
    options = {}
    if "Process" in common:
        options["process"] = "按 Process（程序进程）分组；Duration 按时:分:秒逐条累计"
    options["name"] = "按 Name 分组（可能是窗口标题或活动名称）；Duration 按时:分:秒逐条累计"
    return options, {
        "kind": "application_duration_comparison", "file_ids": [f["file_id"] for f in files],
    }


def execute_application_duration(files, plan, choice, store):
    selected = _selected_files(files, plan.get("file_ids"))
    if choice not in ("name", "process"):
        raise DataError("INVALID_ARGUMENT", "会话文件或确认口径已改变，请重新提问。", 409)
    group_field = "Process" if choice == "process" else "Name"
    totals = []
    for file in selected:
        record, content = store.read_file(file["file_id"])
        data = parse_file(record["filename"], content, sheet=record.get("sheet"))
        reader = csv.DictReader(StringIO(data.text, newline=""))
        if not reader.fieldnames or not {group_field, "Duration"}.issubset(reader.fieldnames):
            raise DataError("INVALID_ARGUMENT", f"文件缺少 {group_field} 或 Duration 字段，请重新提问。", 409)
        grouped = {}
        for row in reader:
            name = (row.get(group_field) or "").strip()
            value = (row.get("Duration") or "").strip()
            match = _DURATION.fullmatch(value)
            if not name or not match:
                raise DataError("NOT_ANALYZABLE", f"存在空的 {group_field} 或不符合 时:分:秒 格式的时长；请检查数据后重试。")
            try:
                seconds = Decimal(match[1]) * 3600 + Decimal(match[2]) * 60 + Decimal(match[3])
                grouped[name] = grouped.get(name, Decimal(0)) + seconds
            except InvalidOperation:
                raise DataError("NOT_ANALYZABLE", "时长数据无法计算，请检查后重试。") from None
        totals.append(grouped)
    count = len(selected)
    names = set().union(*totals)
    if len(names) > 1000:
        raise DataError("RESOURCE_EXCEEDED", "应用类别超过 1000 个，请先缩小数据范围。")

    def hours(seconds):
        return float(seconds / Decimal(3600))

    def change(n: str) -> Decimal:
        values = [totals[i].get(n, Decimal(0)) for i in range(count)]
        if count == 2:
            return abs(values[1] - values[0])
        return max(values) - min(values)

    ordered = sorted(
        names,
        key=lambda n: (-sum((totals[i].get(n, 0) for i in range(count)), Decimal(0)), n),
    )
    if count == 2:
        file_labels = ["第一份（小时）", "第二份（小时）"]
        diff_labels = ["第二份减第一份（小时）"]
    else:
        file_labels = [f"第{i + 1}份（小时）" for i in range(count)]
        diff_labels = [f"第{i + 1}份减第一份（小时）" for i in range(1, count)]
    rows = []
    for name in ordered:
        first = totals[0].get(name, 0)
        row = [name] + [hours(totals[i].get(name, 0)) for i in range(count)]
        row.extend(hours(totals[i].get(name, 0) - first) for i in range(1, count))
        rows.append(row)
    totals_all = [sum(total.values(), Decimal(0)) for total in totals]
    delta = totals_all[-1] - totals_all[0]
    if count == 2:
        summary = (f"第一份文件累计 {hours(totals_all[0]):.2f} 小时，第二份累计 {hours(totals_all[1]):.2f} 小时；"
                   f"第二份比第一份 {'增加' if delta >= 0 else '减少'} {abs(hours(delta)):.2f} 小时。")
    else:
        totals_text = "，".join(
            f"第{i + 1}份累计 {hours(value):.2f} 小时" for i, value in enumerate(totals_all)
        )
        summary = totals_text + "；请核对各文件覆盖时段与统计口径。"
    change_order = sorted(ordered, key=lambda n: (-change(n), n))
    greatest = change_order[0] if change_order else None
    if greatest:
        best_i = max(range(count), key=lambda i: totals[i].get(greatest, 0))
        worst_i = min(range(count), key=lambda i: totals[i].get(greatest, 0))
        diff = totals[best_i].get(greatest, 0) - totals[worst_i].get(greatest, 0)
        summary += f"变化幅度最大的分组是 {greatest}，第{best_i + 1}份与第{worst_i + 1}份相差 {abs(hours(diff)):.2f} 小时。"
    file_labels_short = ["第一份（小时）", "第二份（小时）"] if count == 2 else [f"第{i + 1}份（小时）" for i in range(count)]
    chart_names = change_order[:20]
    row_by_name = {row[0]: row for row in rows}
    chart_rows_full = [row_by_name[name] for name in chart_names]
    short_labels = len(chart_names) <= 8 and all(len(name) <= 12 for name in chart_names)
    chart = None
    if count == 2:
        chart = {
            "kind": "difference",
            "available": ["difference", "horizontalBar"] + (["bar"] if short_labels else []),
            "x_axis_name": "应用",
            "categories": chart_names,
            "series": [
                {"name": file_labels_short[i],
                 "values": [hours(totals[i].get(name, 0)) for name in chart_names]}
                for i in range(2)
            ],
            "difference": {
                "name": diff_labels[0],
                "values": [hours(totals[1].get(name, 0) - totals[0].get(name, 0)) for name in chart_names],
            },
            "note": f"按绝对变化展示前 {len(chart_names)} 项（共 {len(rows)} 项），完整结果见数据表；差值为第二份减第一份，单位小时。",
            "sort_basis": "absolute_difference",
            "top_n": len(chart_names),
            "total_rows": len(rows),
        }
    elif count <= 4:
        chart = {
            "kind": "horizontalBar",
            "available": ["horizontalBar"] + (["bar"] if short_labels else []),
            "x_axis_name": "应用",
            "categories": chart_names,
            "series": [
                {"name": file_labels_short[i],
                 "values": [hours(totals[i].get(name, 0)) for name in chart_names]}
                for i in range(count)
            ],
            "note": f"按最大最小差异展示前 {len(chart_names)} 项（共 {len(rows)} 项），完整结果见数据表；单位小时。",
            "sort_basis": "max_min_difference",
            "top_n": len(chart_names),
            "total_rows": len(rows),
        }
    message = (
        f"按 {group_field} 分组并逐条累计时长，未合并重叠记录，也未筛选日期；请核对{'两份' if count == 2 else f'{count} 份'}数据表覆盖时段与口径。"
        "时长变化不能证明原因。"
    )
    if count > 4:
        message += "参与比较的数据表超过 4 份，图表难以清晰展示，默认以数据表展示。"
    return {
        "status": "success",
        "columns": ["应用"] + file_labels + diff_labels,
        "rows": rows,
        "sql": "",
        "source": "、".join(file["filename"] for file in selected),
        "summary": summary,
        "chart_type": chart["kind"] if chart else "table",
        "chart": chart,
        "chart_rows": [[row[0]] + row[1:count + 1] for row in chart_rows_full],
        "chart_columns": ["应用"] + file_labels_short,
        "message": message,
    }


def prepare_comparison(files, store):
    if len(files) < 2:
        raise DataError("INVALID_ARGUMENT", "请先为会话关联至少两份数据表。")
    parsed = []
    for file in files:
        record, content = store.read_file(file["file_id"])
        parsed.append(parse_file(record["filename"], content, sheet=record.get("sheet")))
    common_numeric = None
    for data in parsed:
        numeric = {c.name for c in data.schema.columns if c.type in ("INTEGER", "DECIMAL")}
        common_numeric = numeric if common_numeric is None else common_numeric & numeric
    common = [c.name for c in parsed[0].schema.columns if c.name in (common_numeric or set())]
    # The menu contains only server-derived fields; the model never sees rows.
    options = {"count": "分别统计记录数（行数）"}
    mapping = {"count": None}
    for i, field in enumerate(common[:20]):
        key = f"sum_{i}"
        options[key] = f"分别合计「{field}」（请确认所有数据表的单位和口径一致）"
        mapping[key] = field
    return options, {"kind": "two_file_comparison", "file_ids": [f["file_id"] for f in files], "metrics": mapping}


def execute_comparison(files, plan, choice, store):
    selected = _selected_files(files, plan.get("file_ids"))
    metrics = plan.get("metrics")
    if not isinstance(metrics, dict) or choice not in metrics:
        raise DataError("INVALID_ARGUMENT", "无效的比较指标，请重新提问。")
    field = metrics[choice]
    if field is not None and not isinstance(field, str):
        raise DataError("INVALID_ARGUMENT", "比较指标无效，请重新提问。")
    rows, statements, sources = [], [], []
    for file in selected:
        record, content = store.read_file(file["file_id"])
        data = parse_file(record["filename"], content, sheet=record.get("sheet"))
        if field is not None and not any(c.name == field and c.type in ("INTEGER", "DECIMAL") for c in data.schema.columns):
            raise DataError("INVALID_ARGUMENT", "比较字段不存在或不是数值，请重新提问。", 409)
        expression = "COUNT(*)" if field is None else 'SUM("' + field.replace('"', '""') + '")'
        sql = f"SELECT {expression} AS value FROM sales"
        db = open_database(data)
        try:
            result = query(db, sql, data.filename)
        finally:
            db.close()
        # The stable position disambiguates files with the same name.
        label = f"第{len(rows) + 1}份：{data.filename}"
        rows.append([label, result["rows"][0][0]])
        statements.append(f"-- {label}\n{result['sql']}")
        sources.append(data.filename)
    metric = "记录数" if field is None else f"{field}合计"
    count = len(selected)
    message = (
        "分别统计两份数据表的全部记录；未自动匹配字段、筛选记录或换算单位。"
        if count == 2
        else f"分别统计 {count} 份数据表的全部记录；未自动匹配字段、筛选记录或换算单位。"
    )
    return {"status": "success", "columns": ["文件", metric], "rows": rows,
            "sql": "\n\n".join(statements), "source": "、".join(sources),
            "chart_type": "horizontalBar",
            "message": message}
