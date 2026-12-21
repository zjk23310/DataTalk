"""Two independent, confirmed aggregates over session-owned CSV files."""

from .database import open_database, query
from .errors import DataError
from .ingestion import parse_csv


def prepare_comparison(files, store):
    if len(files) != 2:
        raise DataError("INVALID_ARGUMENT", "请先为会话关联两份 CSV 文件。")
    parsed = []
    for file in files:
        record, content = store.read_file(file["file_id"])
        parsed.append(parse_csv(record["filename"], content))
    numeric = {c.name for c in parsed[1].schema.columns if c.type in ("INTEGER", "DECIMAL")}
    common = [c.name for c in parsed[0].schema.columns if c.type in ("INTEGER", "DECIMAL") and c.name in numeric]
    # The menu contains only server-derived fields; the model never sees rows.
    options = {"count": "分别统计记录数（行数）"}
    mapping = {"count": None}
    for i, field in enumerate(common[:20]):
        key = f"sum_{i}"
        options[key] = f"分别合计「{field}」（请确认两份数据单位和口径一致）"
        mapping[key] = field
    return options, {"kind": "two_file_comparison", "file_ids": [f["file_id"] for f in files], "metrics": mapping}


def execute_comparison(files, plan, choice, store):
    if len(files) != 2 or [f["file_id"] for f in files] != plan.get("file_ids"):
        raise DataError("INVALID_ARGUMENT", "会话关联文件已改变，请重新提问。", 409)
    metrics = plan.get("metrics")
    if not isinstance(metrics, dict) or choice not in metrics:
        raise DataError("INVALID_ARGUMENT", "无效的比较指标，请重新提问。")
    field = metrics[choice]
    if field is not None and not isinstance(field, str):
        raise DataError("INVALID_ARGUMENT", "比较指标无效，请重新提问。")
    rows, statements, sources = [], [], []
    for file in files:
        record, content = store.read_file(file["file_id"])
        data = parse_csv(record["filename"], content)
        if field is not None and not any(c.name == field and c.type in ("INTEGER", "DECIMAL") for c in data.schema.columns):
            raise DataError("INVALID_ARGUMENT", "比较字段不存在或不是数值，请重新提问。", 409)
        expression = "COUNT(*)" if field is None else 'SUM("' + field.replace('"', '""') + '")'
        sql = f"SELECT {expression} AS value FROM sales"
        db = open_database(data)
        try:
            result = query(db, sql, data.filename)
        finally:
            db.close()
        # The stable position disambiguates two files with the same name.
        label = f"第{len(rows) + 1}份：{data.filename}"
        rows.append([label, result["rows"][0][0]])
        statements.append(f"-- {label}\n{result['sql']}")
        sources.append(data.filename)
    metric = "记录数" if field is None else f"{field}合计"
    return {"status": "success", "columns": ["文件", metric], "rows": rows,
            "sql": "\n\n".join(statements), "source": "、".join(sources),
            "message": "分别统计两份 CSV 的全部记录；未自动匹配字段、筛选记录或换算单位。"}
