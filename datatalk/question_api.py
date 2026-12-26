"""Single-process question endpoint, with short-lived clarification state."""

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .clarification import QUESTIONS, process_question
from .config import load_config
from .data_service import execute_query, get_schema, normalize_filter_literals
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
    question: str
    answers: dict[str, str]
    pending_id: str
    expires: float


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: str = Field(min_length=1, max_length=128)
    question: str | None = Field(default=None, max_length=2000)
    clarification_id: str | None = Field(default=None, max_length=128)
    choice: str | None = Field(default=None, max_length=128)


def _save(file_id: str, question: str, answers: dict, result: dict) -> str:
    now = monotonic()
    with _lock:
        for token in [token for token, state in _pending.items() if state.expires <= now]:
            del _pending[token]
        if len(_pending) >= _MAX_PENDING:
            raise DataError("RESOURCE_EXCEEDED", "待确认的问题过多，请稍后重试。", 429)
        token = uuid4().hex
        _pending[token] = _State(file_id, question, dict(answers), result["id"], now + _TTL)
        return token


def _resume(request: QuestionRequest) -> tuple[str, dict]:
    if not request.choice:
        raise DataError("INVALID_ARGUMENT", "请选择澄清选项。")
    with _lock:
        state = _pending.get(request.clarification_id)
        if state is None or state.expires <= monotonic():
            _pending.pop(request.clarification_id, None)
            raise DataError("INVALID_ARGUMENT", "澄清已失效，请重新提问。")
        if state.file_id != request.file_id or (request.question is not None and request.question != state.question):
            raise DataError("INVALID_ARGUMENT", "澄清与当前文件或问题不匹配。")
        if request.choice not in QUESTIONS[state.pending_id]["options"]:
            raise DataError("INVALID_ARGUMENT", "无效的澄清选项。")
        del _pending[request.clarification_id]
        answers = {**state.answers, state.pending_id: request.choice}
        return state.question, answers




@router.post("/api/questions")
def ask_question(request: QuestionRequest):
    # Use the same process as the upload. Replacing the file invalidates its ID.
    schema = get_schema(request.file_id)
    if request.clarification_id:
        question, answers = _resume(request)
    else:
        if request.choice is not None or not request.question or not request.question.strip():
            raise DataError("INVALID_ARGUMENT", "请输入问题，或提供有效的澄清标识和选项。")
        question, answers = request.question.strip(), {}

    try:
        config = load_config()
        result = process_question(question, schema, answers=answers,
                                  endpoint=config["DATATALK_LLM_ENDPOINT"],
                                  model=config["DATATALK_LLM_MODEL"],
                                  api_key=config["DATATALK_LLM_API_KEY"])
    except DataError as exc:
        if exc.code in {"OUT_OF_SCOPE", "NO_SUCH_FIELD", "UNSUPPORTED_FIELD", "NOT_ANALYZABLE"}:
            return exc.as_dict()
        raise
    except ModelRefusal as exc:
        if exc.code == "POLICY_DENIED":
            raise DataError(exc.code, str(exc), 403) from None
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except ModelTimeout:
        raise DataError("TIMEOUT", "模型请求超时，请稍后重试。", 408) from None
    except (GenerationError, ValueError, OSError, UnicodeError):
        raise DataError("DEPENDENCY_UNAVAILABLE", "模型调用失败或配置不正确，请检查配置后重试。", 503) from None

    if result["status"] == "clarification_required":
        return {**result, "clarification_id": _save(request.file_id, question, answers, result)}

    response = execute_query(request.file_id, normalize_filter_literals(request.file_id, result["sql"]))
    response["clarifications"] = result["clarifications"]
    response["generation_attempts"] = result["generation_attempts"]
    return response
