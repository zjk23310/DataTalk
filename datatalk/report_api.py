"""Persistent analysis reports made from selected result snapshots."""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .errors import DataError
from .history import get_store

router = APIRouter(tags=["reports"])


class ReportCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    items: list[dict[str, Any]] = Field(min_length=1, max_length=20)


@router.get("/api/reports")
def list_reports() -> dict:
    return {"reports": get_store().list_reports()}


@router.post("/api/reports")
def create_report(request: ReportCreate) -> dict:
    return get_store().create_report(request.title, request.items)


@router.get("/api/reports/{report_id}")
def get_report(report_id: str) -> dict:
    report = get_store().get_report(report_id)
    if report is None:
        raise DataError("INVALID_ARGUMENT", "报告不存在或已删除。", 404)
    return report


@router.delete("/api/reports/{report_id}")
def delete_report(report_id: str) -> dict:
    deleted = get_store().delete_report(report_id)
    if deleted is None:
        raise DataError("INVALID_ARGUMENT", "报告不存在或已删除。", 404)
    return {"status": "deleted", **deleted}
