"""Trusted session-level analysis context helpers.

This module never reads data rows. It turns validated plans and their compact
state into traceable context, resolves references to earlier analyses, and
projects the minimum selected context sent to the planner model.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from .errors import DataError

CONTEXT_VERSION = 1

_CN_NUMBER = r"(\d+|[一二两三四五六七八九十百千]+)"
_ORDINAL_ANALYSIS_RE = re.compile(
    r"第\s*" + _CN_NUMBER + r"\s*(?:次|轮|个问题|条|个分析|个查询|个结果|个统计|次查询|轮分析)"
)
_MESSAGE_ID_RE = re.compile(r"\b[0-9a-fA-F]{16,64}\b")
_RESET_RE = re.compile(
    r"(?:请|帮我)?(?:"
    r"重新开始(?:分析|提问)?(?=$|[，,。.；;！!、\s])|"
    r"(?:清空|重置|清除)(?:当前|本次)?(?:的)?(?:分析)?上下文|"
    r"从头开始(?:分析|提问)?(?=$|[，,。.；;！!、\s])|"
    r"(?:忽略|忘记|放弃)(?:之前|前面|以上|已有)的?(?:全部)?上下文"
    r")"
)
_HISTORY_RE = re.compile(
    r"(?:回到|恢复到|重新执行|重新运行|重做|复用|使用第|参考第|按照之前|按之前|"
    r"刚才|刚刚|上一次|上次|上一条上?|之前[^，。？?]{0,24}?(?:结果|分析|查询|统计|口径|表|问题)|"
    r"前面[^，。？?]{0,24}?(?:结果|分析|查询|统计|口径|表|问题)|"
    r"较早的|那一次|那次|上一个)"
)
_FOLLOWUP_RE = re.compile(
    r"(?:再|又|还|改成|改为|换成|换回|换到|切换到|切回|只看|只保留|只显示|"
    r"取消|不限制|不限|不要|不用|去掉|删除|移除|显示全部|全部显示|忽略|"
    r"增加|添加|加一个|补充|进一步|从高到低|从低到高|"
    r"按[^，。？?]{0,16}?(?:统计|分组|排列|汇总|排序)|"
    r"哪个|哪些|哪一类|哪一种|哪位|谁|"
    r"比[^，。？?]{0,16}?(?:增长|下降|增加|减少|高|低)|"
    r"同比|环比|贡献|比较|对比)"
)
_FILE_ANALYSIS_ACTION_RE = re.compile(
    r"(?:统计|分析|查询|计算|列出|显示|看看|看一下|多少|合计|平均|最高|最低|分组|排序|筛选|明细)"
)
_FILE_REFERENCE_STRIP_RE = re.compile(
    r"第\s*(?:\d+|[一二两三四五六七八九十百千]+)\s*(?:张|份|个)?\s*(?:数据表|表格|表|文件|csv)?",
    re.IGNORECASE,
)
_FILE_SWITCH_VERB_RE = re.compile(r"(?:换回|换到|切换到|切回|回到|改用|使用|用|换成)")

# Politeness and filler words that should not make a pure reference look like
# an additional analysis request.
_PURE_REFERENCE_RE = re.compile(
    r"^(?:请|帮我)?(?:回到|恢复到|重新执行|重新运行|重做|按之前|按照之前|按上一次|按上次|"
    r"使用|参考|引用|复用).{0,120}?(?:结果|分析|查询|统计口径|口径|问题|那张表|这张表|表)"
    r"(?:重新计算|重新执行|重做|再计算|再执行)?(?:吧|一下|好吗)?[。.!！?？]?$"
)
_PURE_REFERENCE_CHANGE_RE = re.compile(
    r"(?:改成|改为|换成|只看|只保留|再按|按[^，。？?]{0,12}?(?:分组|排列)|分组|"
    r"筛选|过滤|增加|添加|去掉|删除|移除|取消|忽略|不要|显示全部|"
    r"进行比较|做比较|比较一下|环比|同比|贡献|增长|下降)"
)


def _ordinal_number(text: str) -> int:
    if text.isdigit():
        return int(text)
    digits = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
              "七": 7, "八": 8, "九": 9}
    if "百" in text:
        left, _, right = text.partition("百")
        return (_ordinal_number(left) if left else 1) * 100 + (_ordinal_number(right) if right else 0)
    if "十" in text:
        left, _, right = text.partition("十")
        return (_ordinal_number(left) if left else 1) * 10 + (_ordinal_number(right) if right else 0)
    return digits.get(text, 0)


def strip_reset(question: str) -> tuple[bool, str]:
    """Remove an explicit full-context reset phrase, keeping any new request."""
    if not isinstance(question, str):
        return False, ""
    found = bool(_RESET_RE.search(question))
    if not found:
        return False, question.strip()
    remainder = _RESET_RE.sub(" ", question)
    remainder = re.sub(r"^\s*[，,。.；;！!、\s]+", "", remainder)
    remainder = re.sub(r"[，,。.；;！!、\s]+$", "", remainder)
    return True, remainder.strip()


def _history_like(question: str) -> bool:
    return bool(
        _MESSAGE_ID_RE.search(question)
        or _ORDINAL_ANALYSIS_RE.search(question)
        or _HISTORY_RE.search(question)
    )


def analyze_relation(question: str, *, has_context: bool, has_history: bool) -> dict:
    """Classify how the current question relates to stored session history.

    "reset" means only a full-context reset was requested. A reset followed by
    an actual request clears the active context and treats the remainder as a
    new independent question.
    """
    reset, remainder = strip_reset(question)
    if reset and not remainder:
        return {
            "relation": "reset", "reset": True, "reset_only": True,
            "request_text": "", "original_question": question,
        }
    text = remainder if reset else question
    if _history_like(text):
        relation = "history"
    elif has_context and not reset and _FOLLOWUP_RE.search(text):
        relation = "followup"
    else:
        relation = "standalone"
    return {
        "relation": relation, "reset": reset, "reset_only": False,
        "request_text": text, "original_question": question,
    }


def history_scope(question: str) -> str:
    return "filters" if ("筛选条件" in question or "筛选范围" in question) else "full"


def _history_fields(context: dict) -> set[str]:
    fields: set[str] = set()
    for item in context.get("filters", []):
        if isinstance(item, dict) and isinstance(item.get("field"), str):
            fields.add(item["field"])
    for name in context.get("group_by", []) or []:
        if isinstance(name, str):
            fields.add(name)
    for name in context.get("select_fields", []) or []:
        if isinstance(name, str):
            fields.add(name)
    metric = context.get("metric")
    if isinstance(metric, dict) and isinstance(metric.get("field"), str):
        fields.add(metric["field"])
    plan = context.get("plan") or {}
    for step in plan.get("steps", []) if isinstance(plan, dict) else []:
        if not isinstance(step, dict):
            continue
        args = step.get("arguments") or {}
        if step.get("tool") == "filter" and isinstance(args.get("field"), str):
            fields.add(args["field"])
        if step.get("tool") == "calculate_duration":
            for key in ("start", "end"):
                if isinstance(args.get(key), str):
                    fields.add(args[key])
        if step.get("tool") == "aggregate":
            if isinstance(args.get("measure"), str):
                fields.add(args["measure"])
            for name in args.get("group_by", []) or []:
                if isinstance(name, str):
                    fields.add(name)
    return fields


def _operation_score(question: str, context: dict) -> int:
    op = (context.get("metric") or {}).get("operation") if isinstance(context.get("metric"), dict) else None
    if not op:
        return 0
    words = {
        "avg": ("平均", "均值", "平均值"),
        "sum": ("合计", "总计", "总额", "总和", "求和", "销售总额"),
        "max": ("最高", "最大", "最多"),
        "min": ("最低", "最小", "最少"),
        "count": ("记录数", "条数", "多少条", "多少笔", "多少行"),
        "distinct_count": ("人数", "多少名", "去重", "多少种", "几种"),
    }.get(op, ())
    return 4 if any(word in question for word in words) else 0


def _history_score(question: str, context: dict, *, include_filename: bool = True,
                   include_question: bool = True) -> int:
    lowered = question.lower()
    score = 0
    filename = str(context.get("filename") or "").lower() if include_filename else ""
    if filename and filename in lowered:
        score += 10
    elif filename and filename.rsplit(".", 1)[0] in lowered:
        score += 8
    for field in _history_fields(context):
        if field and field.lower() in lowered:
            score += 4
            continue
        # Match meaningful two-character segments such as 地区 in 销售地区.
        pieces = {field[i:i + 2] for i in range(max(0, len(field) - 1))}
        if any(piece in question for piece in pieces if len(piece) == 2):
            score += 1
    for item in context.get("filters", []) or []:
        value = str(item.get("value", "")) if isinstance(item, dict) else ""
        if value and value.lower() in lowered:
            score += 3
    score += _operation_score(question, context)
    previous_question = str(context.get("question") or "") if include_question else ""
    if previous_question:
        q_bigrams = {question[i:i + 2] for i in range(max(0, len(question) - 1))}
        p_bigrams = {previous_question[i:i + 2] for i in range(max(0, len(previous_question) - 1))}
        overlap = len(q_bigrams & p_bigrams)
        score += min(4, overlap // 3)
    return score


def _candidate_summary(index: int, context: dict) -> str:
    question = str(context.get("question") or "未记录问题")
    filename = str(context.get("filename") or "")
    suffix = f"（{filename}）" if filename else ""
    return f"第{index + 1}次：{question}{suffix}"


def _ambiguous_error(candidates: list[tuple[int, dict]]) -> DataError:
    details = "；".join(_candidate_summary(index, context) for index, context in candidates[:5])
    more = "等" if len(candidates) > 5 else ""
    return DataError(
        "NOT_ANALYZABLE",
        f"历史分析引用不明确，匹配到多个候选：{details}{more}。请补充第几次查询、更具体的条件或文件名。",
    )


def resolve_history_reference(question: str, histories: list[dict], *,
                              file_id: str | None = None) -> dict | None:
    """Select one earlier analysis from this session, or raise a clear error.

    file_id, when supplied by an explicit table reference, restricts descriptive
    selection to that table. Ordinals and message ids still refer to the
    session-wide history and must resolve to the same table.
    """
    if not histories or not _history_like(question):
        if _history_like(question):
            raise DataError("NOT_ANALYZABLE", "当前会话没有可引用的历史分析，请先完成一次分析。")
        return None

    by_message = {str(item.get("message_id")): index for index, item in enumerate(histories)}
    ids = list(dict.fromkeys(_MESSAGE_ID_RE.findall(question)))
    if ids:
        matches = [by_message[item.lower()] for item in ids if item.lower() in by_message]
        if len(matches) != 1 or (file_id is not None and histories[matches[0]].get("file_id") != file_id):
            raise DataError("NOT_ANALYZABLE", "引用的历史消息不属于当前会话、指定数据表或标识无效，请重新指定。")
        selected = (matches[0], histories[matches[0]])
        return {
            "context": selected[1], "index": selected[0], "scope": history_scope(question),
            "message_id": selected[1].get("message_id"),
        }

    ordinal = _ORDINAL_ANALYSIS_RE.search(question)
    if ordinal:
        index = _ordinal_number(ordinal.group(1))
        if not 1 <= index <= len(histories):
            raise DataError("NOT_ANALYZABLE", f"当前会话只有 {len(histories)} 次可引用的历史分析，无法引用第 {index} 次。")
        context = histories[index - 1]
        if file_id is not None and context.get("file_id") != file_id:
            raise DataError("NOT_ANALYZABLE", "所引用的历史分析不属于当前明确指定的数据表。")
        return {
            "context": context, "index": index - 1, "scope": history_scope(question),
            "message_id": context.get("message_id"),
        }

    indices = [
        index for index, context in enumerate(histories)
        if file_id is None or context.get("file_id") == file_id
    ]
    if not indices:
        raise DataError("NOT_ANALYZABLE", "指定数据表没有可引用的历史分析。")
    scores = [
        (_history_score(
            question, histories[index],
            include_filename=file_id is None, include_question=file_id is None,
        ), index, histories[index])
        for index in indices
    ]
    best = max(score for score, _, _ in scores)
    recency = bool(re.search(r"(?:刚才|刚刚|上一次|上次|上一条|之前|前面|先前|较早|引用)", question))
    if best <= 0:
        if file_id is not None or recency:
            # "引用第二张表之前的分析" / "和上一次的统计结果比较" carries no
            # further descriptor; use the most recent eligible analysis.
            index = indices[-1]
            return {
                "context": histories[index], "index": index, "scope": history_scope(question),
                "message_id": histories[index].get("message_id"),
            }
        raise DataError("NOT_ANALYZABLE", "未找到与当前问题匹配的历史分析，请补充第几次查询或更具体的条件。")
    candidates = [(index, context) for score, index, context in scores if score == best]
    if len(candidates) > 1 and not recency:
        raise _ambiguous_error(candidates)
    index, context = candidates[-1]
    return {
        "context": context, "index": index, "scope": history_scope(question),
        "message_id": context.get("message_id"),
    }


def is_pure_history_reference(question: str, scope: str = "full") -> bool:
    if scope != "full":
        return False
    if _PURE_REFERENCE_CHANGE_RE.search(question):
        return False
    return bool(_PURE_REFERENCE_RE.match(question.strip()))


def latest_context_for_file(histories: list[dict], file_id: str) -> dict | None:
    for context in reversed(histories):
        if context.get("file_id") == file_id:
            return context
    return None


_RESULT_REFERENCE_RE = re.compile(
    r"(?:刚才|刚刚|上一次|上次|上一条|前面|之前|结果中|结果里|上一次结果|刚才结果|"
    r"上一次分析|前面结果|之前结果)"
)
_RESULT_RANK_RE = re.compile(
    r"(?:最高|最低|最大|最小|最多|最少|第一名|第1名|排名第一|排第一|排第1|第一(?!次))"
)
_RESULT_ACTION_RE = re.compile(
    r"(?:只看|只保留|统计|分析|查询|计算|列出|显示|查看|看看|进一步|按|分组|排列|"
    r"排序|筛选|过滤|换成|改成|比较|对比|使用|作为|加入|增加|添加|替换|去掉|删除|"
    r"取消|忽略|不要|在|各|地区|区域|销售|情况|分布|明细|排名|占比|趋势)"
)
_RESULT_VALUE_QUESTION_RE = re.compile(
    r"(?:是什么|是哪个|是哪一个|哪一个|哪个|是谁|多少|叫什么|为多少|是哪)"
)


def result_reference_request(question: str) -> dict | None:
    """Detect references such as "刚才最高的那个类别" or "上一次结果第一名"."""
    if not _RESULT_REFERENCE_RE.search(question) or not _RESULT_RANK_RE.search(question):
        return None
    direction = "min" if any(word in question for word in ("最低", "最小", "最少")) else "max"
    value_question = bool(
        _RESULT_VALUE_QUESTION_RE.search(question) or not _RESULT_ACTION_RE.search(question)
    )
    return {"direction": direction, "value_question": value_question}


def resolve_result_reference(context: dict, result: dict, request: dict) -> dict:
    """Resolve one top-ranked group from a stored aggregate result server-side.

    Only the single resolved field/value is returned for model context. Full
    rows never leave this function.
    """
    plan = context.get("plan") or {}
    aggregate = next(
        (step.get("arguments") or {} for step in plan.get("steps", [])
         if isinstance(step, dict) and step.get("tool") == "aggregate"),
        None,
    )
    if not aggregate:
        raise DataError("NOT_ANALYZABLE", "上一次结果不是聚合排名，无法确定性解析第一名。")
    groups = list(aggregate.get("group_by") or [])
    if len(groups) != 1:
        raise DataError(
            "NOT_ANALYZABLE",
            "上一次聚合结果不是单一分组维度，无法唯一确定第一名；请直接说明分组字段和值。",
        )
    columns = list(result.get("columns") or [])
    rows = list(result.get("rows") or [])
    field = groups[0]
    if field not in columns or not rows:
        raise DataError("NOT_ANALYZABLE", "上一次查询结果为空或缺少分组列，无法解析第一名。")
    value_column = "value" if "value" in columns else columns[-1]
    if value_column not in columns:
        raise DataError("NOT_ANALYZABLE", "上一次查询结果缺少指标列，无法解析第一名。")
    field_index = columns.index(field)
    value_index = columns.index(value_column)
    ranked = []
    for index, row in enumerate(rows):
        value = row[value_index] if value_index < len(row) else None
        if value is None:
            continue
        try:
            numeric = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise DataError("NOT_ANALYZABLE", "上一次查询结果不是数值排名，无法解析第一名。") from None
        ranked.append((numeric, index, row))
    if not ranked:
        raise DataError("NOT_ANALYZABLE", "上一次查询结果没有可比较的非空指标，无法解析第一名。")
    target = min(item[0] for item in ranked) if request.get("direction") == "min" else max(
        item[0] for item in ranked
    )
    winners = [item for item in ranked if item[0] == target]
    if len(winners) != 1:
        raise DataError("NOT_ANALYZABLE", "上一次查询结果存在并列第一名，无法唯一确定分组值，请明确指定。")
    row = winners[0][2]
    value = row[field_index] if field_index < len(row) else None
    if value is None:
        raise DataError("NOT_ANALYZABLE", "上一次查询结果的第一名分组值为空，无法作为筛选条件。")
    return {
        "field": field,
        "value": value,
        "direction": request.get("direction", "max"),
        "source_message_id": context.get("message_id"),
        "description": f"上一次查询结果中指标最{'低' if request.get('direction') == 'min' else '高'}"
                       f"的{field}",
    }


def unsupported_context_request(question: str) -> str | None:
    """Return a clear limitation instead of guessing for B-only analyses."""
    if re.search(
        r"(?:环比|同比|比[^，。？?]{0,12}?(?:月|年)[^，。？?]{0,12}?(?:增长|下降|增加|减少|高|低)|"
        r"增长了多少|下降了多少)",
        question,
    ):
        return (
            "当前对话入口尚未接入 B 模块的环比/同比、期间增长计算，不能凭空推断；"
            "请使用结构化分析接口 /api/sessions/{session_id}/analysis/comparison，"
            "或把需要的月份范围明确为单表筛选条件。"
        )
    if re.search(r"贡献(?:最大|最高|最多|率|分析)|哪些[^，。？?]{0,12}?贡献", question):
        return (
            "当前对话入口尚未接入 B 模块的变化贡献分析，不能把普通排名当作贡献结果；"
            "请使用 /api/sessions/{session_id}/analysis/contribution。"
        )
    if re.search(
        r"(?:按|改成|改为|换成|再按|使用)?(?:月份|按月|月度|每月)"
        r"[^，。？?]{0,10}?(?:统计|分析|汇总|分组|看|查看)|按月份",
        question,
    ):
        return (
            "当前对话入口尚未接入 B 模块的按月分组下钻，不能用按日分组结果冒充按月结果；"
            "请使用 /api/sessions/{session_id}/analysis/drilldown，或先明确按原始日期列分组。"
        )
    if re.search(
        r"(?:和|与|跟|同)?(?:上一次|上次|之前的?)(?:的)?(?:统计)?(?:结果|分析)"
        r"[^，。？?]{0,8}?(?:进行)?(?:比较|对比)|"
        r"(?:比较|对比)[^，。？?]{0,8}?(?:上一次|上次)",
        question,
    ):
        return (
            "当前对话入口不支持对两次历史查询结果做逐项比较；"
            "可以明确重新执行一次历史分析，或说明需要比较的指标与范围。"
        )
    return None


def is_pure_file_switch(question: str, files: list[dict], explicit: list[dict]) -> bool:
    if not explicit:
        return False
    text = question.strip()
    for file in explicit:
        name = str(file.get("filename") or "")
        if name:
            text = text.replace(name, " ")
            text = text.replace(name.lower(), " ")
    text = _FILE_REFERENCE_STRIP_RE.sub(" ", text)
    text = _FILE_SWITCH_VERB_RE.sub(" ", text)
    text = re.sub(r"(?:请|帮我|一下|吧|这张|那张|这|那|的)", " ", text)
    text = re.sub(r"[\s，,。.；;！!、?？]+", "", text)
    return not text or not _FILE_ANALYSIS_ACTION_RE.search(text)


def filter_only_context(context: dict) -> dict:
    result = dict(context)
    result["plan"] = None
    result["confirmed"] = {}
    result["scope"] = "filters"
    result["metric"] = None
    result["group_by"] = []
    result["sort"] = None
    result["limit"] = None
    result["select_fields"] = []
    result["filter_sources"] = [
        {**item, "source": "inherited"} for item in context.get("filters", [])
        if isinstance(item, dict)
    ]
    return result


def context_for_model(context: dict | None) -> dict | None:
    if not context:
        return None
    result = {
        "question": context.get("question"),
        "scope": context.get("scope", "full"),
        "filters": [dict(item) for item in context.get("filters", []) if isinstance(item, dict)],
    }
    if context.get("scope", "full") == "filters":
        result["plan"] = None
        result["confirmed"] = {}
    else:
        result["plan"] = context.get("plan")
        result["confirmed"] = dict(context.get("confirmed", {}))
    reference = context.get("result_reference")
    if isinstance(reference, dict):
        result["result_reference"] = {
            key: reference[key] for key in ("field", "value", "direction", "description")
            if key in reference
        }
    return result


def apply_explicit_plan_changes(plan: dict, question: str) -> dict:
    """Apply only unambiguous current-question changes to a proposed plan.

    Semantic operations such as adding a filter value or changing the measure
    remain the planner's responsibility. This layer is deliberately limited to
    removals and a few explicit aggregate/sort commands.
    """
    if not isinstance(plan, dict) or plan.get("status") != "ready":
        return plan
    steps = [
        {"tool": step.get("tool"), "arguments": dict(step.get("arguments") or {})}
        for step in plan.get("steps", []) if isinstance(step, dict)
    ]
    changed = False

    clear_filters = bool(re.search(
        r"(?:忽略|清除|清空|取消|去掉|移除)(?:之前|前面|已有|当前|所有|全部)?(?:的)?(?:全部)?"
        r"(?:筛选条件|筛选|过滤条件|过滤)", question,
    ))
    if clear_filters:
        steps = [step for step in steps if step.get("tool") != "filter"]
        changed = True

    if not clear_filters:
        target_fields = []
        for match in re.finditer(
            r"(?:取消|不限制|去掉|移除|不要)(?:对)?"
            r"(?P<field>[^，。？?\s]{1,16}?)(?:的)?(?:限制|筛选|条件|了)",
            question,
        ):
            field = match.group("field").strip()
            if field and not any(word in field for word in ("之前", "前面", "已有", "全部", "所有")):
                target_fields.append(field)
        if target_fields:
            kept = []
            for step in steps:
                if step.get("tool") == "filter":
                    field = str((step.get("arguments") or {}).get("field") or "")
                    if any(target in field or field in target for target in target_fields):
                        changed = True
                        continue
                kept.append(step)
            steps = kept

    if re.search(r"(?:不要|不用|不需要|取消|去掉|移除|不做)(?:再)?分组|分组(?:取消|去掉|移除)|不分组", question):
        for step in steps:
            if step.get("tool") == "aggregate" and (step.get("arguments") or {}).get("group_by"):
                step["arguments"]["group_by"] = []
                changed = True
        # With no grouping, only the aggregate value column remains sortable.
        if any(step.get("tool") == "aggregate" for step in steps):
            if any(step.get("tool") == "sort" and (step.get("arguments") or {}).get("field") != "value"
                   for step in steps):
                steps = [step for step in steps if step.get("tool") != "sort"]
                changed = True

    if re.search(
        r"显示全部(?:结果|数据)?|全部显示|不要限制(?:结果|数量|条数)?|"
        r"取消(?:结果|数量|条数)?限制|去掉(?:结果|数量|条数)?限制|不限制(?:结果|数量|条数)",
        question,
    ):
        if any(step.get("tool") == "limit" for step in steps):
            steps = [step for step in steps if step.get("tool") != "limit"]
            changed = True

    aggregate = next((step for step in steps if step.get("tool") == "aggregate"), None)
    if aggregate is not None:
        args = aggregate["arguments"]
        if re.search(r"(?:改成|改为|换成|变成)(?:使用|按)?(?:平均值?|均值)", question) and args.get("operation") in {"sum", "avg", "max", "min"}:
            if args.get("operation") != "avg":
                args["operation"] = "avg"
                changed = True
        if re.search(r"(?:改成|改为|换成|变成)(?:求和|合计|总和|总计)", question) and args.get("operation") in {"sum", "avg", "max", "min"}:
            if args.get("operation") != "sum":
                args["operation"] = "sum"
                changed = True
        if "按金额" in question and ("从高到低" in question or "降序" in question or "从低到高" in question or "升序" in question):
            measure = str(args.get("measure") or "")
            if "金额" in measure:
                direction = "asc" if ("从低到高" in question or "升序" in question) else "desc"
                steps = [step for step in steps if step.get("tool") != "sort"]
                sort_step = {"tool": "sort", "arguments": {"field": "value", "direction": direction}}
                limit_index = next((i for i, step in enumerate(steps) if step.get("tool") == "limit"), len(steps))
                steps.insert(limit_index, sort_step)
                changed = True
    if not changed:
        return plan
    result = dict(plan)
    result["steps"] = steps
    return result


def compatible_with_schema(context: dict, schema) -> bool:
    types = {column.name: column.type.upper() for column in schema.columns}
    for item in context.get("filters", []) or []:
        if not isinstance(item, dict) or item.get("field") not in types:
            return False
    plan = context.get("plan")
    if not isinstance(plan, dict):
        # A filters-only context only needs its filter fields to exist.
        return True
    produced = {"value"}
    for step in plan.get("steps", []) if isinstance(plan, dict) else []:
        if not isinstance(step, dict):
            return False
        tool = step.get("tool")
        args = step.get("arguments") or {}
        if tool == "filter":
            if args.get("field") not in types:
                return False
        elif tool == "select":
            if any(name not in types for name in args.get("fields", [])):
                return False
            produced.update(args.get("fields", []))
        elif tool == "calculate_duration":
            if args.get("start") not in types or args.get("end") not in types:
                return False
            produced.update(("duration_seconds", "duration_date"))
        elif tool == "aggregate":
            if args.get("measure") not in types or any(name not in types for name in args.get("group_by", [])):
                return False
            produced.update(args.get("group_by", []))
            produced.add("value")
        elif tool == "sort":
            if args.get("field") not in produced | set(types):
                return False
        elif tool == "limit":
            continue
        else:
            return False
    return True


def _field_type(schema, name: str) -> str:
    for column in schema.columns:
        if column.name == name:
            return column.type.upper()
    return ""


def _filter_sources(question: str, filters: list[dict], parent: dict | None,
                    result_reference: dict | None = None) -> list[dict]:
    parent_filters = parent.get("filters", []) if isinstance(parent, dict) else []
    inherited = {
        (item.get("field"), str(item.get("value")))
        for item in parent_filters if isinstance(item, dict)
    }
    referenced = None
    if isinstance(result_reference, dict) and "field" in result_reference and "value" in result_reference:
        referenced = (str(result_reference["field"]), str(result_reference["value"]))
    result = []
    for item in filters:
        value = str(item.get("value")) if isinstance(item, dict) else ""
        pair = (item.get("field"), value) if isinstance(item, dict) else None
        if referenced is not None and pair == referenced:
            source = "result_reference"
        elif pair in inherited and value not in question:
            source = "inherited"
        else:
            source = "current"
        result.append({**item, "source": source})
    return result


def _confirmed_sources(confirmed: dict, parent: dict | None) -> dict:
    parent_confirmed = parent.get("confirmed", {}) if isinstance(parent, dict) else {}
    return {
        key: "inherited" if parent_confirmed.get(key) == value else "current"
        for key, value in confirmed.items()
    }


def build_context(
    *, message_id: str, question: str, file_id: str, filename: str, sheet: str | None,
    schema, plan: dict, confirmed: dict, parent_context: dict | None = None,
    relation: str = "standalone", referenced_message_id: str | None = None,
    last_request_file_id: str | None = None, scope: str = "full",
    result_reference: dict | None = None,
) -> dict:
    steps = plan.get("steps", []) if isinstance(plan, dict) else []
    filters = [dict(step.get("arguments") or {}) for step in steps if step.get("tool") == "filter"]
    filters = [item for item in filters if isinstance(item, dict)]
    selects = next(
        (list((step.get("arguments") or {}).get("fields") or []) for step in steps if step.get("tool") == "select"),
        [],
    )
    aggregate = next(
        (step.get("arguments") or {} for step in steps if step.get("tool") == "aggregate"),
        None,
    )
    sort = next(
        (step.get("arguments") for step in steps if step.get("tool") == "sort"),
        None,
    )
    limit = next(
        (step.get("arguments") for step in steps if step.get("tool") == "limit"),
        None,
    )
    duration = next(
        (step.get("arguments") for step in steps if step.get("tool") == "calculate_duration"),
        None,
    )
    date_fields = {
        column.name for column in schema.columns if column.type.upper() in ("DATE", "TIMESTAMP")
    }
    time_filters = [item for item in filters if item.get("field") in date_fields]
    group_by = list(aggregate.get("group_by", [])) if isinstance(aggregate, dict) else []
    time_granularity = None
    if "duration_date" in group_by:
        time_granularity = "day"
    elif any(name in date_fields for name in group_by):
        time_granularity = "date"
    metric = None
    if isinstance(aggregate, dict):
        metric = {
            "field": aggregate.get("measure"),
            "operation": aggregate.get("operation"),
            "measure_kind": aggregate.get("measure_kind"),
        }
    parent_id = parent_context.get("message_id") if isinstance(parent_context, dict) else None
    return {
        "version": CONTEXT_VERSION,
        "message_id": message_id,
        "question": question,
        "file_id": file_id,
        "filename": filename,
        "sheet": sheet,
        "intent": "aggregate" if isinstance(aggregate, dict) else "detail",
        "plan": {"status": "ready", "steps": [
            {"tool": step.get("tool"), "arguments": dict(step.get("arguments") or {})}
            for step in steps
        ]},
        "confirmed": dict(confirmed),
        "filters": filters,
        "filter_sources": _filter_sources(question, filters, parent_context, result_reference),
        "confirmed_sources": _confirmed_sources(dict(confirmed), parent_context),
        "metric": metric,
        "select_fields": selects,
        "group_by": group_by,
        "sort": sort,
        "limit": limit,
        "time_range": time_filters or None,
        "time_granularity": time_granularity,
        "time_duration": dict(duration) if isinstance(duration, dict) else None,
        "relation": relation,
        "scope": scope,
        "parent_message_id": parent_id,
        "referenced_message_id": referenced_message_id,
        "last_request_file_id": last_request_file_id,
    }
