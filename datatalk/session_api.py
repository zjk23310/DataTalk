"""Persistent single-user history sessions with up to 20 persistent data tables."""

from datetime import datetime, timedelta, timezone
import re
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from .agent_executor import execute_plan
from .agent_planner import MAX_STEPS, SUMMARY_TOOLS, PlanValidationError, plan_analysis, validate_plan
from .analysis_api import check_result_size
from .analysis_dialog import ChoiceRequired, action_for, analysis_context, answer_analysis
from .config import load_config
from .conversation_context import (
    analyze_relation,
    apply_explicit_plan_changes,
    build_context,
    compatible_with_schema,
    filter_only_context,
    is_pure_history_reference,
    latest_context_for_file,
    resolve_history_reference,
    resolve_result_reference,
    result_reference_request,
    strip_reset,
    unsupported_context_request,
)
from .data_service import activate_file, get_schema
from .errors import DataError
from .history import CLARIFICATION_TTL_SECONDS, file_position_label, get_store
from .session_boundary import after_file_switch, explicit_file_targets, resolve_question_targets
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


class PlanEditRequest(SessionFileRequest):
    steps: list[dict] = Field(min_length=1, max_length=MAX_STEPS)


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


def _planner(question, schema, *, confirmed=None, pending_plan=None, context=None) -> dict:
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
        context=context,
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
    *, question: str, schema=None, file_record: dict | None = None,
    context_meta: dict | None = None, question_context: dict | None = None,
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
            question_context=question_context,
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
    if question_context and question_context["relation"] == "followup" and file_record:
        _check_followup_scope(
            after_file_switch(question, file_record), question_context["parent_context"], result, schema,
        )
    response = execute_plan(file_id, result, question=question)
    response = {
        **response,
        "message_id": message_id,
        "session_id": session_id,
        "clarifications": dict(result.get("confirmed", {})),
        "plan": result,
    }
    new_context = None
    if context_meta is not None and schema is not None and file_record is not None:
        new_context = build_context(
            message_id=message_id,
            question=question,
            file_id=file_id,
            filename=file_record["filename"],
            sheet=file_record.get("sheet"),
            schema=schema,
            plan=result,
            confirmed=dict(result.get("confirmed", {})),
            parent_context=context_meta.get("parent_context"),
            relation=context_meta.get("relation", "standalone"),
            referenced_message_id=context_meta.get("referenced_message_id"),
            last_request_file_id=context_meta.get("last_request_file_id"),
            result_reference=context_meta.get("result_reference"),
        )
        response["context"] = new_context
    stored_answers = {**answers, **dict(result.get("confirmed", {}))}
    store.update_message_success(
        message_id, session_id, response, stored_answers, context=new_context, file_id=file_id,
    )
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


def _ambiguous_same_name_file(question: str, files: list[dict]) -> bool:
    by_name: dict[str, list[dict]] = {}
    for file in files:
        name = str(file.get("filename") or "").strip().lower()
        if name:
            by_name.setdefault(name, []).append(file)
    lowered = (question or "").lower()
    for name, group in by_name.items():
        if len(group) <= 1:
            continue
        # Avoid treating the shorter name in "data.csv" as a reference to a
        # duplicated "a.csv"; remove longer filenames before testing.
        probe = lowered
        for other in sorted(by_name, key=len, reverse=True):
            if other != name:
                probe = probe.replace(other, " ")
        if name in probe and not re.search(
            r"第\s*(?:\d+|[一二两三四五六七八九十百千]+)\s*(?:(?:份|张)(?:\s*(?:csv|文件|表格|表|数据集|数据表|数据))?"
            r"|个\s*(?:csv|文件|表格|表|数据集|数据表|数据))",
            question, re.IGNORECASE,
        ):
            return True
    return False


def _apply_explicit_changes(plan: dict, question: str, schema) -> dict:
    if not isinstance(plan, dict) or plan.get("status") != "ready":
        return plan
    if plan.get("confirmed", {}).keys() & (SUMMARY_TOOLS | {"derive"}):
        # Never rewrite the scope after the user has approved the displayed plan.
        return plan
    changed = apply_explicit_plan_changes(plan, question)
    if changed is plan or changed == plan:
        return plan
    confirmed = plan.get("confirmed", {})
    validated = validate_plan({"status": "ready", "steps": changed.get("steps", [])}, schema)
    if confirmed:
        validated["confirmed"] = dict(confirmed)
    return validated


def _check_followup_scope(text: str, parent: dict, plan: dict, schema) -> None:
    """Reject a plan that silently drops the scope of a simple aggregate follow-up."""
    metric = parent.get("metric")
    if not metric:
        return
    text = text.strip(" \t\r\n，,。.；;！!、?？")
    regroup = re.fullmatch(r"(?:再)?按(.+?)(?:统计|分组|汇总)", text)
    only = re.fullmatch(r"只看([^，,。；;]+)", text)
    filters = [s["arguments"] for s in plan["steps"] if s["tool"] == "filter"]
    aggregate = next((s["arguments"] for s in plan["steps"] if s["tool"] == "aggregate"), None)
    replaced = set()
    if regroup and regroup[1] in {c.name for c in schema.columns}:
        if not aggregate or aggregate["group_by"] != [regroup[1]]:
            raise PlanValidationError("计划没有按指定字段重新分组，请确认分组字段。")
    elif only and aggregate and not re.search(r"前\s*\d|最高|最低|第一名|排名", only[1]):
        # A value mentioned by this turn may replace the previous filter on
        # that field. Other filters must still hold on the selected table.
        replaced = {f["field"] for f in filters if str(f["value"]) and str(f["value"]) in only[1]}
        if not replaced:
            raise PlanValidationError("计划未包含本次指定的筛选值，请明确筛选字段和值。")
    else:
        return
    if aggregate["measure"] != metric["field"] or aggregate["operation"] != metric["operation"]:
        raise PlanValidationError("计划意外改变了原统计指标，请明确指标和计算方式。")
    if any(f not in filters and f["field"] not in replaced for f in parent["filters"]):
        raise PlanValidationError("计划遗漏了该表此前的筛选条件，请确认统计范围。")


def _context_plan_compatible(context: dict, schema) -> bool:
    plan = context.get("plan")
    if not isinstance(plan, dict) or plan.get("status") != "ready":
        return True
    try:
        validate_plan({"status": "ready", "steps": plan.get("steps", [])}, schema)
    except PlanValidationError:
        return False
    return True


def _current_context(session_id: str, session: dict, store) -> dict | None:
    context = store.get_current_context(session_id)
    if not isinstance(context, dict):
        return None
    file_ids = {file["file_id"] for file in session.get("files") or []}
    if context.get("file_id") not in file_ids:
        store.reset_context(session_id)
        return None
    return context


def _question_context(relation: str, parent: dict | None, scope: str,
                      referenced_message_id: str | None, last_request_file_id: str | None,
                      target_file_id: str, *, reset: bool = False) -> dict:
    return {
        "relation": relation,
        "scope": scope,
        "parent_context": parent,
        "referenced_message_id": referenced_message_id,
        "last_request_file_id": last_request_file_id,
        "target_file_id": target_file_id,
        "reset": reset,
    }


def _choose_context(session_id: str, session: dict, request: SessionQuestionRequest,
                    question: str, targets: list[str], store) -> dict:
    files = session.get("files") or []
    histories = store.list_analysis_contexts(session_id)
    current = _current_context(session_id, session, store)
    explicit = explicit_file_targets(question, files)
    if len(explicit) > 1:
        raise DataError("INVALID_ARGUMENT", "无法确定要分析哪一张数据表，请明确写出第几张表或文件名。")
    intent_text = after_file_switch(question, explicit[0]) if explicit else question
    # Resolve the table before classifying the follow-up. A new selection can
    # have its own history even when the previous table has no active plan.
    base = current
    if explicit:
        base = latest_context_for_file(histories, explicit[0]["file_id"])
    elif current and request.file_id and current.get("last_request_file_id") != request.file_id:
        base = latest_context_for_file(histories, request.file_id)
    relation_info = analyze_relation(
        intent_text, has_context=base is not None, has_history=bool(histories),
    )
    relation = relation_info["relation"]
    if relation_info["reset"]:
        store.reset_context(session_id)
        base = None
    result = {
        "relation": relation, "reset": relation_info["reset"],
        "reset_only": relation_info["reset_only"], "target_file_id": targets[0],
        "used_context": None, "parent_context": None, "scope": "full",
        "referenced_message_id": None, "direct": False, "file_switch_only": False,
        "context_relation": "standalone", "intent_text": intent_text,
    }
    if relation_info["reset_only"]:
        result["target_file_id"] = explicit[0]["file_id"] if len(explicit) == 1 else targets[0]
        result["context_relation"] = "reset"
        return result

    if re.fullmatch(r"(?:返回|回到|退回)上一(?:层|级)[。！!？?]?", intent_text):
        parent_id = (base or {}).get("drill_parent_id")
        previous = next((c for c in histories if c["message_id"] == parent_id), None)
        if not previous or previous["file_id"] != base["file_id"]:
            raise DataError("NOT_ANALYZABLE", "当前没有可返回的上一级下钻分析。")
        result.update({
            "relation": "history", "target_file_id": previous["file_id"], "used_context": previous,
            "parent_context": previous, "referenced_message_id": previous["message_id"],
            "context_relation": "history", "direct": True,
        })
        return result

    if explicit and not intent_text:
        target = explicit[0]["file_id"]
        if base is not None:
            result.update({
                "relation": "history", "target_file_id": target, "used_context": base,
                "parent_context": base, "referenced_message_id": base.get("message_id"),
                "context_relation": "history", "direct": True,
            })
        else:
            store.reset_context(session_id)
            result.update({
                "relation": "standalone", "target_file_id": target,
                "file_switch_only": True, "context_relation": "standalone",
            })
        return result

    if relation == "history":
        selected = resolve_history_reference(
            question, histories, file_id=explicit[0]["file_id"] if len(explicit) == 1 else None,
        )
        context = selected["context"]
        if context.get("file_id") not in {file["file_id"] for file in files}:
            raise DataError("INVALID_ARGUMENT", "引用的历史分析所依赖的数据表已不在当前会话中。", 409)
        if explicit:
            if len(explicit) != 1 or explicit[0]["file_id"] != context.get("file_id"):
                raise DataError("INVALID_ARGUMENT", "历史分析引用的数据表与当前明确指定的数据表不一致。")
        scope = selected["scope"]
        selected_context = context if scope == "full" else filter_only_context(context)
        result.update({
            "target_file_id": context["file_id"], "used_context": selected_context,
            "parent_context": context, "scope": scope,
            "referenced_message_id": selected["message_id"],
            "context_relation": "history",
            "direct": scope == "full" and is_pure_history_reference(intent_text, scope),
        })
        return result

    if base and (relation == "followup" or action_for(intent_text, base)):
        result.update({
            "target_file_id": base["file_id"], "used_context": base,
            "parent_context": base, "context_relation": "followup", "relation": "followup",
        })
        return result
    return result


def _informational_success(message_id: str, session: dict, file_id: str, store,
                           question_context: dict, text: str) -> dict:
    target = next((file for file in session.get("files") or [] if file["file_id"] == file_id),
                  session.get("file") or {})
    source = target.get("filename") or ""
    store.set_message_context_used(message_id, session["session_id"], file_id=file_id,
                                  question_context=question_context)
    response = {
        "status": "success",
        "columns": ["说明"],
        "rows": [[text]],
        "sql": "",
        "source": source,
        "message": text,
        "context_reset": True,
    }
    store.update_message_success(message_id, session["session_id"], response, {},
                                 context=None, file_id=file_id)
    return {
        **response,
        "message_id": message_id,
        "session_id": session["session_id"],
        "clarifications": {},
    }


def _result_reference_success(message_id: str, session: dict, file_id: str, store,
                              question_context: dict, field: str, value, text: str) -> dict:
    target = next((file for file in session.get("files") or [] if file["file_id"] == file_id),
                  session.get("file") or {})
    source = target.get("filename") or ""
    store.set_message_context_used(message_id, session["session_id"], file_id=file_id,
                                  question_context=question_context)
    response = {
        "status": "success",
        "columns": [field],
        "rows": [[value]],
        "sql": "",
        "source": source,
        "message": text,
    }
    store.update_message_success(message_id, session["session_id"], response, {},
                                 context=None, file_id=file_id)
    return {
        **response,
        "message_id": message_id,
        "session_id": session["session_id"],
        "clarifications": {},
    }


def _apply_result_reference(session_id: str, session: dict, request: SessionQuestionRequest,
                            question: str, selection: dict, store, message_id: str) -> dict | None:
    """Resolve "刚才最高的那个类别" server-side. Return a direct response or None.

    When the reference is used in a new analysis, mutate selection to carry a
    minimal trusted result_reference (field/value only) for the planner.
    """
    reference_request = result_reference_request(question)
    if reference_request is None:
        return None
    files = session.get("files") or []
    by_id = {file["file_id"]: file for file in files}
    parent = selection.get("parent_context")
    if not isinstance(parent, dict):
        parent = _current_context(session_id, session, store)
    if not isinstance(parent, dict) or parent.get("file_id") not in by_id:
        raise DataError("NOT_ANALYZABLE", "当前没有可引用的查询结果，请先完成一次聚合分析。")
    explicit = explicit_file_targets(question, files)
    if explicit and (len(explicit) != 1 or explicit[0]["file_id"] != parent["file_id"]):
        raise DataError("INVALID_ARGUMENT", "结果引用与当前明确指定的数据表不一致。")
    _ensure_session_files(session, store, [parent["file_id"]])
    result = store.get_message_result(session_id, parent["message_id"])
    if result is None:
        raise DataError("NOT_ANALYZABLE", "引用的历史查询结果不存在或已被清理。")
    reference = resolve_result_reference(parent, result, reference_request)
    relation = selection.get("context_relation") or "followup"
    if relation in ("standalone", "reset", "comparison"):
        relation = "followup"
    wrapper = _question_context(
        relation, parent, selection.get("scope", "full"), selection.get("referenced_message_id"),
        request.file_id, parent["file_id"], reset=selection.get("reset", False),
    )
    wrapper["result_reference"] = reference
    if reference_request["value_question"]:
        store.set_message_context_used(message_id, session_id, file_id=parent["file_id"],
                                      question_context=wrapper)
        direction = "低" if reference["direction"] == "min" else "高"
        text = f"上一次查询结果中指标最{direction}的{reference['field']}是 {reference['value']}。"
        return _result_reference_success(
            message_id, session, parent["file_id"], store, wrapper,
            reference["field"], reference["value"], text,
        )
    base = selection.get("used_context")
    used = dict(base) if isinstance(base, dict) else dict(parent)
    used["result_reference"] = reference
    selection.update({
        "target_file_id": parent["file_id"], "used_context": used,
        "parent_context": parent, "context_relation": relation,
        "scope": selection.get("scope", "full") if base is not None else "full",
        "direct": False, "result_reference": reference,
    })
    return None


def _analysis_turn(session, store, message_id, question, wrapper, action, answers, *, replay=False):
    """Bind analysis and any outstanding choices to the original session, file and parent."""
    session_id = session["session_id"]
    file_id = wrapper["target_file_id"]
    try:
        record = next((f for f in session["files"] if f["file_id"] == file_id), None)
        if not record:
            raise DataError("INVALID_ARGUMENT", "分析依赖的数据表已移除，请重新提问。", 409)
        _, text = strip_reset(question)
        text = after_file_switch(text, record)
        try:
            result = answer_analysis(session_id, file_id, text, action, wrapper, answers, replay=replay)
        except ChoiceRequired as choice:
            return _process_plan_result(session_id, message_id, file_id, {
                "status": "clarification_required", "id": choice.key,
                "question": choice.prompt, "options": choice.options,
                "pending_plan": {"kind": "session_analysis", "action": action},
            }, answers, store, question=question, question_context=wrapper)
        context = analysis_context(result, message_id, question, wrapper, answers)
        if action == "drilldown":
            # Replaying a level must preserve its original path.
            parent = wrapper.get("parent_context") or {}
            context["drill_parent_id"] = parent.get("drill_parent_id" if replay else "message_id")
        result.update(message_id=message_id, context=context, clarifications=answers)
        check_result_size(result)
        store.update_message_success(message_id, session_id, result, answers, context=context, file_id=file_id)
        return result
    except Exception as exc:
        if isinstance(exc, DataError) and exc.code == "NOT_ANALYZABLE":
            return _business_error(message_id, session_id, exc.code, exc.message, store, answers)
        return _handle_flow_exception(exc, message_id=message_id, session_id=session_id, answers=answers, store=store)


def _ask_initial(session_id: str, session: dict, request: SessionQuestionRequest, store) -> dict:
    question = (request.question or "").strip()
    message_id = store.add_message(session_id, question)
    answers: dict = {}
    files = session.get("files") or []
    reset, _ = strip_reset(question)
    if reset:
        store.reset_context(session_id)
    if _ambiguous_same_name_file(question, files):
        exc = DataError(
            "INVALID_ARGUMENT",
            "当前会话有多个同名数据表，请在问题中写明第几张表，或先重命名后再提问。",
        )
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise exc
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
            store.set_message_context_used(
                message_id, session_id, file_id=targets[0],
                question_context=_question_context(
                    "comparison", None, "full", None, request.file_id, targets[0],
                ),
            )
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

    try:
        selection = _choose_context(session_id, session, request, question, targets, store)
    except DataError as exc:
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise

    target_file_id = selection["target_file_id"]
    wrapper = _question_context(
        selection["context_relation"], selection.get("parent_context"), selection["scope"],
        selection.get("referenced_message_id"), request.file_id, target_file_id,
        reset=selection["reset"],
    )
    if selection["reset_only"]:
        store.reset_context(session_id)
        store.set_message_context_used(message_id, session_id, file_id=target_file_id,
                                      question_context=wrapper)
        return _informational_success(
            message_id, session, target_file_id, store, wrapper,
            "已清空当前分析上下文；历史消息仍保留，可继续引用或提出新的分析问题。",
        )
    if selection["file_switch_only"]:
        store.set_message_context_used(message_id, session_id, file_id=target_file_id,
                                      question_context=wrapper)
        return _informational_success(
            message_id, session, target_file_id, store, wrapper,
            "已切换当前数据表；该表没有可恢复的历史分析，请告诉我需要统计什么。",
        )

    parent = selection.get("parent_context") or {}
    action = (parent.get("analysis_action") if selection["direct"]
              else action_for(selection["intent_text"], selection.get("used_context")))
    try:
        direct_reference = None
        if action != "contribution" and not selection["direct"]:
            direct_reference = _apply_result_reference(
                session_id, session, request, question, selection, store, message_id,
            )
    except DataError as exc:
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise
    if direct_reference is not None:
        return direct_reference
    target_file_id = selection["target_file_id"]
    wrapper = _question_context(
        selection["context_relation"], selection.get("parent_context"), selection["scope"],
        selection.get("referenced_message_id"), request.file_id, target_file_id,
        reset=selection["reset"],
    )
    if selection.get("result_reference"):
        wrapper["result_reference"] = selection["result_reference"]
    store.set_message_context_used(message_id, session_id, file_id=target_file_id,
                                  question_context=wrapper)
    limitation = unsupported_context_request(question)
    if limitation is not None and (
        selection["used_context"] is not None or selection["relation"] in ("followup", "history")
    ):
        return _business_error(message_id, session_id, "OUT_OF_SCOPE", limitation, store, answers)
    if action:
        return _analysis_turn(session, store, message_id, question, wrapper, action, answers,
                              replay=selection["direct"])
    if parent.get("analysis_action") in ("comparison", "contribution", "drilldown"):
        return _business_error(message_id, session_id, "NOT_ANALYZABLE",
                               "请指定要继续分析的月份、比较方式或下钻维度，或提出完整的新问题。", store, answers)
    try:
        _ensure_session_files(session, store)
        file_id, file_record = _load_and_activate(session, store, target_file_id)
        schema = get_schema(file_id)
    except DataError as exc:
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise

    used_context = selection["used_context"]
    parent_context = selection.get("parent_context")
    if used_context is not None and (
        not compatible_with_schema(used_context, schema)
        or not _context_plan_compatible(used_context, schema)
    ):
        exc = DataError(
            "NOT_ANALYZABLE",
            "当前分析上下文与所选数据表的字段或类型不兼容，请明确新的分析指标，或重新开始分析。",
        )
        store.update_message_error(message_id, session_id, exc.code, exc.message, answers=answers)
        raise exc
    context_meta = {
        "parent_context": parent_context,
        "relation": selection["context_relation"] if used_context is not None or selection["direct"] else "standalone",
        "referenced_message_id": selection.get("referenced_message_id"),
        "last_request_file_id": request.file_id,
        "result_reference": selection.get("result_reference"),
    }
    try:
        if selection["direct"]:
            result = {**(parent_context or {}).get("plan", {}),
                      "confirmed": dict((parent_context or {}).get("confirmed", {}))}
            return _process_plan_result(
                session_id, message_id, file_id, result, answers, store, question=question,
                schema=schema, file_record=file_record, context_meta=context_meta,
                question_context=wrapper,
            )
        result = _planner(question, schema, context=used_context)
        if used_context is not None:
            result = _apply_explicit_changes(result, question, schema)
        return _process_plan_result(
            session_id, message_id, file_id, result, answers, store, question=question,
            schema=schema, file_record=file_record, context_meta=context_meta,
            question_context=wrapper,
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
    if pending_plan.get("kind") == "session_analysis":
        return _analysis_turn(session, store, message["message_id"], message["question"],
                              message["context_used"], pending_plan["action"], answers)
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
        target_file_id = (
            message.get("clarification_file_id") or message.get("file_id")
            or (message.get("context_used") or {}).get("target_file_id")
        )
        file_id, file_record = _load_and_activate(session, store, target_file_id)
        schema = get_schema(file_id)
    except DataError as exc:
        store.update_message_error(
            message["message_id"], session_id, exc.code, exc.message, answers=answers,
        )
        raise
    try:
        saved_context = message.get("context_used") or {}
        parent_context = saved_context.get("parent_context")
        result_reference = saved_context.get("result_reference")
        used_context = (
            filter_only_context(parent_context)
            if parent_context is not None and saved_context.get("scope") == "filters"
            else parent_context
        )
        if isinstance(used_context, dict) and isinstance(result_reference, dict):
            used_context = {**used_context, "result_reference": result_reference}
        if saved_context.get("relation") == "edit":
            used_context = _edit_scope(pending_plan)
        result = _planner(
            message["question"], schema, confirmed=answers, pending_plan=pending_plan,
            context=used_context,
        )
        if parent_context is not None and saved_context.get("relation") != "edit":
            result = _apply_explicit_changes(result, message["question"], schema)
        return _process_plan_result(
            session_id, message["message_id"], file_id, result, answers, store,
            question=message["question"], schema=schema, file_record=file_record,
            context_meta={
                "parent_context": parent_context,
                "relation": saved_context.get("relation", "standalone"),
                "referenced_message_id": saved_context.get("referenced_message_id"),
                "last_request_file_id": saved_context.get("last_request_file_id"),
                "result_reference": result_reference,
            },
            question_context=saved_context,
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


def _edit_scope(plan):
    # Explicit form values are supplied by the user, never by a model.
    return {"filters": [s["arguments"] for s in plan["steps"] if s["tool"] == "filter"]}


def _edit_shape(plan):
    return [s["tool"] for s in plan["steps"] if s["tool"] not in ("filter", "sort", "limit")]


@router.post("/api/sessions/{session_id}/messages/{source_id}/rerun")
def rerun_plan(session_id: str, source_id: str, request: PlanEditRequest) -> dict:
    """Apply edits to an immutable single-table result and append a new message."""
    with _question_lock:
        store = get_store()
        session = store.get_session_file(session_id)
        source = store.get_message_result(session_id, source_id)
        if not session or not source:
            raise DataError("INVALID_ARGUMENT", "原分析不存在，请刷新会话。", 404)
        parent = source.get("context") or {}
        if parent.get("file_id") != request.file_id or not source.get("plan"):
            raise DataError("INVALID_ARGUMENT", "请在原数据表中调整单表 Agent 结果。", 409)
        _ensure_session_files(session, store, [request.file_id])
        file_id, record = _load_and_activate(session, store, request.file_id)
        schema = get_schema(file_id)
        question = "调整分析条件并重新计算"
        try:
            plan = validate_plan({"status": "ready", "steps": request.steps}, schema)
            if _edit_shape(plan) != _edit_shape(source["plan"]):
                raise PlanValidationError("请保留原分析的计算类型。更换分析类型时请重新提问。")
            previous = next((s["arguments"] for s in source["plan"]["steps"] if s["tool"] == "aggregate"), None)
            for step in plan["steps"]:
                args = step["arguments"]
                if step["tool"] == "aggregate" and previous and args["measure"] == previous["measure"]:
                    args["measure_kind"] = previous["measure_kind"]
            result = _planner(question, schema, pending_plan=plan, context=_edit_scope(plan))
        except PlanValidationError as exc:
            raise DataError("INVALID_ARGUMENT", str(exc)) from None
        message_id = store.add_message(session_id, question)
        wrapper = _question_context("edit", parent, "full", source_id, file_id, file_id)
        store.set_message_context_used(message_id, session_id, file_id=file_id, question_context=wrapper)
        try:
            return _process_plan_result(
                session_id, message_id, file_id, result, {}, store,
                question=question, schema=schema, file_record=record,
                context_meta=wrapper, question_context=wrapper,
            )
        except Exception as exc:
            return _handle_flow_exception(exc, message_id=message_id, session_id=session_id, answers={}, store=store)


@router.post("/api/sessions/{session_id}/questions")
def ask_session_question(session_id: str, request: SessionQuestionRequest) -> dict:
    with _question_lock:
        return _ask_session_question(session_id, request)
