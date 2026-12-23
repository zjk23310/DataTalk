"""Conservative boundary checks for questions on two-file sessions."""

from __future__ import annotations

import re

from .errors import DataError

_TWO_FILE_PHRASES = (
    "两个表", "两张表", "两份表", "二张表", "两表", "双表",
    "两个文件", "两份文件", "这两份文件", "这两个文件",
    "两份数据", "这两份数据", "两个数据集", "两份数据集",
    "两个csv", "两份csv", "两张csv", "这两份csv", "这两个csv",
    "两个数据表", "两份数据表", "两张数据表", "这两张表", "这两个表",
    "这两张数据表", "这两个数据表",
)
_PRIMARY_PHRASES = (
    "第一份", "第一份文件", "第一个文件", "第一份csv", "第一个csv", "第一张表", "第一份表",
    "第一个表", "第一表", "第一份数据", "第一个数据", "主文件", "主表",
    "primaryfile", "primarytable", "primarycsv", "firstfile", "firsttable", "firstcsv",
)
_SECONDARY_PHRASES = (
    "第二份", "第二份文件", "第二个文件", "第二份csv", "第二个csv", "第二张表", "第二份表",
    "第二个表", "第二表", "第二份数据", "第二个数据", "第二份数据集", "第二个数据集",
    "副文件", "副表", "另一份文件", "另一个文件", "另一份csv", "另一个csv",
    "另一张表", "另一个表", "另一表", "另一份数据", "另一个数据",
    "secondaryfile", "secondarytable", "secondarycsv",
    "secondfile", "secondtable", "secondcsv",
    "otherfile", "othertable", "othercsv",
)
_SECONDARY_EXPLICIT_PHRASES = tuple(
    phrase for phrase in _SECONDARY_PHRASES if phrase != "第二份"
)
_TWO_FILE_EN = re.compile(
    r"\b(?:two|both|these\s+two|the\s+two)\s+"
    r"(?:tables?|csvs?(?:\s+files?)?|files?|data\s*sets?|datasets?)\b",
    re.IGNORECASE,
)
# Restrict modifiers to common upload/selection wording so that comparisons
# between two product categories or regions are not treated as two files.
_TWO_UPLOADED_FILES = re.compile(
    r"(?:这|那)?两(?:个|份|张)(?:(?:刚刚|刚|新|已|之前|最近))?"
    r"(?:上传|导入|选择|选中|提供)(?:的)?(?:csv|文件|表|数据(?:集|表)?)"
)
_AMBIGUOUS_SECOND = re.compile(r"第二份(?:的|里|中|是多少|有多少|呢|[？?，,。.!！]|$)")


def _mentions_filename(text: str, name: str, other: str) -> bool:
    if not name:
        return False
    probe = text
    if other and name in other:
        probe = probe.replace(other, " ")
    return name in probe


def _name_hits(question: str, primary: str, secondary: str) -> tuple[bool, bool, bool]:
    if primary and primary == secondary:
        if primary in question:
            return True, True, True
        return False, False, False
    primary_hit = _mentions_filename(question, primary, secondary)
    secondary_hit = _mentions_filename(question, secondary, primary)
    return primary_hit, secondary_hit, primary_hit and secondary_hit


def two_file_question_issue(question: str, files: list[dict]) -> str | None:
    """Return a refusal message when a question explicitly targets both files.

    Comparison wording that stays inside one table remains eligible for the
    normal planner; only explicit two-file references are blocked here.
    """
    if len(files) < 2 or not isinstance(question, str) or not question.strip():
        return None
    primary = str(files[0].get("filename") or "").strip().lower()
    secondary = str(files[1].get("filename") or "").strip().lower()
    q = question.strip().lower()
    compact = re.sub(r"\s+", "", q)

    primary_name, secondary_name, both_names = _name_hits(q, primary, secondary)
    primary_role = any(phrase in compact for phrase in _PRIMARY_PHRASES)
    secondary_role = any(phrase in compact for phrase in _SECONDARY_PHRASES)
    generic = (
        any(phrase in compact for phrase in _TWO_FILE_PHRASES)
        or bool(_TWO_FILE_EN.search(q))
        or bool(_TWO_UPLOADED_FILES.search(compact))
    )

    both = generic or both_names or (primary_role and secondary_role)
    secondary_only = (
        (secondary_name or any(phrase in compact for phrase in _SECONDARY_EXPLICIT_PHRASES))
        and not (primary_name or primary_role or generic or both)
    )
    names = "、".join(name for name in (primary, secondary) if name)
    context = f"（{names}）" if names else ""
    if both:
        return (
            f"当前双文件会话暂不支持双表比较、跨表关联或合并{context}；"
            "现有问题接口只分析第一份主文件。请分别使用单文件会话提问。"
        )
    if secondary_only:
        return (
            f"当前问题接口只分析第一份主文件，暂不支持只针对第二份数据表{context}提问；"
            "请在会话详情查看第二份文件信息，或新建以该文件为主文件的单文件会话。"
        )
    if _AMBIGUOUS_SECOND.search(compact):
        return (
            "无法确定‘第二份’指的是文件还是表内记录；"
            "当前只支持分析第一份主文件，请明确指定分析对象后重新提问。"
        )
    return None


_CN_DIGITS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}
_ORDINAL_FILE_RE = re.compile(
    r"第\s*([一二三四五六七八九十]+|\d+)\s*(?:份|个|张)\s*"
    r"(csv|文件|表格|表|数据集|数据表|数据)",
    re.IGNORECASE,
)
_BARE_ORDINAL_RE = re.compile(r"第\s*([一二三四五六七八九十]+|\d+)\s*(?:份|个|张)\s*的")
_LOOSE_ORDINAL_RE = re.compile(r"第\s*([一二三四五六七八九十]+|\d+)\s*(?:份|个|张)")
_COMPARE_ACTION = re.compile(
    r"比较|对比|差异|差别|不同|分别|各自|compare|comparison|difference|versus|\bvs\b",
    re.IGNORECASE,
)
_EN_ORDINAL_FILE_RE = re.compile(
    r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th|"
    r"eighth|8th|ninth|9th|tenth|10th)\s+(?:file|table|csv|data\s*set|dataset)\b",
    re.IGNORECASE,
)
_EN_ORDINAL_VALUES = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7, "eighth": 8, "8th": 8, "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
}
_MULTI_PHRASES = tuple(dict.fromkeys(_TWO_FILE_PHRASES + (
    "多个表", "多张表", "多份文件", "多份数据表", "多张数据表", "多个数据表",
    "所有数据表", "全部数据表", "所有文件", "全部文件", "所有表", "全部表",
    "这些数据表", "这些文件", "这些表", "这几张表", "这几个表", "这几份文件",
    "各数据表", "各个数据表", "每个数据表", "每份文件", "每个文件", "每个表", "每张表",
    "各个表", "多表", "多文件",
)))
_MULTI_FILE_PATTERN = re.compile(
    r"(?:这|那)?(?<!第)(?:两|二|三|四|五|多|几)(?:个|份|张)"
    r"(?:(?:刚刚|刚|新|已|之前|最近))?(?:上传|导入|选择|选中|提供)?(?:的)?"
    r"(?:csv(?:\s*文件)?|文件|表格|表|数据(?:集|表)?)"
)
_MULTI_FILE_EN = re.compile(
    r"\b(?:two|three|four|five|several|multiple|both|all|these)\s+"
    r"(?:files?|tables?|csvs?(?:\s+files?)?|data\s*sets?|datasets?)\b",
    re.IGNORECASE,
)


def _ordinal_number(text: str) -> int:
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text, 0)


def _mentioned_files(question: str, files: list[dict]) -> list[dict]:
    probe = question
    hits: list[dict] = []
    ordered = sorted(
        files,
        key=lambda file: len(str(file.get("filename") or "")),
        reverse=True,
    )
    for file in ordered:
        name = str(file.get("filename") or "").strip().lower()
        if name and name in probe:
            hits.append(file)
            probe = probe.replace(name, " ")
    return hits


def _ordinal_files(question: str, files: list[dict], *, loose: bool = False) -> list[dict]:
    pattern = _LOOSE_ORDINAL_RE if loose else _ORDINAL_FILE_RE
    indexes: list[int] = []
    for match in pattern.finditer(question):
        indexes.append(_ordinal_number(match.group(1)))
    if not loose:
        for match in _EN_ORDINAL_FILE_RE.finditer(question):
            indexes.append(_EN_ORDINAL_VALUES[match.group(1).lower()])
    hits: list[dict] = []
    seen: set[str] = set()
    for index in indexes:
        if not loose and not 1 <= index <= len(files):
            raise DataError("INVALID_ARGUMENT", f"当前会话只有 {len(files)} 张数据表，无法选择第 {index} 张表。")
        if 1 <= index <= len(files):
            file = files[index - 1]
            if file["file_id"] not in seen:
                seen.add(file["file_id"])
                hits.append(file)
    return hits


def _comparison_requested(
    question: str,
    files: list[dict],
    *,
    named: list[dict],
    ordinals: list[dict],
    loose_ordinals: list[dict],
) -> bool:
    if len(named) >= 2 or len(ordinals) >= 2:
        return True
    if len(loose_ordinals) >= 2 and _COMPARE_ACTION.search(question):
        return True
    compact = re.sub(r"\s+", "", question.lower())
    # "第二张表" contains the characters "二张表", but it names one ordinal
    # table, not two tables. Remove ordinal references before phrase matching.
    compact = _ORDINAL_FILE_RE.sub(" ", compact)
    compact = re.sub(
        r"第\s*(?:[一二三四五六七八九十]+|\d+)\s*(?:份|个|张)\s*(?:csv|文件|表格|表|数据集|数据表|数据)?",
        " ", compact,
    )
    if any(phrase in compact for phrase in _MULTI_PHRASES):
        return True
    if _MULTI_FILE_PATTERN.search(compact) or _MULTI_FILE_EN.search(question):
        return True
    return False


def explicit_file_targets(question: str, files: list[dict]) -> list[dict]:
    """Return files explicitly named or addressed by ordinal in the question."""
    if not files or not isinstance(question, str) or not question.strip():
        return []
    lowered = question.strip().lower()
    hits: list[dict] = []
    for file in [*_mentioned_files(lowered, files), *_ordinal_files(lowered, files)]:
        if all(file["file_id"] != item["file_id"] for item in hits):
            hits.append(file)
    return hits


def after_file_switch(question: str, target: dict) -> str:
    """Remove a leading table selection for intent detection only.

    Only a selection with no remaining request may replay a saved plan.
    In particular, 回到第一张表 is a table selection, 回到第一次查询 is not.
    """
    text = re.sub(
        r"^\s*(?:请\s*)?(?:帮我\s*)?(?:切换到|切换至|切换回|切回|换回|换到|回到|改用|使用|用|换成)?\s*",
        "", question,
    )
    name = str(target.get("filename") or "").strip()
    if name and text.lower().startswith(name.lower()):
        rest = text[len(name):]
    else:
        match = _ORDINAL_FILE_RE.match(text) or _EN_ORDINAL_FILE_RE.match(text)
        if not match:
            return question
        rest = text[match.end():]
    rest = rest.strip(" \t\r\n，,。.；;！!、?？")
    return "" if rest in ("一下", "吧", "一下吧") else rest


def resolve_question_targets(
    question: str,
    files: list[dict],
    *,
    file_id: str | None = None,
    file_ids: list[str] | None = None,
) -> tuple[str, list[str]]:
    """Return ("single", [file_id]) or ("compare", [file_id, ...])."""
    if not files:
        raise DataError("INVALID_ARGUMENT", "当前会话没有可分析的数据表。", 409)
    by_id = {file["file_id"]: file for file in files}
    explicit: list[str] | None = None
    if file_ids is not None:
        if not file_ids:
            raise DataError("INVALID_ARGUMENT", "请选择至少一个数据表。")
        explicit = list(dict.fromkeys(file_ids))
        if len(explicit) != len(file_ids):
            raise DataError("INVALID_ARGUMENT", "数据表选择重复。")
        if any(item not in by_id for item in explicit):
            raise DataError("INVALID_ARGUMENT", "所选数据表不属于当前会话。")
        if len(explicit) >= 2:
            return "compare", explicit
        file_id = explicit[0]
    if file_id is not None and file_id not in by_id:
        raise DataError("INVALID_ARGUMENT", "所选数据表不属于当前会话。")

    lowered = (question or "").strip().lower()
    named = _mentioned_files(lowered, files)
    ordinals = _ordinal_files(lowered, files)
    loose_ordinals = _ordinal_files(lowered, files, loose=True)
    if _comparison_requested(
        lowered, files, named=named, ordinals=ordinals, loose_ordinals=loose_ordinals,
    ):
        if len(files) < 2:
            raise DataError("INVALID_ARGUMENT", "比较至少需要两个数据表，请先添加第二份数据表或更多数据表。")
        if len(named) >= 2:
            return "compare", [file["file_id"] for file in named]
        if len(ordinals) >= 2:
            return "compare", [file["file_id"] for file in ordinals]
        if len(loose_ordinals) >= 2:
            return "compare", [file["file_id"] for file in loose_ordinals]
        return "compare", [file["file_id"] for file in files]
    if len(named) == 1:
        return "single", [named[0]["file_id"]]
    if len(named) > 1:
        raise DataError("INVALID_ARGUMENT", "问题涉及多个数据表，请明确选择分析对象或使用比较。")
    if len(ordinals) == 1:
        return "single", [ordinals[0]["file_id"]]
    if _BARE_ORDINAL_RE.search(lowered):
        raise DataError("INVALID_ARGUMENT", "无法确定所指的数据表，请明确写出文件名或第几份数据表。")
    if file_id is not None:
        return "single", [file_id]
    return "single", [files[0]["file_id"]]
