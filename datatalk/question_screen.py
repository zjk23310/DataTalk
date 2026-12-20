"""Narrow, deterministic checks before asking business clarifications."""

import re

from .errors import DataError
from .sql_generator import TableSchema


def screen_question(question: str, schema: TableSchema) -> None:
    """Reject only clear cases; the model and SQL policy handle other inputs."""
    text = question.strip()
    # Statements and explicit change requests only: ordinary discussion of a
    # column or a value containing a keyword should not be treated as a write.
    sql_write = re.match(r"^\s*(?:DROP\s+(?:TABLE|VIEW|DATABASE)|DELETE\s+FROM|UPDATE\s+\S+\s+SET|INSERT\s+INTO|ALTER\s+TABLE|TRUNCATE\s+TABLE)\b", text, re.I)
    chinese_write = re.match(r"^\s*(?:请|帮我|请帮我)?\s*(?:删除|修改|更新|新增|插入|清空)(?:所有|全部|这张|当前|表中|数据表|订单|数据|记录|表)", text)
    if sql_write or chinese_write:
        raise DataError("POLICY_DENIED", "只支持只读分析，不支持修改或删除数据。", 403)

    if re.search(r"预测|预报|推断因果|因果推断", text):
        raise DataError("OUT_OF_SCOPE", "当前仅支持分析已有数据，暂不支持预测或因果推断。", 200)

    fields = {column.name.casefold() for column in schema.columns}
    if re.search(r"利润率|毛利率", text):
        has_rate = any(name in fields for name in ("利润率", "毛利率"))
        has_inputs = any(name in fields for name in ("利润", "毛利润")) and any(
            name in fields for name in ("销售额", "销售金额", "订单金额", "收入"))
        if not has_rate and not has_inputs:
            raise DataError("NO_SUCH_FIELD", "当前数据缺少计算利润率所需的利润或利润率字段。", 200)
    if re.search(r"复购率", text) and not any(
        name in fields for name in ("客户", "客户编号", "客户id", "客户账号", "用户", "用户编号", "用户id", "用户账号")
    ):
        raise DataError("NO_SUCH_FIELD", "当前数据缺少计算复购率所需的客户标识字段。", 200)
    if re.search(r"库存(?:数量|量)?", text) and not any("库存" in name for name in fields):
        raise DataError("NO_SUCH_FIELD", "当前数据缺少库存字段。", 200)

    for column in schema.columns:
        if column.type.upper() not in ("VARCHAR", "STRING", "TEXT"):
            continue
        name = re.escape(column.name)
        if re.search(rf"(?:{name}\s*(?:的)?\s*(?:平均值|均值|平均数)|(?:平均值|均值|平均数)\s*(?:的)?\s*{name})", text):
            raise DataError("UNSUPPORTED_FIELD", f"“{column.name}”是文本字段，不能直接计算平均值。", 200)
