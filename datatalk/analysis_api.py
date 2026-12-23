"""Read-only, session-scoped analysis endpoints. No model or chat state involved."""

from collections.abc import Callable
from decimal import localcontext
import json
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from . import database
from .analysis import Analysis, AnalysisInput, ComparisonInput, ContributionInput, DrilldownInput
from .data_service import analysis_source
from .errors import DataError
from .history import get_store

router = APIRouter(prefix="/api/sessions/{session_id}/analysis", tags=["数据分析"])

# Long fixed-point results are returned as text by the shared database layer.
Number = int | float | str


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["success"]
    session_id: str
    file_id: str
    source: str
    sheet: str | None
    scope: AnalysisInput
    sql_statements: list[str]
    warnings: list[str]


class Bin(BaseModel):
    lower: Number
    upper: Number
    count: int


class FieldProfile(BaseModel):
    name: str
    label_zh: str | None
    role: Literal["identifier", "measure", "date", "dimension", "text"]
    description: str
    type: Literal["string", "number", "date"]
    non_null_count: int
    missing_count: int
    missing_rate: float
    distinct_count: int
    min: Number | None = None
    max: Number | None = None
    sum: Number | None = None
    mean: float | None = None
    histogram: list[Bin] | None = None


class OverviewResult(AnalysisResult):
    summary: str
    suggested_questions: list[str]
    row_count: int
    duplicate_count: int
    duplicate_rate: float
    fields: list[FieldProfile]


class DrilldownResult(AnalysisResult):
    scope: DrilldownInput
    columns: list[str]
    rows: list[list[Number | None]]
    row_count: int
    missing_count: int
    sql: str
    message: str


class Period(BaseModel):
    start: str
    end: str
    row_count: int
    missing_count: int
    value: Number | None


class ComparisonResult(AnalysisResult):
    scope: ComparisonInput
    baseline: Period
    current: Period
    change: Number | None
    change_rate: float | None


class ContributionResult(ComparisonResult):
    scope: ContributionInput
    columns: list[str]
    rows: list[list[Number | None]]


class UploadOverviewResult(OverviewResult):
    session_id: None


def run_analysis(session_id: str | None, file_id: str, prepare: Callable[[Analysis], AnalysisInput]) -> dict:
    """Shared execution path for structured requests and server-side chat plans."""
    source = analysis_source(get_store(), session_id, file_id)
    with source as (record, schema, query), localcontext() as ctx:
        ctx.prec = 80  # Allow subtraction and bin boundaries on DECIMAL(38, s).
        analysis = Analysis(schema, query)
        request = prepare(analysis)
        if request.file_id != file_id:
            raise DataError("INVALID_ARGUMENT", "分析请求与目标数据表不一致。", 409)
        method = {
            AnalysisInput: analysis.overview, DrilldownInput: analysis.drilldown,
            ComparisonInput: analysis.compare, ContributionInput: analysis.compare,
        }[type(request)]
        result = method(request)
    response = {
        "status": "success", "session_id": session_id, "file_id": request.file_id,
        "source": record["filename"], "sheet": record.get("sheet"),
        "scope": request.model_dump(), "sql_statements": analysis.statements,
        "warnings": [*record["warnings"], *analysis.warnings], **result,
    }
    check_result_size(response)
    return response


def check_result_size(response: dict) -> None:
    if len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")) > database.MAX_RESULT_BYTES:
        raise DataError("RESOURCE_EXCEEDED", "分析结果超过大小限制，请减少字段或缩小范围。")


@router.post("/overview", response_model=OverviewResult, response_model_exclude_unset=True)
def overview(session_id: str, request: AnalysisInput):
    """按原始列顺序返回数据质量、基本统计和数值直方图。"""
    return run_analysis(session_id, request.file_id, lambda _: request)


@router.post("/drilldown", response_model=DrilldownResult)
def drilldown(session_id: str, request: DrilldownInput):
    """按完整筛选条件重新分组，支持按月汇总及多层点击下钻。"""
    return run_analysis(session_id, request.file_id, lambda _: request)


@router.post("/comparison", response_model=ComparisonResult)
def comparison(session_id: str, request: ComparisonInput):
    """比较指定自然月与上月（mom）或上年同月（yoy）。"""
    return run_analysis(session_id, request.file_id, lambda _: request)


@router.post("/contribution", response_model=ContributionResult)
def contribution(session_id: str, request: ContributionInput):
    """按一个维度拆分合计或计数的变化，按变化量绝对值降序排列。"""
    return run_analysis(session_id, request.file_id, lambda _: request)
