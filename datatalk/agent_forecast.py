"""Constrained, user-confirmed monthly forecasting for the transient Agent."""

import re

from .errors import DataError
from .forecast_data import forecast_csv_monthly

KIND = "monthly_forecast_v1"
_INTENT = re.compile(r"预测|预报|\bforecast\b|\bpredict(?:ion)?\b", re.IGNORECASE)


def is_forecast_question(question: str) -> bool:
    return bool(_INTENT.search(question))


def _clarification(name: str, question: str, options: dict[str, str]) -> dict:
    return {"status": "clarification_required", "id": name, "question": question,
            "options": options, "pending_plan": {"kind": KIND}}


def next_forecast_step(file_id, schema, answers):
    """Use only server-held answers; execute only after explicit confirmation."""
    if "forecast_scope" not in answers:
        return _clarification(
            "forecast_scope",
            "当前只能对单张 CSV 的全部记录做月度预测，不支持筛选、按类别分组、指定历史区间或跨表。若原问题包含这些条件，请取消；是否明确改用全表口径？",
            {"all_rows": "确认按全表所有记录预测", "cancel": "取消，保留原问题条件"},
        )
    if answers["forecast_scope"] == "cancel":
        return {"status": "error", "code": "OUT_OF_SCOPE", "message": "已取消全表预测；当前不支持带筛选、分组或跨表的预测。"}
    if answers["forecast_scope"] != "all_rows":
        raise DataError("INVALID_ARGUMENT", "预测统计范围无效，请重新提问。")

    columns = list(schema.columns)
    date_options = {f"field_{i}": col.name for i, col in enumerate(columns) if col.type == "DATE"}
    number_options = {f"field_{i}": col.name for i, col in enumerate(columns) if col.type in ("INTEGER", "DECIMAL")}
    if not date_options or not number_options:
        raise DataError("UNSUPPORTED_FIELD", "月度预测需要可识别的日期字段和数值字段。")
    steps = [
        ("forecast_date", "请选择用于按月统计的日期字段。", date_options),
        ("forecast_value", "请选择要预测的数值字段。", number_options),
        ("forecast_aggregation", "请选择每月的统计口径（所有记录）。", {"sum": "每月求和", "avg": "每月平均值"}),
        ("forecast_periods", "请选择从最后一个历史月份之后开始预测几个月（1 至 6 个月）。", {str(i): f"{i} 个月" for i in range(1, 7)}),
        ("forecast_method", "请选择预测方法。", {"auto": "按回测 MAE 自动选择", "naive": "朴素法", "moving_average": "移动平均法（3 期）"}),
        ("forecast_data_confirmation", "请确认月份为完整自然月，且数值单位及业务范围一致；内部缺月或空值会报错。", {"confirmed": "确认数据完整且口径一致", "cancel": "无法确认，取消预测"}),
    ]
    for name, question, options in steps:
        if name not in answers:
            return _clarification(name, question, options)
        if answers[name] not in options:
            raise DataError("INVALID_ARGUMENT", "预测确认选项无效，请重新提问。")
        if name == "forecast_data_confirmation" and answers[name] == "cancel":
            return {"status": "error", "code": "OUT_OF_SCOPE", "message": "未确认数据口径，已取消预测。"}

    result = forecast_csv_monthly(
        file_id, date_field=date_options[answers["forecast_date"]],
        value_field=number_options[answers["forecast_value"]], aggregation=answers["forecast_aggregation"],
        periods=int(answers["forecast_periods"]), method=answers["forecast_method"],
    )
    return {"status": "success", "result_type": "monthly_forecast", **result,
            "clarifications": {"date_field": date_options[answers["forecast_date"]],
                               "value_field": number_options[answers["forecast_value"]],
                               "aggregation": answers["forecast_aggregation"],
                               "periods": int(answers["forecast_periods"]),
                               "method": answers["forecast_method"],
                               "scope": "all_rows", "complete_months_and_units": True}}
