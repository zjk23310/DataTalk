"""Persistent single-user history sessions with up to 20 persistent data tables."""

from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .agent_executor import execute_plan
from .agent_planner import PlanValidationError, plan_analysis
from .config import load_config
from .data_service import activate_file, get_schema
from .errors import DataError
from .history import CLARIFICATION_TTL_SECONDS, file_position_label, get_store
from .session_boundary import resolve_question_targets
from .two_file_comparison import (execute_comparison, prepare_comparison,
                                  prepare_application_duration, execute_application_duration)
from .sql_generator import GenerationError, ModelRefusal, ModelTimeout

router = APIRouter()
_question_lock = Lock()


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(min_length=1, max_length=128)
    title: str | None = Field(default=None, max_length=200)


class SessionQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str | None = Field(default=None, max_length=2000)
    clarification_id: str | None = Field(default=None, min_length=1, max_length=128)
    choice: str | None = Field(default=None, min_length=1, max_length=128)
    file_id: str | None = Field(default=None, min_length=1, max_length=128)
    file_ids: list[str] | None = Field(default=None, min_length=1, max_length=20)


class SessionFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(min_length=1, max_length=128)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


def _expired(value: str | None) -> bool:
    if not value:
        return True
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= _now()


def _planner(question, schema, *, confirmed=None, pending_plan=None) -> dict:
    if pending_plan is None:
        config = load_config()
        endpoint = config["DATATALK_LLM_ENDPOINT"]
        model = config["DATATALK_LLM_MODEL"]
        api_key = config["DATATALK_LLM_API_KEY"]
    else:
        # Continuing a saved clarification only re-validates the server-side
        # plan; it must not need the model configuration again.
        endpoint = model = api_key = ""
    return plan_analysis(
        question,
        schema,
        endpoint=endpoint,
        model=model,
        api_key=api_key,
        confirmed=confirmed,
        pending_plan=pending_plan,
    )


def _business_error(message_id: str, session_id: str, code: str, message: str, store, answers: dict) -> dict:
    store.update_message_error(message_id, session_id, code, message, answers=answers)
    return {
        "status": "error",
        "message_id": message_id,
        "session_id": session_id,
        "code": code,
        "message": message,
    }


def _handle_flow_exception(exc, *, message_id: str, session_id: str, answers: dict, store):
    if isinstance(exc, ModelRefusal):
        if exc.code == "POLICY_DENIED":
            store.update_message_error(message_id, session_id, exc.code, str(exc), answers=answers)
            raise DataError(exc.code, str(exc), 403) from None
        return _business_error(message_id, session_id, exc.code, str(exc), store, answers)
    if isinstance(exc, PlanValidationError):
        return _business_error(message_id, session_id, "NOT_ANALYZABLE", str(exc), store, answers)
    if isinstance(exc, ModelTimeout):
        message = "模型请求超时，请稍后重试。"
        store.update_message_error(message_id, session_id, "TIMEOUT", message, answers=answers)
        raise DataError("TIMEOUT", message, 408) from None
    if isinstance(exc, DataError):
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise exc
    if isinstance(exc, (GenerationError, ValueError, OSError, UnicodeError)):
        message = "模型调用失败或配置不正确，请检查配置后重试。"
        store.update_message_error(message_id, session_id, "DEPENDENCY_UNAVAILABLE", message, answers=answers)
        raise DataError("DEPENDENCY_UNAVAILABLE", message, 503) from None
    store.update_message_error(
        message_id, session_id, "DEPENDENCY_UNAVAILABLE", "分析失败，请稍后重试。", answers=answers,
    )
    raise DataError("DEPENDENCY_UNAVAILABLE", "分析失败，请稍后重试。", 503) from exc


def _process_plan_result(
    session_id: str, message_id: str, file_id: str, result: dict, answers: dict, store,
    *, question: str,
) -> dict:
    if result["status"] == "clarification_required":
        token = uuid4().hex
        expires_at = _iso(_now() + timedelta(seconds=CLARIFICATION_TTL_SECONDS))
        options = dict(result["options"])
        store.update_message_clarification(
            message_id,
            session_id,
            clarification_id=token,
            rule_id=result["id"],
            question=result["question"],
            options=options,
            expires_at=expires_at,
            pending_plan=result["pending_plan"],
            answers=answers,
            file_id=file_id,
        )
        return {
            "status": "clarification_required",
            "message_id": message_id,
            "session_id": session_id,
            "clarification_id": token,
            "id": result["id"],
            "question": result["question"],
            "options": options,
            "expires_at": expires_at,
        }
    response = execute_plan(file_id, result, question=question)
    response = {
        **response,
        "message_id": message_id,
        "session_id": session_id,
        "clarifications": dict(result.get("confirmed", {})),
        "plan": result,
    }
    store.update_message_success(message_id, session_id, response, answers)
    return response


def _ensure_session_files(session: dict, store, file_ids: list[str] | None = None) -> None:
    """A multi-file session must still have the selected files intact."""
    files = session.get("files") or []
    if file_ids is not None:
        by_id = {record["file_id"]: record for record in files}
        if any(file_id not in by_id for file_id in file_ids):
            raise DataError("INVALID_ARGUMENT", "会话关联文件已改变，请重新提问。", 409)
        selected = [by_id[file_id] for file_id in file_ids]
    else:
        if len(files) <= 1:
            return
        selected = files
    problems = []
    missing = False
    for record in selected:
        status = store.file_status(record, verify_hash=True)
        if not status["available"]:
            label = file_position_label(int(record.get("position", 0)))
            problems.append(f"{label}（{record['filename']}）：{status['message']}")
            if status["reason"] == "missing":
                missing = True
    if problems:
        raise DataError("INVALID_ARGUMENT", "；".join(problems), 404 if missing else 409)


def _load_and_activate(session: dict, store, file_id: str | None = None) -> tuple[str, dict]:
    files = session.get("files") or []
    if file_id is None:
        target = files[0] if files else session.get("file")
    else:
        target = next((record for record in files if record["file_id"] == file_id), None)
        if target is None:
            raise DataError("INVALID_ARGUMENT", "所选数据表不属于当前会话。", 409)
    if not target:
        raise DataError("DEPENDENCY_UNAVAILABLE", "历史会话未关联数据文件，无法继续分析。", 503)
    file_id = target["file_id"]
    record, content = store.read_file(file_id)
    try:
        activate_file(file_id, record["filename"], content, sheet=record.get("sheet"))
    except DataError as exc:
        raise DataError("INVALID_ARGUMENT", f"会话关联的数据文件无法读取：{exc.message}", 409) from None
    return file_id, record


def _ask_initial(session_id: str, session: dict, request: SessionQuestionRequest, store) -> dict:
    question = (request.question or "").strip()
    message_id = store.add_message(session_id, question)
    answers: dict = {}
    files = session.get("files") or []
    try:
        mode, targets = resolve_question_targets(
            question, files, file_id=request.file_id, file_ids=request.file_ids,
        )
    except DataError as exc:
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise

    if mode == "compare":
        selected = [file for file in files if file["file_id"] in targets]
        selected.sort(key=lambda file: targets.index(file["file_id"]))
        try:
            _ensure_session_files(session, store, targets)
            lowered = question.lower()
            if any(w in lowered for w in ("应用", "软件", "application", "app")) and any(
                w in lowered for w in ("时长", "时间", "用时", "duration")
            ):
                if any(w in question for w in ("每天", "每日", "按天", "每周", "按周", "工作日", "周末", "仅", "只看", "不含", "筛选")):
                    return _business_error(
                        message_id, session_id, "OUT_OF_SCOPE",
                        "目前按应用时长比较仅支持所选数据表各自的全部记录，不支持额外日期或筛选条件。",
                        store, answers,
                    )
                options, plan = prepare_application_duration(selected, store)
                return _process_plan_result(session_id, message_id, session["file"]["file_id"], {
                    "status": "clarification_required", "id": "application_duration_scope",
                    "question": "请选择分组字段并确认时长格式和统计规则；结果比较所选数据表内全部记录，不推断原因。",
                    "options": options, "pending_plan": plan,
                }, answers, store, question=question)
            if any(w in lowered for w in ("时长", "时间", "duration", "按应用", "每个", "各个", "原因", "趋势")):
                return _business_error(
                    message_id, session_id, "OUT_OF_SCOPE",
                    "当前无法按所问指标或分组比较这些数据表；请明确询问记录数或同名数值列合计。",
                    store, answers,
                )
            options, plan = prepare_comparison(selected, store)
            return _process_plan_result(session_id, message_id, session["file"]["file_id"], {
                "status": "clarification_required", "id": "comparison_metric",
                "question": "请选择数据表的比较口径；合计前请确认字段含义和单位一致。",
                "options": options, "pending_plan": plan,
            }, answers, store, question=question)
        except Exception as exc:
            return _handle_flow_exception(
                exc, message_id=message_id, session_id=session_id, answers=answers, store=store,
            )

    target_file_id = targets[0]
    try:
        _ensure_session_files(session, store)
        file_id, _ = _load_and_activate(session, store, target_file_id)
        schema = get_schema(file_id)
    except DataError as exc:
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise
    try:
        result = _planner(question, schema)
        return _process_plan_result(
            session_id, message_id, file_id, result, answers, store, question=question,
        )
    except Exception as exc:
        return _handle_flow_exception(
            exc, message_id=message_id, session_id=session_id, answers=answers, store=store,
        )


def _ask_followup(session_id: str, session: dict, request: SessionQuestionRequest, store) -> dict:
    message = store.get_message_by_clarification(session_id, request.clarification_id)
    if message is None:
        raise DataError("INVALID_ARGUMENT", "澄清已失效，请重新提问。", 400)
    if _expired(message["clarification_expires_at"]):
        store.update_message_error(
            message["message_id"], session_id, "INVALID_ARGUMENT", "澄清已过期，请重新提问。",
            answers=message["answers"],
        )
        raise DataError("INVALID_ARGUMENT", "澄清已过期，请重新提问。", 400)
    if request.question is not None and request.question.strip() != message["question"]:
        raise DataError("INVALID_ARGUMENT", "澄清与原问题不匹配。", 400)
    if not request.choice or request.choice not in message["clarification_options"]:
        raise DataError("INVALID_ARGUMENT", "无效的澄清选项。", 400)
    rule_id = message["clarification_rule"]
    pending_plan = message["pending_plan"]
    if not rule_id or not isinstance(pending_plan, dict):
        store.update_message_error(
            message["message_id"], session_id, "INVALID_ARGUMENT", "澄清状态无效，请重新提问。",
            answers=message["answers"],
        )
        raise DataError("INVALID_ARGUMENT", "澄清状态无效，请重新提问。", 400)
    answers = {**message["answers"], rule_id: request.choice}
    if pending_plan.get("kind") == "application_duration_comparison":
        try:
            _ensure_session_files(session, store, pending_plan.get("file_ids"))
            result = execute_application_duration(session.get("files") or [], pending_plan, request.choice, store)
            response = {**result, "message_id": message["message_id"], "session_id": session_id,
                        "clarifications": {"application_duration_scope": message["clarification_options"][request.choice]}}
            store.update_message_success(message["message_id"], session_id, response, answers)
            return response
        except Exception as exc:
            return _handle_flow_exception(exc, message_id=message["message_id"], session_id=session_id, answers=answers, store=store)
    if pending_plan.get("kind") == "two_file_comparison":
        try:
            _ensure_session_files(session, store, pending_plan.get("file_ids"))
            result = execute_comparison(session.get("files") or [], pending_plan, request.choice, store)
            response = {**result, "message_id": message["message_id"], "session_id": session_id,
                        "clarifications": {"comparison_metric": message["clarification_options"][request.choice]}}
            store.update_message_success(message["message_id"], session_id, response, answers)
            return response
        except Exception as exc:
            return _handle_flow_exception(exc, message_id=message["message_id"], session_id=session_id, answers=answers, store=store)
    try:
        _ensure_session_files(session, store)
        target_file_id = message.get("clarification_file_id")
        file_id, _ = _load_and_activate(session, store, target_file_id)
        schema = get_schema(file_id)
    except DataError as exc:
        store.update_message_error(
            message["message_id"], session_id, exc.code, exc.message, answers=answers,
        )
        raise
    try:
        result = _planner(
            message["question"], schema, confirmed=answers, pending_plan=pending_plan,
        )
        return _process_plan_result(
            session_id, message["message_id"], file_id, result, answers, store,
            question=message["question"],
        )
    except Exception as exc:
        return _handle_flow_exception(
            exc, message_id=message["message_id"], session_id=session_id,
            answers=answers, store=store,
        )


def _ask_session_question(session_id: str, request: SessionQuestionRequest) -> dict:
    store = get_store()
    session = store.get_session_file(session_id)
    if session is None:
        raise DataError("INVALID_ARGUMENT", "历史会话不存在或已删除。", 404)
    if request.clarification_id:
        if not request.choice:
            raise DataError("INVALID_ARGUMENT", "请选择澄清选项。", 400)
        if request.file_id is not None or request.file_ids is not None:
            raise DataError("INVALID_ARGUMENT", "澄清续答不需要重新选择数据表。", 400)
        return _ask_followup(session_id, session, request, store)
    if request.choice is not None:
        raise DataError("INVALID_ARGUMENT", "请提供澄清标识后再选择选项。", 400)
    if request.file_id is not None and request.file_ids is not None:
        raise DataError("INVALID_ARGUMENT", "请勿同时指定 file_id 和 file_ids。", 400)
    if not request.question or not request.question.strip():
        raise DataError("INVALID_ARGUMENT", "请输入问题。", 400)
    return _ask_initial(session_id, session, request, store)


@router.post("/api/sessions")
def create_session(request: SessionCreateRequest) -> dict:
    return get_store().create_session(request.file_id, request.title)


@router.get("/api/sessions")
def list_sessions() -> dict:
    return {"sessions": get_store().list_sessions()}


@router.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    session = get_store().get_session(session_id, verify_hash=True)
    if session is None:
        raise DataError("INVALID_ARGUMENT", "历史会话不存在或已删除。", 404)
    return session


@router.post("/api/sessions/{session_id}/files")
def attach_session_file(session_id: str, request: SessionFileRequest) -> dict:
    with _question_lock:
        return get_store().attach_file(session_id, request.file_id)


@router.delete("/api/sessions/{session_id}/files/{file_id}")
def detach_session_file(session_id: str, file_id: str) -> dict:
    with _question_lock:
        return get_store().detach_file(session_id, file_id)


@router.delete("/api/sessions/{session_id}")
def delete_session(session_id: str) -> dict:
    with _question_lock:
        result = get_store().delete_session(session_id)
    if result is None:
        raise DataError("INVALID_ARGUMENT", "历史会话不存在或已删除。", 404)
    return {"status": "success", **result}


@router.post("/api/sessions/{session_id}/questions")
def ask_session_question(session_id: str, request: SessionQuestionRequest) -> dict:
    with _question_lock:
        return _ask_session_question(session_id, request)
