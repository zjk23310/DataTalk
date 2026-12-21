"""Minimal Agent endpoint: plan, keep clarification state, then execute."""

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .agent_executor import execute_plan
from .agent_forecast import KIND as FORECAST_KIND, is_forecast_question, next_forecast_step
from .agent_planner import PlanValidationError, plan_analysis
from .config import load_config
from .data_service import get_schema
from .errors import DataError
from .sql_generator import GenerationError, ModelRefusal, ModelTimeout

router = APIRouter()
_TTL = 15 * 60
_MAX_PENDING = 256
_pending = {}
_lock = Lock()


@dataclass(frozen=True)
class _State:
    file_id: str
    session_id: str
    question: str
    answers: dict[str, str]
    pending_plan: dict
    pending_id: str
    pending_options: dict[str, str]
    expires: float


class AgentQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(min_length=1, max_length=128)
    question: str | None = Field(default=None, max_length=2000)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    clarification_id: str | None = Field(default=None, min_length=1, max_length=128)
    choice: str | None = Field(default=None, min_length=1, max_length=128)


def _save(file_id: str, session_id: str, question: str, answers: dict, result: dict) -> str:
    now = monotonic()
    with _lock:
        for token in [token for token, state in _pending.items() if state.expires <= now]:
            del _pending[token]
        if len(_pending) >= _MAX_PENDING:
            raise DataError("RESOURCE_EXCEEDED", "待确认的问题过多，请稍后重试。", 429)
        token = uuid4().hex
        _pending[token] = _State(
            file_id,
            session_id,
            question,
            dict(answers),
            result["pending_plan"],
            result["id"],
            dict(result["options"]),
            now + _TTL,
        )
        return token


def _resume(request: AgentQuestionRequest) -> tuple[_State, dict]:
    if not request.session_id:
        raise DataError("INVALID_ARGUMENT", "缺少会话标识。")
    if not request.choice:
        raise DataError("INVALID_ARGUMENT", "请选择澄清选项。")
    with _lock:
        state = _pending.get(request.clarification_id)
        if state is None or state.expires <= monotonic():
            _pending.pop(request.clarification_id, None)
            raise DataError("INVALID_ARGUMENT", "澄清已失效，请重新提问。")
        if state.file_id != request.file_id or state.session_id != request.session_id:
            raise DataError("INVALID_ARGUMENT", "澄清与当前文件或会话不匹配。")
        if request.question is not None and request.question.strip() != state.question:
            raise DataError("INVALID_ARGUMENT", "澄清与原问题不匹配。")
        if request.choice not in state.pending_options:
            raise DataError("INVALID_ARGUMENT", "无效的澄清选项。")
        del _pending[request.clarification_id]
        answers = {**state.answers, state.pending_id: request.choice}
        return state, answers


def _clarification_response(result: dict, session_id: str, token: str) -> dict:
    return {
        "status": "clarification_required",
        "session_id": session_id,
        "clarification_id": token,
        "id": result["id"],
        "question": result["question"],
        "options": result["options"],
    }


def _configured_plan(question: str, schema, *, confirmed=None, pending_plan=None) -> dict:
    config = load_config()
    return plan_analysis(
        question,
        schema,
        endpoint=config["DATATALK_LLM_ENDPOINT"],
        model=config["DATATALK_LLM_MODEL"],
        api_key=config["DATATALK_LLM_API_KEY"],
        confirmed=confirmed,
        pending_plan=pending_plan,
    )


def _success_response(result: dict, session_id: str, plan: dict) -> dict:
    result["session_id"] = session_id
    result["clarifications"] = dict(plan.get("confirmed", {}))
    result["plan"] = plan
    return result


def _handle(request: AgentQuestionRequest) -> dict:
    # The current file is checked before any stored plan is resumed.
    schema = get_schema(request.file_id)
    if request.clarification_id:
        state, answers = _resume(request)
        if state.pending_plan.get("kind") == FORECAST_KIND:
            result = next_forecast_step(request.file_id, schema, answers)
            if result["status"] == "clarification_required":
                token = _save(request.file_id, state.session_id, state.question, answers, result)
                return _clarification_response(result, state.session_id, token)
            return {**result, "session_id": state.session_id}
        result = _configured_plan(
            state.question, schema, confirmed=answers, pending_plan=state.pending_plan,
        )
        if result["status"] == "clarification_required":
            token = _save(request.file_id, state.session_id, state.question, answers, result)
            return _clarification_response(result, state.session_id, token)
        return _success_response(execute_plan(request.file_id, result), state.session_id, result)

    if request.choice is not None:
        raise DataError("INVALID_ARGUMENT", "请提供澄清标识后再选择选项。")
    if not request.question or not request.question.strip():
        raise DataError("INVALID_ARGUMENT", "请输入问题，或提供有效的澄清标识和选项。")
    question = request.question.strip()
    session_id = request.session_id or uuid4().hex
    if is_forecast_question(question):
        result = next_forecast_step(request.file_id, schema, {})
        token = _save(request.file_id, session_id, question, {}, result)
        return _clarification_response(result, session_id, token)
    result = _configured_plan(question, schema)
    if result["status"] == "clarification_required":
        token = _save(request.file_id, session_id, question, {}, result)
        return _clarification_response(result, session_id, token)
    return _success_response(execute_plan(request.file_id, result), session_id, result)


@router.post("/api/agent/questions")
def ask_agent(request: AgentQuestionRequest):
    try:
        return _handle(request)
    except DataError:
        raise
    except ModelRefusal as exc:
        if exc.code == "POLICY_DENIED":
            raise DataError(exc.code, str(exc), 403) from None
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except PlanValidationError as exc:
        return {"status": "error", "code": "NOT_ANALYZABLE", "message": str(exc)}
    except ModelTimeout:
        raise DataError("TIMEOUT", "模型请求超时，请稍后重试。", 408) from None
    except (GenerationError, ValueError, OSError, UnicodeError):
        raise DataError("DEPENDENCY_UNAVAILABLE", "模型调用失败或配置不正确，请检查配置后重试。", 503) from None
