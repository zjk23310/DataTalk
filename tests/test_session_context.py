from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk import data_service, history
from datatalk.app import app

ROOT = Path(__file__).resolve().parents[1]
SALES = (ROOT / "data/sample_sales.csv").read_bytes()
TIME = (ROOT / "data/time_stats_duration.csv").read_bytes()


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def upload(client, name, content):
    response = client.post("/api/files", files={"file": (name, content, "text/csv")})
    assert response.status_code == 200, response.text
    return response.json()


def session(client, file_ids):
    response = client.post("/api/sessions", json={"file_id": file_ids[0]})
    assert response.status_code == 200, response.text
    sid = response.json()["session_id"]
    for file_id in file_ids[1:]:
        attached = client.post(f"/api/sessions/{sid}/files", json={"file_id": file_id})
        assert attached.status_code == 200, attached.text
    return sid


def ask(client, sid, question, plan=None, *, file_id=None, status=200):
    body = {"question": question}
    if file_id is not None:
        body["file_id"] = file_id
    with patch("datatalk.agent_planner._request", return_value=plan) as model:
        response = client.post(f"/api/sessions/{sid}/questions", json=body)
    assert response.status_code == status, response.text
    return response.json(), model


def plan(*steps, confirmed=None):
    result = {"status": "ready", "steps": list(steps)}
    if confirmed is not None:
        result["confirmed"] = confirmed
    return result


def aggregate(operation="sum", group_by=("商品类别",), measure="订单金额"):
    return {"tool": "aggregate", "arguments": {
        "measure": measure, "operation": operation, "group_by": list(group_by),
        "measure_kind": "other",
    }}


def sort_desc():
    return {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}}


def completed():
    return {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}}


def region(value="华南"):
    return {"tool": "filter", "arguments": {"field": "销售地区", "operator": "eq", "value": value}}


def test_sales_followups_inherit_modify_clear_and_reference_first(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])

    first = plan(completed(), aggregate(), sort_desc())
    data, model = ask(client, sid, "统计已完成订单各商品类别的销售总额。", first, file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]
    assert data["context"]["filters"] == done_filters()
    assert data["context"]["filter_sources"][0]["source"] == "current"
    assert model.call_count == 1

    data, model = ask(client, sid, "再按销售地区统计。", plan(completed(), aggregate(group_by=["销售地区"]), sort_desc()), file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["华南", 644], ["华北", 418], ["华东", 370]]
    assert data["context"]["filters"] == done_filters()
    assert data["context"]["filter_sources"][0]["source"] == "inherited"
    assert model.call_args.kwargs["context"]["filters"] == done_filters()

    data, model = ask(client, sid, "只看华南地区。", plan(completed(), region(), aggregate(group_by=["销售地区"]), sort_desc()), file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["华南", 644]]
    assert data["context"]["filters"] == [*done_filters(), {"field": "销售地区", "operator": "eq", "value": "华南"}]
    assert [item["source"] for item in data["context"]["filter_sources"]] == ["inherited", "current"]
    assert model.call_args.kwargs["context"]["filters"] == done_filters()

    data, _ = ask(client, sid, "改成平均订单金额。", plan(
        completed(), region(), aggregate(operation="avg", group_by=["销售地区"]), sort_desc(),
    ), file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["华南", pytest.approx(644 / 3)]]
    assert data["context"]["metric"]["operation"] == "avg"

    # The model forgets to remove the region filter; the explicit-change layer
    # must still make "取消地区限制" mean what the user asked.
    data, _ = ask(client, sid, "取消地区限制。", plan(
        completed(), region(), aggregate(operation="avg", group_by=["销售地区"]), sort_desc(),
    ), file_id=fid)
    assert data["status"] == "success"
    assert data["context"]["filters"] == done_filters()
    assert data["rows"] == [
        ["华南", pytest.approx(644 / 3)],
        ["华东", pytest.approx(370 / 3)],
        ["华北", pytest.approx(418 / 4)],
    ]

    # A pure reference is re-executed from the stored plan; no model request.
    data, model = ask(client, sid, "回到第一次查询的统计口径。", None, file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]
    assert model.call_count == 0
    assert data["context"]["referenced_message_id"] == data["context"]["parent_message_id"]
    assert data["context"]["filter_sources"][0]["source"] == "inherited"

    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == data["message_id"]
    assert len(detail["messages"]) == 6
    assert detail["messages"][1]["file_id"] == fid
    assert detail["messages"][1]["context_used"]["relation"] == "followup"


def done_filters():
    return [{"field": "订单状态", "operator": "eq", "value": "已完成"}]


def student_filter(field, value, operator="eq"):
    return {"tool": "filter", "arguments": {"field": field, "operator": operator, "value": value}}


def test_student_followups_change_measure_and_reference_earlier_average(client):
    data = (
        "学号,班级,科目,成绩\n"
        "S1,一班,数学,70\nS1,一班,数学,80\nS2,一班,数学,55\n"
        "S3,二班,数学,90\nS4,二班,数学,60\nS5,二班,数学,60\n"
        "S1,一班,语文,75\nS2,一班,语文,65\nS3,二班,语文,80\nS4,二班,语文,50\n"
    ).encode()
    fid = upload(client, "student_scores.csv", data)["file_id"]
    sid = session(client, [fid])

    data, _ = ask(client, sid, "统计各班级的平均成绩。", plan(
        {"tool": "aggregate", "arguments": {
            "measure": "成绩", "operation": "avg", "group_by": ["班级"], "measure_kind": "other",
        }},
    ), file_id=fid)
    assert dict(data["rows"]) == {"一班": pytest.approx(69), "二班": pytest.approx(68)}

    data, _ = ask(client, sid, "只看数学成绩。", plan(
        student_filter("科目", "数学"),
        {"tool": "aggregate", "arguments": {
            "measure": "成绩", "operation": "avg", "group_by": ["班级"], "measure_kind": "other",
        }},
    ), file_id=fid)
    assert dict(data["rows"]) == {"一班": pytest.approx(205 / 3), "二班": pytest.approx(70)}

    data, _ = ask(client, sid, "哪个班最高？", plan(
        student_filter("科目", "数学"),
        {"tool": "aggregate", "arguments": {
            "measure": "成绩", "operation": "avg", "group_by": ["班级"], "measure_kind": "other",
        }},
        sort_desc(), {"tool": "limit", "arguments": {"count": 1}},
    ), file_id=fid)
    assert data["rows"] == [["二班", pytest.approx(70)]]

    data, _ = ask(client, sid, "改为统计60分及以上的及格人数。", plan(
        student_filter("科目", "数学"), student_filter("成绩", 60, "gte"),
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "distinct_count", "group_by": ["班级"],
            "measure_kind": "other",
        }},
        sort_desc(),
    ), file_id=fid)
    assert data["rows"] == [["二班", 3], ["一班", 1]]
    assert data["context"]["metric"]["operation"] == "distinct_count"
    assert [item["source"] for item in data["context"]["filter_sources"]] == [
        "inherited", "current",
    ]

    data, _ = ask(client, sid, "只看一班。", plan(
        student_filter("班级", "一班"), student_filter("科目", "数学"),
        student_filter("成绩", 60, "gte"),
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "distinct_count", "group_by": ["班级"],
            "measure_kind": "other",
        }},
        sort_desc(),
    ), file_id=fid)
    assert data["rows"] == [["一班", 1]]

    # The earlier all-subject average is the unique best descriptor match.
    data, model = ask(client, sid, "回到之前的平均成绩分析。", None, file_id=fid)
    assert data["status"] == "success"
    assert model.call_count == 0
    assert dict(data["rows"]) == {"一班": pytest.approx(69), "二班": pytest.approx(68)}


def test_multi_file_switch_inherits_correct_source_and_references_prior_table(client):
    first_id = upload(client, "first_sales.csv", SALES)["file_id"]
    second_id = upload(client, "second_sales.csv", SALES)["file_id"]
    sid = session(client, [first_id, second_id])

    # First table: completed orders by category (650 / 532 / 250).
    data, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                  plan(completed(), aggregate(), sort_desc()), file_id=first_id)
    assert data["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]

    # Explicit natural-language switch overrides the still-stale UI file_id.
    switched, model = ask(client, sid, "换到第二张表，统计各商品类别的订单金额合计。",
                          plan(aggregate(), sort_desc()), file_id=first_id)
    assert switched["status"] == "success"
    assert switched["source"] == "second_sales.csv"
    assert switched["rows"] == [["食品", 785], ["家居", 532], ["文具", 330]]
    assert model.call_args.kwargs["context"] is None

    # A follow-up with the same stale UI file_id must keep the second table's
    # active context instead of silently switching back to the first table.
    follow, model = ask(client, sid, "只看食品类别。", plan(
        {"tool": "filter", "arguments": {
            "field": "商品类别", "operator": "eq", "value": "食品"}},
        aggregate(), sort_desc(),
    ), file_id=first_id)
    assert follow["status"] == "success"
    assert follow["source"] == "second_sales.csv"
    assert follow["rows"] == [["食品", 785]]
    assert model.call_args.kwargs["context"]["filters"] == []

    # A pure table switch restores the latest analysis on the first table.
    restored, model = ask(client, sid, "换回第一张表。", None, file_id=first_id)
    assert restored["status"] == "success"
    assert restored["source"] == "first_sales.csv"
    assert restored["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]
    assert model.call_count == 0

    # Referencing another table restores its most recent analysis, not a
    # different table's similarly shaped result.
    referenced, model = ask(client, sid, "引用第二张表之前的分析。", None, file_id=first_id)
    assert referenced["status"] == "success"
    assert referenced["source"] == "second_sales.csv"
    assert referenced["rows"] == [["食品", 785]]
    assert model.call_count == 0


def test_three_tables_restore_and_modify_independent_contexts_after_restart(client):
    sales = upload(client, "sales.csv", SALES)["file_id"]
    scores = upload(client, "scores.csv", (
        "班级,科目,成绩\n一班,数学,80\n一班,数学,90\n二班,数学,60\n一班,语文,50\n"
    ).encode())["file_id"]
    time = upload(client, "time.csv", TIME)["file_id"]
    sid = session(client, [sales, scores, time])
    first, _ = ask(client, sid, "统计各商品类别已完成订单的订单金额合计",
                   plan(completed(), aggregate()), file_id=sales)
    math = student_filter("科目", "数学")
    average = aggregate("avg", ["班级"], "成绩")
    second, _ = ask(client, sid, "统计各班级数学平均成绩", plan(math, average), file_id=scores)
    duration = aggregate("sum", ["应用"], "使用时长")
    duration["arguments"]["measure_kind"] = "duration"
    third, _ = ask(client, sid, "统计各应用的使用时长", plan(duration), file_id=time)
    for choice in ("minutes", "hours"):
        third = client.post(f"/api/sessions/{sid}/questions", json={
            "clarification_id": third["clarification_id"], "choice": choice,
        }).json()
    assert dict(third["rows"])["浏览器"] == pytest.approx(145 / 60)

    if data_service._current is not None:
        data_service._current.db.close()
        data_service._current = None
    history.reset_store()

    # The UI can keep submitting the last selected file throughout all switches.
    filtered, model = ask(client, sid, "第二张表只看一班", plan(
        math, student_filter("班级", "一班"), average,
    ), file_id=time)
    assert filtered["rows"] == [["一班", 85]]
    assert model.call_args.kwargs["context"]["message_id"] == second["message_id"]
    minutes, model = ask(client, sid, "第三张表换成分钟显示", plan(duration), file_id=time)
    assert minutes["clarifications"] == {"input_unit": "minutes", "output_unit": "minutes"}
    assert dict(minutes["rows"])["浏览器"] == 145
    assert model.call_args.kwargs["context"]["message_id"] == third["message_id"]
    grouped, model = ask(client, sid, "换回第一张表，再按销售地区统计",
                         plan(completed(), aggregate(group_by=["销售地区"])), file_id=time)
    assert model.call_args.kwargs["context"]["message_id"] == first["message_id"]
    assert dict(grouped["rows"]) == {"华东": 370, "华北": 418, "华南": 644}
    assert grouped["context"]["filters"] == done_filters()

    # Restore the latest modified state, even when the same table has older snapshots.
    for _ in range(3):
        for question, expected in (("换回第二张表", filtered), ("切回 TIME.CSV", minutes),
                                   ("回到第一张表", grouped)):
            restored, model = ask(client, sid, question, file_id=time)
            model.assert_not_called()
            assert restored["context"]["file_id"] == expected["context"]["file_id"]
            assert restored["rows"] == expected["rows"]
            assert restored["clarifications"] == expected["clarifications"]


@pytest.mark.parametrize("question", [
    "换回第一张表，再按销售地区统计", "回到第一张表，再按销售地区统计",
    "第一张表再按销售地区统计", "切回 SALES.csv，再按销售地区统计",
])
def test_table_followup_uses_latest_snapshot_not_older_matching_group(client, question):
    first = upload(client, "sales.csv", SALES)["file_id"]
    second = upload(client, "other.csv", SALES)["file_id"]
    sid = session(client, [first, second])
    by_region = aggregate(group_by=["销售地区"])
    ask(client, sid, "各销售地区订单金额合计", plan(by_region), file_id=first)
    latest, _ = ask(client, sid, "已完成订单各商品类别销售额", plan(completed(), aggregate()), file_id=first)
    ask(client, sid, "统计华南订单合计", plan(region(), aggregate()), file_id=second)
    result, model = ask(client, sid, question, plan(completed(), by_region), file_id=second)
    assert model.call_args.kwargs["context"] == latest["context"]
    assert result["context"]["parent_message_id"] == latest["message_id"]
    assert dict(result["rows"]) == {"华东": 370, "华北": 418, "华南": 644}


def test_switch_cannot_silently_skip_filters_or_reuse_another_table(client):
    first = upload(client, "sales.csv", SALES)["file_id"]
    second = upload(client, "other.csv", SALES)["file_id"]
    sid = session(client, [first, second])
    sales, _ = ask(client, sid, "各商品类别已完成订单的销售额", plan(completed(), aggregate()), file_id=first)
    other, model = ask(client, sid, "换到第二张表，统计各商品类别订单金额合计", plan(aggregate()), file_id=first)
    assert model.call_args.kwargs["context"] is None
    assert other["context"]["file_id"] == second

    for question, incomplete in (
        ("第一张表只看华南", plan(completed(), aggregate())),
        ("第一张表只看华南", plan(region(), aggregate())),
        ("回到第一张表，再按销售地区统计", plan(aggregate(group_by=["销售地区"]))),
        ("换回第一张表，再按销售地区统计", plan(completed(), aggregate())),
    ):
        rejected, model = ask(client, sid, question, incomplete, file_id=first)
        assert model.call_args.kwargs["context"]["message_id"] == sales["message_id"]
        assert rejected["code"] == "NOT_ANALYZABLE"
    invalid, model = ask(client, sid, "第三张表只看华南", file_id=first, status=400)
    model.assert_not_called()
    assert invalid["code"] == "INVALID_ARGUMENT"
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == other["message_id"]
    restored, model = ask(client, sid, "换回第一张表", file_id=second)
    model.assert_not_called()
    assert restored["rows"] == sales["rows"]


def test_return_from_table_without_history_and_start_independent_query(client):
    first = upload(client, "sales.csv", SALES)["file_id"]
    second = upload(client, "new.csv", SALES)["file_id"]
    sid = session(client, [first, second])
    sales, _ = ask(client, sid, "各商品类别已完成订单的销售额", plan(completed(), aggregate()), file_id=first)
    empty, model = ask(client, sid, "切换到第二张表", file_id=first)
    model.assert_not_called()
    assert "没有可恢复" in empty["message"]
    result, model = ask(client, sid, "回到第一张表，只看华南", plan(completed(), region(), aggregate()))
    assert model.call_args.kwargs["context"]["message_id"] == sales["message_id"]
    assert dict(result["rows"]) == {"家居": 324, "食品": 320}
    new, model = ask(client, sid, "换到第一张表，统计所有订单各商品类别的销售额", plan(aggregate()))
    assert model.call_args.kwargs["context"] is None
    assert new["context"]["filters"] == []


def test_long_session_can_reference_first_and_model_context_is_bounded(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first = plan(completed(), aggregate(), sort_desc())
    ask(client, sid, "统计已完成订单各商品类别的销售总额。", first, file_id=fid)
    stable = plan(aggregate(), sort_desc())
    for _ in range(2, 51):
        data, _ = ask(client, sid, "统计各商品类别的销售总额。", stable, file_id=fid)
        assert data["status"] == "success"

    data, model = ask(client, sid, "回到第一次查询的统计口径。", None, file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]
    assert model.call_count == 0

    # A non-reference follow-up sends only one selected context, never all 50.
    follow = plan(completed(), {"tool": "filter", "arguments": {
        "field": "商品类别", "operator": "eq", "value": "食品"}}, aggregate(), sort_desc())
    data, model = ask(client, sid, "只看食品类别。", follow, file_id=fid)
    assert data["status"] == "success"
    sent = model.call_args.kwargs["context"]
    assert sent["filters"] == done_filters()
    assert "steps" in sent["plan"]
    assert len(str(sent)) < 4000
    detail = client.get(f"/api/sessions/{sid}").json()
    assert len(detail["messages"]) == 52


def test_history_reference_ambiguity_and_cross_session_ids_are_rejected(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first_plan = plan(completed(), aggregate(), sort_desc())
    for _ in range(2):
        ask(client, sid, "统计已完成订单各商品类别的销售总额。", first_plan, file_id=fid)

    ambiguous, model = ask(client, sid, "回到按商品类别统计的结果。", None, file_id=fid, status=400)
    assert ambiguous["code"] == "NOT_ANALYZABLE"
    assert "多个候选" in ambiguous["message"]
    assert model.call_count == 0

    other_sid = session(client, [upload(client, "other_sales.csv", SALES)["file_id"]])
    other = ask(client, other_sid, "统计各商品类别的销售总额。", plan(aggregate(), sort_desc()))
    other_message_id = other[0]["message_id"]
    bad, model = ask(client, sid, f"回到 {other_message_id} 的分析结果。", None, file_id=fid, status=400)
    assert bad["code"] == "NOT_ANALYZABLE"
    assert model.call_count == 0

    missing, model = ask(client, sid, "重新执行第九个问题。", None, file_id=fid, status=400)
    assert missing["code"] == "NOT_ANALYZABLE"
    assert model.call_count == 0


def test_explicit_clear_and_modify_commands_apply_to_inherited_plan(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    food = {"tool": "filter", "arguments": {
        "field": "商品类别", "operator": "eq", "value": "食品"}}
    base = plan(completed(), food, aggregate(), sort_desc(), {"tool": "limit", "arguments": {"count": 10}})
    data, _ = ask(client, sid, "统计已完成订单中食品类别的销售总额。", base, file_id=fid)
    assert data["rows"] == [["食品", 650]]

    # The model keeps both filters; the explicit command removes only the
    # order-status condition and leaves the category condition intact.
    data, _ = ask(client, sid, "不限制订单状态了。", plan(
        completed(), food, aggregate(), sort_desc(), {"tool": "limit", "arguments": {"count": 10}},
    ), file_id=fid)
    assert data["status"] == "success"
    assert data["context"]["filters"] == [{
        "field": "商品类别", "operator": "eq", "value": "食品"}]
    assert data["rows"] == [["食品", 785]]

    data, _ = ask(client, sid, "忽略之前的筛选条件。", plan(
        food, aggregate(), sort_desc(), {"tool": "limit", "arguments": {"count": 10}},
    ), file_id=fid)
    assert data["context"]["filters"] == []
    assert data["rows"] == [["食品", 785], ["家居", 532], ["文具", 330]]

    data, _ = ask(client, sid, "不要分组。", plan(
        aggregate(), sort_desc(), {"tool": "limit", "arguments": {"count": 10}},
    ), file_id=fid)
    assert data["context"]["group_by"] == []
    assert data["rows"] == [[1647]]

    data, _ = ask(client, sid, "显示全部结果。", plan(
        aggregate(group_by=[]), sort_desc(), {"tool": "limit", "arguments": {"count": 10}},
    ), file_id=fid)
    assert data["context"]["limit"] is None
    assert not any(step["tool"] == "limit" for step in data["plan"]["steps"])
    assert data["rows"] == [[1647]]


def test_result_value_reference_is_resolved_server_side_without_model(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                   plan(completed(), aggregate(), sort_desc()), file_id=fid)

    data, model = ask(client, sid, "刚才最高的那个类别是什么？", None, file_id=fid)
    assert data["status"] == "success"
    assert data["columns"] == ["商品类别"]
    assert data["rows"] == [["食品"]]
    assert model.call_count == 0
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == first["message_id"]
    assert detail["messages"][-1]["context_used"]["result_reference"]["field"] == "商品类别"


def test_result_reference_can_supply_a_filter_value_without_full_rows(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    ask(client, sid, "统计已完成订单各商品类别的销售总额。",
        plan(completed(), aggregate(), sort_desc()), file_id=fid)

    data, model = ask(client, sid, "只看刚才最高的那个类别。", plan(
        completed(), {"tool": "filter", "arguments": {
            "field": "商品类别", "operator": "eq", "value": "食品"}},
        aggregate(), sort_desc(),
    ), file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["食品", 650]]
    assert [item["source"] for item in data["context"]["filter_sources"]] == [
        "inherited", "result_reference",
    ]
    sent = model.call_args.kwargs["context"]
    assert sent["result_reference"]["field"] == "商品类别"
    assert sent["result_reference"]["value"] == "食品"
    assert "rows" not in sent and "sql" not in sent


def test_context_filter_source_cannot_add_unverified_value_or_lose_last_success(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                   plan(completed(), aggregate(), sort_desc()), file_id=fid)
    assert first["status"] == "success"

    rejected, model = ask(client, sid, "只看华南地区。", plan(
        completed(),
        {"tool": "filter", "arguments": {
            "field": "商品类别", "operator": "eq", "value": "食品"}},
        region(), aggregate(group_by=["销售地区"]), sort_desc(),
    ), file_id=fid)
    assert rejected["status"] == "error"
    assert rejected["code"] == "NOT_ANALYZABLE"
    assert model.call_count == 1

    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == first["message_id"]
    assert detail["messages"][-1]["status"] == "error"


def test_agent_aggregate_continues_into_monthly_comparison_and_contribution(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, "统计已完成订单各地区的销售总额。",
                   plan(completed(), aggregate(group_by=["销售地区"])), file_id=fid)
    monthly, model = ask(client, sid, "将刚才按地区分析的结果改成按月份分析。")
    model.assert_not_called()
    assert monthly["context"]["parent_message_id"] == first["message_id"]
    assert monthly["columns"] == ["订单日期", "value"]
    assert dict(monthly["rows"])["2026-02-01"] == 540
    compared, model = ask(client, sid, "2月比1月增长了多少？")
    model.assert_not_called()
    assert compared["scope"]["comparison"] == "mom"
    assert compared["scope"]["filters"] == done_filters()
    assert compared["change"] == 292
    split, model = ask(client, sid, "哪些商品类别贡献最大？")
    model.assert_not_called()
    assert split["rows"][0] == ["食品", 160, 320, 160, pytest.approx(160 / 292)]
    assert sum(row[3] for row in split["rows"]) == compared["change"]


@pytest.mark.parametrize("end,valid", [("2026-02-28", True), ("2026-02-20", False)])
def test_comparison_inherits_only_whole_month_from_agent_date_range(client, end, valid):
    fid = upload(client, "orders.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, f"统计2026-02-01至{end}的已完成订单金额合计", plan(
        completed(), student_filter("订单日期", "2026-02-01", "gte"),
        student_filter("订单日期", end, "lte"), aggregate(group_by=[]),
    ))
    assert first["status"] == "success"
    result, model = ask(client, sid, "环比呢？")
    model.assert_not_called()
    if valid:
        assert result["change"] == 292
        assert result["scope"]["month"] == "2026-02"
        assert result["scope"]["filters"] == done_filters()
    else:
        assert result["code"] == "NOT_ANALYZABLE"
        assert client.get(f"/api/sessions/{sid}").json()["context"] == first["context"]


def test_historical_result_comparison_is_still_an_explicit_limit(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                   plan(completed(), aggregate(), sort_desc()), file_id=fid)
    limited, model = ask(client, sid, "和上一次的统计结果进行比较。", file_id=fid)
    assert limited["status"] == "error"
    assert limited["code"] == "OUT_OF_SCOPE"
    assert model.call_count == 0
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == first["message_id"]


def test_context_references_use_only_selected_filters(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    ask(client, sid, "统计已完成订单各商品类别的销售总额。",
        plan(completed(), aggregate(), sort_desc()), file_id=fid)
    ask(client, sid, "再按销售地区统计。", plan(
        completed(), aggregate(group_by=["销售地区"]), sort_desc(),
    ), file_id=fid)
    third, _ = ask(client, sid, "只看华南地区。", plan(
        completed(), region(), aggregate(group_by=["销售地区"]), sort_desc(),
    ), file_id=fid)
    assert third["context"]["filters"] == [*done_filters(), {
        "field": "销售地区", "operator": "eq", "value": "华南"}]

    data, model = ask(client, sid, "使用第三次查询的筛选条件，统计各商品类别的订单金额合计。", plan(
        completed(), region(), aggregate(group_by=["商品类别"]), sort_desc(),
    ), file_id=fid)
    assert data["status"] == "success"
    assert data["rows"] == [["家居", 324], ["食品", 320]]
    assert data["context"]["relation"] == "history"
    assert data["context"]["scope"] == "full"
    assert [item["source"] for item in data["context"]["filter_sources"]] == [
        "inherited", "inherited",
    ]
    sent = model.call_args.kwargs["context"]
    assert sent["scope"] == "filters" and sent["plan"] is None
    assert sent["filters"] == [*done_filters(), {
        "field": "销售地区", "operator": "eq", "value": "华南"}]


def test_reset_then_new_question_does_not_inherit_old_filters(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    ask(client, sid, "统计已完成订单各商品类别的销售总额。",
        plan(completed(), aggregate(), sort_desc()), file_id=fid)

    data, model = ask(client, sid, "重新开始分析，统计各商品类别的销售总额。",
                      plan(aggregate(), sort_desc()), file_id=fid)
    assert data["status"] == "success"
    assert data["context"]["filters"] == []
    assert model.call_args.kwargs["context"] is None


def test_pending_clarification_does_not_replace_last_successful_context(client):
    sales_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    time_id = upload(client, "time_stats_duration.csv", TIME)["file_id"]
    sid = session(client, [sales_id, time_id])
    first, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                   plan(completed(), aggregate(), sort_desc()), file_id=sales_id)

    duration_plan = plan(
        {"tool": "aggregate", "arguments": {
            "measure": "使用时长", "operation": "sum", "group_by": ["应用"],
            "measure_kind": "duration",
        }},
        sort_desc(),
    )
    with patch("datatalk.agent_planner._request", return_value=duration_plan):
        pending = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "换到第二张表，统计各应用的使用时长。", "file_id": sales_id,
        })
    assert pending.status_code == 200, pending.text
    assert pending.json()["status"] == "clarification_required"
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == first["message_id"]

    # Complete the clarification and verify the time context becomes active.
    with patch("datatalk.agent_planner._request", return_value=duration_plan):
        second = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "换到第二张表，统计各应用的使用时长。",
            "clarification_id": pending.json()["clarification_id"], "choice": "minutes",
        })
        assert second.json()["id"] == "output_unit"
        final = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "换到第二张表，统计各应用的使用时长。",
            "clarification_id": second.json()["clarification_id"], "choice": "hours",
        })
    assert final.status_code == 200, final.text
    assert final.json()["status"] == "success"
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["file_id"] == time_id
    assert detail["context"]["message_id"] == final.json()["message_id"]


@pytest.mark.parametrize("damage", ["changed", "deleted"])
def test_changed_or_deleted_file_blocks_context_reuse(client, damage):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    first, _ = ask(client, sid, "统计已完成订单各商品类别的销售总额。",
                   plan(completed(), aggregate(), sort_desc()), file_id=fid)
    path = history.default_data_dir() / "files" / f"{fid}.csv"
    if damage == "changed":
        content = bytearray(path.read_bytes())
        index = content.index(b"160")
        content[index:index + 3] = b"161"
        path.write_bytes(content)
    else:
        path.unlink()

    failed, model = ask(client, sid, "只看华南地区。", plan(
        completed(), region(), aggregate(group_by=["销售地区"]), sort_desc(),
    ), file_id=fid, status=409 if damage == "changed" else 404)
    assert failed["code"] == "INVALID_ARGUMENT"
    assert model.call_count == 0
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["message_id"] == first["message_id"]
    assert detail["file"]["available"] is False


def test_duplicate_filenames_require_an_ordinal_disambiguation(client):
    first_id = upload(client, "duplicate.csv", SALES)["file_id"]
    second_id = upload(client, "duplicate.csv", SALES)["file_id"]
    sid = session(client, [first_id, second_id])

    ambiguous, model = ask(client, sid, "使用 duplicate.csv 统计各商品类别的订单金额合计。",
                           None, file_id=first_id, status=400)
    assert ambiguous["code"] == "INVALID_ARGUMENT"
    assert "同名数据表" in ambiguous["message"]
    assert model.call_count == 0

    data, _ = ask(client, sid, "第一张表各商品类别的订单金额合计是多少。",
                  plan(aggregate(), sort_desc()), file_id=first_id)
    assert data["status"] == "success"
    assert data["rows"] == [["食品", 785], ["家居", 532], ["文具", 330]]


def test_detaching_the_active_secondary_file_clears_current_context(client):
    first_id = upload(client, "first_sales.csv", SALES)["file_id"]
    second_id = upload(client, "second_sales.csv", SALES)["file_id"]
    sid = session(client, [first_id, second_id])
    ask(client, sid, "统计第二张表各商品类别的订单金额合计。",
        plan(aggregate(), sort_desc()), file_id=second_id)
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"]["file_id"] == second_id

    removed = client.delete(f"/api/sessions/{sid}/files/{second_id}")
    assert removed.status_code == 200, removed.text
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"] is None
    assert [file["file_id"] for file in detail["files"]] == [first_id]


def test_session_isolation_and_context_survives_restart(client):
    first_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    second_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    first_sid = session(client, [first_id])
    second_sid = session(client, [second_id])
    plan_one = plan(completed(), aggregate(), sort_desc())
    plan_two = plan(aggregate(), sort_desc())
    ask(client, first_sid, "统计已完成订单各商品类别的销售总额。", plan_one, file_id=first_id)
    ask(client, second_sid, "统计各商品类别的销售总额。", plan_two, file_id=second_id)

    if data_service._current is not None:
        data_service._current.db.close()
    data_service._current = None
    history.reset_store()

    detail_first = client.get(f"/api/sessions/{first_sid}").json()
    detail_second = client.get(f"/api/sessions/{second_sid}").json()
    assert detail_first["context"]["filters"] == done_filters()
    assert detail_second["context"]["filters"] == []
    assert detail_first["context"]["message_id"] != detail_second["context"]["message_id"]

    data, model = ask(client, first_sid, "只看华南地区。", plan(
        completed(), region(), aggregate(group_by=["商品类别"]), sort_desc(),
    ), file_id=first_id)
    assert data["status"] == "success"
    assert model.call_args.kwargs["context"]["filters"] == done_filters()


def test_reset_clears_only_current_context_and_history_stays_referenceable(client):
    fid = upload(client, "sample_sales.csv", SALES)["file_id"]
    sid = session(client, [fid])
    ask(client, sid, "统计已完成订单各商品类别的销售总额。",
        plan(completed(), aggregate(), sort_desc()), file_id=fid)

    data, model = ask(client, sid, "重新开始分析。", None, file_id=fid)
    assert data["status"] == "success"
    assert data["context_reset"] is True
    assert model.call_count == 0
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["context"] is None

    data, model = ask(client, sid, "回到第一次查询的统计口径。", None, file_id=fid)
    assert data["status"] == "success"
    assert model.call_count == 0
    assert data["rows"] == [["食品", 650], ["家居", 532], ["文具", 250]]


def test_time_units_are_inherited_and_can_be_changed(client):
    fid = upload(client, "time_stats_duration.csv", TIME)["file_id"]
    sid = session(client, [fid])
    duration_plan = plan(
        {"tool": "aggregate", "arguments": {
            "measure": "使用时长", "operation": "sum", "group_by": ["应用"],
            "measure_kind": "duration",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
    )
    with patch("datatalk.agent_planner._request", return_value=duration_plan):
        first = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "统计各应用的使用时长。", "file_id": fid,
        })
        assert first.json()["status"] == "clarification_required"
        assert first.json()["id"] == "input_unit"
        choice = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "统计各应用的使用时长。", "clarification_id": first.json()["clarification_id"],
            "choice": "minutes",
        })
        assert choice.json()["id"] == "output_unit"
        final = client.post(f"/api/sessions/{sid}/questions", json={
            "question": "统计各应用的使用时长。", "clarification_id": choice.json()["clarification_id"],
            "choice": "hours",
        })
    assert final.status_code == 200, final.text
    assert final.json()["clarifications"] == {"input_unit": "minutes", "output_unit": "hours"}
    final_rows = {row[0]: row[1] for row in final.json()["rows"]}
    assert final_rows["浏览器"] == pytest.approx(145 / 60)

    filtered = plan(
        {"tool": "filter", "arguments": {"field": "应用", "operator": "eq", "value": "浏览器"}},
        duration_plan["steps"][0], duration_plan["steps"][1],
    )
    data, model = ask(client, sid, "只看浏览器。", filtered, file_id=fid)
    assert data["status"] == "success"
    assert data["clarifications"] == {"input_unit": "minutes", "output_unit": "hours"}
    assert data["rows"] == [["浏览器", pytest.approx(145 / 60)]]
    assert model.call_count == 1

    data, model = ask(client, sid, "换成分钟显示。", filtered, file_id=fid)
    assert data["status"] == "success"
    assert data["clarifications"] == {"input_unit": "minutes", "output_unit": "minutes"}
    assert data["rows"] == [["浏览器", pytest.approx(145)]]
    assert model.call_count == 1

    by_day = plan(
        {"tool": "filter", "arguments": {"field": "应用", "operator": "eq", "value": "浏览器"}},
        {"tool": "aggregate", "arguments": {
            "measure": "使用时长", "operation": "sum", "group_by": ["日期"],
            "measure_kind": "duration",
        }},
        {"tool": "sort", "arguments": {"field": "日期", "direction": "asc"}},
    )
    data, model = ask(client, sid, "按日期分组。", by_day, file_id=fid)
    assert data["status"] == "success"
    assert data["clarifications"] == {"input_unit": "minutes", "output_unit": "minutes"}
    assert data["rows"] == [["2026-01-01", pytest.approx(120)], ["2026-01-03", pytest.approx(25)]]
    assert model.call_count == 1
