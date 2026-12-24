"""Local FastAPI entry point. Run a single worker: current-file state is in memory."""

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .agent_api import router as agent_router
from .analysis import AnalysisInput
from .analysis_api import UploadOverviewResult, router as analysis_router, run_analysis
from .data_service import upload_file as upload_data_file
from .errors import DataError
from .history import get_store
from .ingestion import MAX_FILE_BYTES, TOO_LARGE, list_xlsx_sheets
from .overview import suggested_questions
from .question_api import router as question_router
from .report_api import router as report_router
from .session_api import router as session_router

app = FastAPI(title="DataTalk")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ],
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.include_router(question_router)
app.include_router(agent_router)
app.include_router(session_router)
app.include_router(analysis_router)
app.include_router(report_router)
MAX_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024


class ColumnInfo(BaseModel):
    name: str
    type: Literal["string", "number", "date"]


class FileInfo(BaseModel):
    file_id: str
    filename: str
    row_count: int
    size_bytes: int = 0
    columns: list[ColumnInfo]
    suggested_questions: list[str]
    warnings: list[str]
    format: Literal["csv", "xlsx"] = "csv"
    sheet: str | None = None
    sheets: list[str] = Field(default_factory=list)


class UploadError(BaseModel):
    status: Literal["error"]
    code: Literal["INVALID_ARGUMENT", "RESOURCE_EXCEEDED"]
    message: str


class SheetListResult(BaseModel):
    format: Literal["xlsx"] = "xlsx"
    sheets: list[str]
    default_sheet: str


@app.exception_handler(DataError)
async def handle_data_error(request: Request, exc: DataError):
    return JSONResponse(exc.as_dict(), status_code=exc.http_status)


class _TooLarge(MultiPartException):
    pass


class _UploadParser(MultiPartParser):
    # Request size is bounded. Avoid spooling the user file to a temporary directory.
    spool_max_size = MAX_REQUEST_BYTES
    complete = False

    def on_end(self):
        self.complete = True


async def _bounded_body(request: Request):
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_REQUEST_BYTES:
            raise _TooLarge(TOO_LARGE)
        yield chunk


_UPLOAD_BODY = {"requestBody": {"required": True, "content": {
    "multipart/form-data": {"schema": {
        "type": "object", "required": ["file"],
        "properties": {"file": {"type": "string", "format": "binary"}},
    }},
}}}


def _upload_and_persist(filename: str, content: bytes, sheet: str | None = None) -> dict:
    info = upload_data_file(filename, content, sheet=sheet, persist=get_store().save_upload)
    return {**info, "suggested_questions": suggested_questions(info["columns"])}


def _inspect_sheets(filename: str, content: bytes) -> dict:
    sheets = list_xlsx_sheets(filename, content)
    return {"format": "xlsx", "sheets": sheets, "default_sheet": sheets[0]}


@app.post("/api/files/overview", response_model=UploadOverviewResult,
          response_model_exclude_unset=True, tags=["数据分析"])
def upload_overview(request: AnalysisInput):
    """在创建会话之前查看当前上传表的概览，不创建会话或聊天记录。"""
    return run_analysis(None, request.file_id, lambda _: request)


@app.post("/api/files/sheets", response_model=SheetListResult, openapi_extra=_UPLOAD_BODY,
          responses={400: {"model": UploadError}, 413: {"model": UploadError}})
async def inspect_file_sheets(request: Request):
    """只读取 .xlsx 的可见工作表名称，不解析数据、不持久化、不替换当前文件。"""
    invalid = "请使用 multipart/form-data，在 file 字段上传一个 Excel (.xlsx) 文件。"
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
        raise DataError("INVALID_ARGUMENT", invalid)
    try:
        if int(request.headers.get("content-length", "0")) > MAX_REQUEST_BYTES:
            raise _TooLarge(TOO_LARGE)
        parser = _UploadParser(request.headers, _bounded_body(request), max_files=1, max_fields=0)
        form = await parser.parse()
    except _TooLarge:
        raise DataError("RESOURCE_EXCEEDED", TOO_LARGE, 413) from None
    except (MultiPartException, ValueError, LookupError):
        raise DataError("INVALID_ARGUMENT", invalid) from None

    try:
        file = form.get("file")
        if not parser.complete or not isinstance(file, UploadFile) or not file.filename:
            raise DataError("INVALID_ARGUMENT", invalid)
        content = await file.read(MAX_FILE_BYTES + 1)
    finally:
        await form.close()
    return await run_in_threadpool(_inspect_sheets, file.filename, content)


@app.post("/api/files", response_model=FileInfo, openapi_extra=_UPLOAD_BODY,
          responses={400: {"model": UploadError}, 413: {"model": UploadError}})
async def upload_file(request: Request, sheet: str | None = Query(default=None, max_length=128)):
    """上传一个 CSV 或 Excel (.xlsx) 文件并返回字段概览。"""
    invalid = "请使用 multipart/form-data，在 file 字段上传一个 CSV 或 Excel (.xlsx) 文件。"
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
        raise DataError("INVALID_ARGUMENT", invalid)
    try:
        if int(request.headers.get("content-length", "0")) > MAX_REQUEST_BYTES:
            raise _TooLarge(TOO_LARGE)
        parser = _UploadParser(request.headers, _bounded_body(request), max_files=1, max_fields=0)
        form = await parser.parse()
    except _TooLarge:
        raise DataError("RESOURCE_EXCEEDED", TOO_LARGE, 413) from None
    except (MultiPartException, ValueError, LookupError):
        raise DataError("INVALID_ARGUMENT", invalid) from None

    try:
        file = form.get("file")
        if not parser.complete or not isinstance(file, UploadFile) or not file.filename:
            raise DataError("INVALID_ARGUMENT", invalid)
        content = await file.read(MAX_FILE_BYTES + 1)
    finally:
        await form.close()
    return await run_in_threadpool(_upload_and_persist, file.filename, content, sheet)


_FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if (_FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="frontend-assets")


@app.get("/", include_in_schema=False)
async def serve_frontend_index():
    """Serve the built frontend bundle when present without interfering with /api or /docs."""
    index_file = _FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return JSONResponse(
        {"status": "ok", "message": "DataTalk API is running. Build frontend/ to serve UI at / or visit /docs."}
    )
