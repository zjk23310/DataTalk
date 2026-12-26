"""Local Chinese intent and scope resolution for B's single-table analysis tools."""

import calendar
import re

from pydantic import ValidationError

from .analysis import Analysis, AnalysisInput, ComparisonInput, ContributionInput, DrilldownInput
from .analysis_api import run_analysis
from .conversation_context import CONTEXT_VERSION
from .errors import DataError

_REQUESTS = {
    "overview": AnalysisInput, "comparison": ComparisonInput,
    "contribution": ContributionInput, "drilldown": DrilldownInput,
}
_OVERVIEW = re.compile(r"概览|概况|概述|数据质量|缺失(?:值|率|情况)|重复(?:值|率|行|记录)|数值分布|直方图|描述性统计|基本统计|数据的?整体情况")
_MONTHLY = re.compile(r"按(?:自然)?月份?|每(?:个)?月|逐月|月度|各月|分月")
_PERIOD = re.compile(r"同比|环比|上个?月|去年同期|去年同月|变化率|增长率|变化量|增长了多少|下降了多少")
_MONTH = re.compile(r"(?<!\d)(?:(\d{4})\s*(?:年|[-/])\s*(\d{1,2})(?!\d)\s*(?:月份?)?|(\d{1,2})\s*月份?)")
_DRILL = re.compile(r"下钻|钻取|细分|进一步(?:查看|看|按|分析)|展开到")
_COMPOSITION = re.compile(r"构成|占比|组成|份额|饼图")
_ALIASES = {
    "销售额": ("订单金额", "销售金额", "金额"), "销售总额": ("订单金额", "销售金额", "销售额", "金额"),
    "金额": ("订单金额", "销售金额"), "地区": ("销售地区", "区域"),
    "区域": ("销售地区", "地区"), "类别": ("商品类别", "品类"), "品类": ("商品类别", "类别"),
    "商品名": ("商品名称",), "日期": ("订单日期", "销售日期"),
}
_OPS = {"平均": "avg", "均值": "avg", "最大值": "max", "最小值": "min",
        "合计": "sum", "总额": "sum", "求和": "sum", "总和": "sum", "总计": "sum",
        "记录数": "count", "订单数量": "count", "订单数": "count", "订单量": "count",
        "行数": "count", "计数": "count"}
_LABELS = {"sum": "合计", "avg": "平均值", "count": "计数", "min": "最小值", "max": "最大值"}


def action_for(text: str, parent: dict | None) -> str | None:
    """Route explicit intents first, then short edits of a previous analysis."""
    if _OVERVIEW.search(text):
        return "overview"
    if "贡献" in text:
        return "contribution"
    if _PERIOD.search(text) or (len(_MONTH.findall(text)) == 2 and "比" in text):
        return "comparison"
    if _DRILL.search(text) or _COMPOSITION.search(text):
        return "drilldown"
    if _MONTHLY.search(text):
        # The drilldown API has no sort operation. An ordered aggregation
        # can instead compose a calendar field, aggregate and sort.
        if re.search(r"排序|升序|降序|从高到低|从低到高|从早到晚|从晚到早", text):
            return None
        return "drilldown"
    previous = (parent or {}).get("analysis_action")
    if previous and previous != "overview":
        if previous == "contribution" and re.search("改按|换成按|按.+拆分", text):
            return previous
        if re.search(r"按.+|各.+(?:情况|分布)", text):
            return "drilldown"
        if re.search(r"只看|只保留|改成|改为|换成|换到|取消|去掉|不限|清空|忽略|呢[？?。]?$", text) or _MONTH.search(text):
            return previous
    return None


class ChoiceRequired(Exception):
    def __init__(self, key, prompt, options):
        self.key, self.prompt, self.options = key, prompt, options


def _reject(message):
    raise DataError("NOT_ANALYZABLE", message)


def _choose(answers, key, prompt, values, *, allow_single=True):
    values = list(dict.fromkeys(values))
    if not values or len(values) > 60:
        _reject(prompt + " 请在问题中直接写明。")
    if len(values) == 1 and allow_single:
        return values[0]
    if key not in answers:
        raise ChoiceRequired(key, prompt, {v: v for v in values})
    if answers[key] not in values:
        _reject("原有选项已失效，请重新提问。")
    return answers[key]


def _field_names(types):
    """Resolve exact column names first. Aliases must have one unambiguous target."""
    fields = {name: name for name in types}
    for word, candidates in _ALIASES.items():
        matches = [c for c in candidates if c in types]
        if len(matches) == 1:
            fields.setdefault(word, matches[0])
    return fields


def _mentions(text, types):
    fields = _field_names(types)
    names = sorted(fields, key=len, reverse=True)
    return [(m[0], fields[m[0]]) for m in re.finditer("|".join(map(re.escape, names)), text)]


# After extracting columns, periods and explicit conditions, only connective
# words and supported actions may remain. Never silently substitute an old
# measure for a new, unknown one (e.g. 利润 when the context says 订单金额).
_CONNECTORS = re.compile(
    r"请问|请|帮我|麻烦|给我|提供|生成|一份|当前|本期|当月|这个|这张|这份|该表|数据表|数据|表格|全表|全部|所有|"
    r"订单|销售情况|发生|总共|看看|看一下|只看|只保留|仅看|查看|看|一下|想知道|计算|统计|分析|展示|显示|"
    r"变化|增长|增加|减少|下降|涨幅|降幅|差额|增量|影响|最大|最高|最多|较大|最小|最低|各个|哪些|哪个|"
    r"贡献|拆分|分解|趋势|情况|如何|怎么样|分别|多少|是|结果|刚才|上一次|上次|之前|那|继续|改成|改为|"
    r"换成|换到|进一步|分组|对比|相比|比较|汇总|维度|非空|筛选条件|忽略|清空|取消|基于|以上|"
    r"第(?:\d+|[一二三四五六七八九十]+)(?:次|轮)(?:查询|分析)?|使用|按照|根据|分布|口径|改按|"
    r"比起|比率|来看|来算|给出|上升|降低|具体|能否|能不能|可以|本月|当期|主要|来源|分别|进行|进一步|"
    r"[的了各按再呢吧吗从到在与和比将分及有对、，。！？,.:：;；!?？\s]"
)


def _check_terms(text, mentions):
    for word, _ in mentions:
        text = text.replace(word, "")
    for pattern in (_MONTH, _MONTHLY, _PERIOD, _DRILL, _COMPOSITION):
        text = pattern.sub("", text)
    for word in ("贡献率", "平均值", *_OPS):
        text = text.replace(word, "")
    if _CONNECTORS.sub("", text):
        _reject("无法完整识别指标、字段或筛选条件，请使用表中列名，筛选可写成“字段=值，按维度下钻”。")


def _period(text, analysis, date_field, old_month, previous_mode, answers, compare):
    matches = list(_MONTH.finditer(text))
    if len(matches) > 2 or (len(matches) > 1 and not compare):
        _reject("请一次指定一个本期月份。")
    parts = [(m[1], int(m[2] or m[3])) for m in matches]
    if any(not 1 <= n <= 12 for _, n in parts):
        _reject("月份必须为 1 至 12 月。")
    if parts:
        year, number = parts[0]
        if not year and old_month:
            year = old_month[:4]
        if year:
            month = f"{year}-{number:02d}"
        else:
            months = analysis.available_months(date_field)
            years = {m[:4] for m in months}
            if len(years) == 1:
                month = f"{next(iter(years))}-{number:02d}"
            else:
                month = _choose(answers, "analysis_month", "请选择本期月份（含年份）。",
                                [m for m in months if m.endswith(f"-{number:02d}")], allow_single=False)
    elif old_month:
        month = old_month
    elif compare:
        month = _choose(answers, "analysis_month", "请选择本期月份（YYYY-MM）。",
                        analysis.available_months(date_field), allow_single=False)
    else:
        return None, None
    if not compare:
        return month, None
    modes = set()
    if re.search("环比|上个?月", text):
        modes.add("mom")
    if re.search("同比|去年同期|去年同月", text):
        modes.add("yoy")
    if len(parts) == 2:
        if not re.search("比|对比|相比|与|和", text[matches[0].end():matches[1].start()]):
            _reject("请明确本期和基期，例如 2026年2月比1月。")
        y, m = map(int, month.split("-"))
        by, bm = parts[1]
        if not by and bm == m and "yoy" not in modes:
            _reject("同月对比请注明基期年份或明确同比。")
        diff = 12 * (y - int(by or (y - (bm >= m)))) + m - bm
        if diff not in (1, 12):
            _reject("只支持本月与上月环比，或与上年同月同比。")
        modes.add("mom" if diff == 1 else "yoy")
    if len(modes) > 1:
        _reject("比较口径冲突，请一次选择环比或同比。")
    mode = next(iter(modes), previous_mode)
    if not mode:
        choice = _choose(answers, "analysis_comparison", "需要按什么口径计算变化？", ["环比", "同比"])
        mode = "mom" if choice == "环比" else "yoy"
    return month, mode


def _metric(text, types, mentions, previous, answers):
    measures = list(dict.fromkeys(name for _, name in mentions if types[name] == "number"))
    ops = {_OPS[k] for k in _OPS if k in text}
    if len(ops) > 1 or len(measures) > 1:
        _reject("请一次指定一个指标和一种聚合方式。")
    if "count" in ops:
        if "非空" in text or "计数" in text:
            fields = list(dict.fromkeys(n for _, n in mentions))
            if len(fields) != 1:
                _reject("请明确要计数的单个非空字段，或使用记录数。")
            return "count", fields[0]
        return "count", None
    field = measures[0] if measures else previous.get("field")
    if not field and previous.get("operation") == "count" and not ops:
        return "count", None
    if not field:
        field = _choose(answers, "analysis_measure", "请选择要统计的数值字段。",
                        [n for n, t in types.items() if t == "number"], allow_single=False)
    operation = next(iter(ops), None)
    if not operation and field == previous.get("field") and not any(
        word in text for word in ("销售额", "销售总额")
    ):
        operation = previous.get("operation")
    if not operation and re.search("销售额|金额|销售数量|销售总额", text):
        operation = "sum"
    if not operation:
        label = _choose(answers, "analysis_operation", "请选择统计方式。", ["合计", "平均值", "最大值", "最小值"])
        operation = next(key for key, value in _LABELS.items() if value == label)
    if operation not in _LABELS or previous.get("measure_kind") == "duration" or "时长" in field:
        _reject("该分析不支持去重计数、派生时长或单位换算，请明确选择原表中的可用指标。")
    return operation, field


def _filters(text, types, parent, answers):
    """Extract explicit conditions, leaving fields for metric/dimension resolution."""
    filters = [dict(f) for f in parent.get("filters", [])]
    if re.search("忽略.*筛选|清空.*筛选|取消全部筛选|全部订单|所有订单|全表", text):
        filters = []
    previous_groups = parent.get("group_by") or []
    strings = [n for n, kind in types.items() if kind == "string"]

    added = {}

    def add(name, value, operator="eq"):
        if name not in types:
            _reject("未找到指定的筛选字段，请使用原表列名。")
        if name in added and added[name] != (operator, value):
            _reject("请一次指定同一字段的一个筛选条件。")
        added[name] = (operator, value)
        filters[:] = [f for f in filters if f["field"] != name]
        filters.append({"field": name, "operator": operator, "value": value})

    reference = parent.get("result_reference")
    if reference:
        if reference["field"] == (parent.get("analysis_scope") or {}).get("month_field"):
            add(reference["field"], str(reference["value"])[:7], "month")
        else:
            add(reference["field"], reference["value"])
        text = re.sub(r"只看(?:刚才|上一次)(?:结果中的?)?(?:最高|最低|第一名)的?(?:那个)?(?:类别|地区|月份?)?", "", text)

    operators = {"等于": "eq", "为": "eq", "=": "eq", "大于": "gt", "小于": "lt",
                 "不小于": "gte", "不大于": "lte", ">=": "gte", "<=": "lte", ">": "gt", "<": "lt"}
    for alias, field in _mentions(text, types):
        match = re.search(re.escape(alias) + r"\s*(不小于|不大于|等于|为|大于|小于|>=|<=|=|>|<)\s*"
                          r"([^，,。；;？?\s]+?)(?=的|按|再|下钻|环比|同比|[，,。；;？?\s]|$)", text)
        if match:
            add(field, match[2], operators[match[1]])
            text = text.replace(match[0], "")
        cancel = re.search(r"(?:取消|去掉|不限(?:制)?)" + re.escape(alias) + r"(?:筛选|限制|条件)?", text)
        if cancel:
            filters = [f for f in filters if f["field"] != field]
            text = text.replace(cancel[0], "")
    statuses = re.findall("已完成|已取消|已退款|未完成|待付款", text)
    if len(set(statuses)) > 1:
        _reject("请一次指定一种订单状态。")
    if statuses:
        add("订单状态", statuses[0])
        text = text.replace(statuses[0], "")
    for label in re.findall(r"华[东南北中]|西[南北]|东北", text):
        region = _choose(answers, "analysis_region", "请选择地区字段。",
                         [n for n in strings if "地区" in n or "区域" in n])
        add(region, label)
        text = re.sub(r"(?:只看|仅看)?" + label + r"(?:地区|区域)?", "", text)
    # Natural labels may be supplied without a column when drilling into a
    # single group. With multiple candidate columns require an explicit choice.
    bare = re.search(r"(?:只看|只保留|仅看|进一步查看|下钻到)(?!按|各|到)([^，,。；;？?\s]+?)"
                     r"(?=在各|按|再|下钻|环比|同比|的销售|的订单|[，,。；;？?\s]|$)", text)
    if bare:
        value = bare[1].rstrip("的")
        if (value and not _MONTH.search(value) and value not in types and value not in _ALIASES and
                value not in ("订单", "本期", "当月", "基期", "上月", "各", "每月")):
            suffixes = [(alias, n) for alias, n in _field_names(types).items()
                        if n in strings and value.endswith(alias) and value != alias]
            if suffixes:
                alias, name = max(suffixes, key=lambda item: len(item[0]))
                value = value[:-len(alias)]
            else:
                candidates = [n for n in previous_groups if n in strings]
                name = _choose(answers, "analysis_filter", f"“{value}”对应哪个字段？", candidates or strings)
            add(name, value)
            text = text.replace(bare[0], "")
    return filters, text


def _whole_month(filters, field):
    """Recognize only complete calendar months in a previous Agent range."""
    bounds = [f for f in filters if f["field"] == field]
    if len(bounds) == 1 and bounds[0]["operator"] == "month":
        return bounds[0]["value"]
    if len(bounds) == 2:
        values = {f["operator"]: str(f["value"]) for f in bounds}
        start = values.get("gte", "")
        if re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])-01", start):
            y, m = int(start[:4]), int(start[5:7])
            end = f"{start[:7]}-{calendar.monthrange(y, m)[1]}"
            following = f"{y + (m == 12):04d}-{m % 12 + 1:02d}-01"
            if values.get("lte") == end or values.get("lt") == following:
                return start[:7]
    if bounds:
        _reject("原有日期筛选与自然月范围冲突，请先取消日期限制。")


def _prepare(analysis: Analysis, action, text, file_id, parent, answers):
    types = analysis.types
    if re.search(r"去重计数|人数|去重人数|前\s*[一二三四五六七八九十\d]|top\s*\d|季度|按周|最近|今年|本年|预测|原因|为什么|剔除|不含|排除", text, re.I):
        _reject("所要求的范围或计算方式超出当前单表分析能力，请明确一个指标、自然月和筛选条件。")
    if action == "overview":
        if _MONTH.search(text) or re.search(r"只看|筛选|仅看|已完成|已取消|为|等于|[=<>]|环比|同比|贡献|下钻|华[东南北中]|西[南北]|东北", text):
            _reject("数据概览只统计当前整张表，不能附加筛选或其他分析要求。")
        return AnalysisInput(file_id=file_id)
    if parent.get("limit") or parent.get("time_duration"):
        _reject("不能将带数量限制或派生时长的分析当作全表统计，请先重新开始分析。")
    prior = parent.get("analysis_scope") or {}
    # When a prior result is described before a requested modification,
    # its dimensions identify the parent, not additional output columns.
    text = re.sub(r"^将?(?:刚才|上一次|之前).{0,40}?结果(?:改成|改为|换成)", "", text)
    filters, remaining = _filters(text, types, parent, answers)
    mentions = _mentions(remaining, types)
    _check_terms(remaining, mentions)
    operation, field = _metric(remaining, types, mentions, parent.get("metric") or {}, answers)
    if action == "contribution" and operation not in ("sum", "count"):
        _reject("变化贡献只支持合计和计数，不能拆分均值或极值。")
    strings = [n for n, kind in types.items() if kind == "string"]
    groups = list(dict.fromkeys(n for _, n in mentions if n in strings and n != field))
    dates = list(dict.fromkeys(n for _, n in mentions if types[n] == "date"))
    compare = action in ("comparison", "contribution")
    monthly = bool(_MONTHLY.search(text))
    date = prior.get("date_field") or prior.get("month_field")
    old_month = prior.get("month") if not monthly else None
    if not compare and re.search("全部订单|所有订单|全表", text):
        old_month = None
    filtered_dates = {f["field"] for f in filters if types.get(f["field"]) == "date"}
    if not date and len(filtered_dates) == 1:
        date = next(iter(filtered_dates))
    if compare or monthly or _MONTH.search(text) or old_month:
        date = _choose(answers, "analysis_date", "请选择日期字段。",
                       dates or ([date] if date else [n for n, t in types.items() if t == "date"]))
        old_month = _whole_month(filters, date) or old_month
        month, mode = _period(text, analysis, date, old_month, prior.get("comparison"), answers, compare)
        filters = [f for f in filters if f["field"] != date]
        if not compare and month:
            filters.append({"field": date, "operator": "month", "value": month})
    scope = dict(file_id=file_id, operation=operation, measure=field, filters=filters)
    if compare:
        scope.update(date_field=date, month=month, comparison=mode)
        if action == "comparison":
            if groups:
                _reject("月度对比只返回整体变化。要分组拆解，请指定变化贡献维度。")
            return ComparisonInput(**scope)
        if len(groups) > 1:
            _reject("贡献分析一次只能按一个维度拆分。")
        previous = parent.get("group_by") or []
        dimension = _choose(answers, "analysis_dimension", "请选择贡献拆分维度。",
                            groups or [n for n in previous if n in strings] or strings)
        return ContributionInput(**scope, dimension=dimension)
    if monthly:
        groups.insert(0, date)
    elif not groups and dates and not _MONTH.search(text):
        groups = dates
    if not groups:
        groups = prior.get("group_by") or [
            _choose(answers, "analysis_dimension", "请选择下钻分组维度。", strings)
        ]
        if prior.get("month_field") in groups:
            monthly = True
    return DrilldownInput(**scope, group_by=groups, month_field=date if monthly else None)


def _present(result, action, question=""):
    """Keep B's exact numbers and SQL alongside the existing chat table contract."""
    scope = result["scope"]
    result["analysis_action"] = action
    result["sql"] = ";\n".join(result["sql_statements"])
    result["filters"] = [f"{f['field']} {f['operator']} {f.get('value')}" for f in scope.get("filters", [])]
    if action == "overview":
        keys = ("name", "type", "missing_count", "missing_rate", "distinct_count", "min", "max", "sum", "mean",
                "label_zh", "description")
        result["columns"] = ["字段", "类型", "缺失数", "缺失率", "不同值数", "最小值", "最大值", "合计", "均值",
                             "中文参考名", "字段说明"]
        result["rows"] = [[field.get(key) for key in keys] for field in result["fields"]]
        summary = result["summary"]
    else:
        metric = (scope["measure"] or "记录") + _LABELS[scope["operation"]]
        if action == "drilldown":
            group_names = [
                f"{name}（按月）" if name == scope.get("month_field") else name
                for name in scope["group_by"]
            ]
            summary = (
                f"按{'、'.join(group_names)}分组，统计{metric}；"
                f"筛选匹配 {result['row_count']} 条记录，生成 {len(result['rows'])} 行结果。"
            )
        else:
            before, after = result["baseline"], result["current"]
            label = "同比" if scope["comparison"] == "yoy" else "环比"
            summary = f"{metric}，{after['start'][:7]} 对比 {before['start'][:7]}（{label}）。"
            if action == "comparison":
                result["columns"] = ["基期", "基期值", "本期", "本期值", "变化量", "变化率"]
                result["rows"] = [[before["start"][:7], before["value"], after["start"][:7],
                                   after["value"], result["change"], result["change_rate"]]]
            else:
                summary += "按变化量绝对值降序排列，贡献率按净变化计算。"
            if result["change"] is not None:
                summary += f"变化量 {result['change']}。"
            if result["change_rate"] is not None:
                summary += f"变化率 {result['change_rate']:.2%}。"
    result["summary"] = summary
    result["message"] = " ".join(filter(None, [result.get("message"), *result["warnings"]]))
    if action != "drilldown":
        result["chart_type"] = "table"
    elif (
        _COMPOSITION.search(question)
        and not result["scope"].get("month_field")
        and len(result["scope"].get("group_by") or []) == 1
    ):
        result["chart_type"] = "pie"


def answer_analysis(session_id, file_id, question, action, wrapper, answers, *, replay=False):
    """Build a typed request from server-held state, never from a client plan."""
    parent = wrapper.get("parent_context") or {}
    if parent and parent["file_id"] != file_id:
        raise DataError("INVALID_ARGUMENT", "上下文与目标表不一致。", 409)
    if wrapper.get("scope") == "filters":
        parent = {"filters": parent.get("filters", [])}
    if wrapper.get("result_reference"):
        parent = {**parent, "result_reference": wrapper["result_reference"]}

    def prepare(analysis):
        if replay:
            return _REQUESTS[action].model_validate(parent["analysis_scope"])
        return _prepare(analysis, action, question, file_id, parent, answers)

    try:
        result = run_analysis(session_id, file_id, prepare)
    except ValidationError:
        _reject("分析范围无效，请检查月份、筛选条件及分组字段（最多三个）。")
    _present(result, action, question)
    return result


def analysis_context(result, message_id, question, wrapper, answers):
    scope = result["scope"]
    parent = wrapper.get("parent_context") or {}
    groups = scope.get("group_by") or ([scope["dimension"]] if "dimension" in scope else [])
    return {
        "version": CONTEXT_VERSION, "message_id": message_id, "question": question,
        "file_id": result["file_id"], "filename": result["source"], "sheet": result["sheet"],
        "analysis_action": result["analysis_action"], "analysis_scope": scope,
        "intent": result["analysis_action"], "plan": None, "confirmed": dict(answers),
        "metric": ({"field": scope["measure"], "operation": scope["operation"], "measure_kind": "other"}
                   if "operation" in scope else None),
        "filters": scope.get("filters", []), "group_by": groups,
        "time_granularity": "month" if scope.get("month_field") or scope.get("month") else None,
        "relation": wrapper["relation"], "parent_message_id": parent.get("message_id"),
        "referenced_message_id": wrapper.get("referenced_message_id"),
        "last_request_file_id": wrapper.get("last_request_file_id"),
    }
