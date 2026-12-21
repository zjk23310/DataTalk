"""Conservative boundary checks for questions on two-file sessions."""

from __future__ import annotations

import re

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
            f"当前问题接口只分析第一份主文件，暂不支持只针对第二份 CSV{context}提问；"
            "请在会话详情查看第二份文件信息，或新建以该文件为主文件的单文件会话。"
        )
    if _AMBIGUOUS_SECOND.search(compact):
        return (
            "无法确定‘第二份’指的是文件还是表内记录；"
            "当前只支持分析第一份主文件，请明确指定分析对象后重新提问。"
        )
    return None
