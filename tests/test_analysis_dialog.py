"""HTTP integration of session dialogue with real B calculations, without an LLM."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datatalk import data_service, history
from datatalk.app import app

SALES = (Path(__file__).resolve().parents[1] / "data/sample_sales.csv").read_bytes()
YEARS = ("日期,部门,金额\n2025-02-01,甲,50\n2026-01-01,乙,0\n"
         "2026-02-01,甲,70\n2026-02-02,乙,30\n").encode()


@pytest.fixture
def client(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Analysis dialogue must not call a model or load credentials")
    monkeypatch.setattr("datatalk.session_api.load_config", unexpected)
    monkeypatch.setattr("datatalk.agent_planner._request", unexpected)
    with TestClient(app) as c:
        yield c


def upload(client, name, content):
    return client.post("/api/files", files={"file": (name, content)}).json()["file_id"]


def start(client, content=SALES):
    fid = upload(client, "sales.csv", content)
    sid = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
    return f"/api/sessions/{sid}", fid


def ask(client, url, text=None, *, status="success", http=200, **extra):
    payload = {"question": text} if text else {}
    response = client.post(url + "/questions", json={**payload, **extra})
    assert response.status_code == http, response.text
    data = response.json()
    assert data["status"] == status, data
    if status == "success" and "analysis_action" in data:
        assert data["context"]["analysis_scope"] == data["scope"]
        assert data["columns"] and isinstance(data["rows"], list)
        assert data["sql"] == ";\n".join(data["sql_statements"])
        assert all(sql.startswith("SELECT ") for sql in data["sql_statements"])
    return data


def restart():
    if data_service._current:
        data_service._current.db.close()
        data_service._current = None
    history.reset_store()


def test_overview_profile_and_structured_endpoint_do_not_duplicate_messages(client):
    url, fid = start(client, "类别,值\nA,2\nA,2\nB,\n".encode())
    overview = ask(client, url, "请分析这份数据的缺失值、重复记录和数值分布")
    assert overview["analysis_action"] == "overview"
    assert (overview["row_count"], overview["duplicate_count"]) == (3, 1)
    assert overview["rows"][1][2:5] == [1, pytest.approx(1 / 3), 1]
    assert overview["fields"][1]["histogram"] == [{"lower": 2, "upper": 2, "count": 2}]
    raw = client.post(url + "/analysis/overview", json={"file_id": fid}).json()
    assert raw["fields"] == overview["fields"]
    assert "message_id" not in raw
    assert len(client.get(url).json()["messages"]) == 1


def test_full_sales_chain_and_replay_after_restart(client):
    url, fid = start(client)
    month = ask(client, url, "按月统计已完成订单销售额")
    assert month["rows"] == [
        ["2026-01-01", 248],
        ["2026-02-01", 540],
        ["2026-03-01", 504],
        ["2026-04-01", 140],
    ]
    assert month["summary"] == (
        "按订单日期（按月）分组，统计订单金额合计；"
        "筛选匹配 10 条记录，生成 4 行结果。"
    )
    comparison = ask(client, url, "2月比1月增长了多少？")
    assert comparison["rows"] == [["2026-01", 248, "2026-02", 540, 292, pytest.approx(292 / 248)]]
    assert comparison["scope"]["file_id"] == fid
    restart()
    contribution = ask(client, url, "哪些商品类别贡献最大？")
    assert contribution["context"]["parent_message_id"] == comparison["message_id"]
    assert [row[:4] for row in contribution["rows"]] == [
        ["食品", 160, 320, 160], ["文具", None, 100, 100], ["家居", 88, 120, 32]]
    assert sum(row[4] for row in contribution["rows"]) == pytest.approx(1)
    drill = ask(client, url, "进一步查看食品在各地区的销售情况")
    assert drill["rows"] == [["华南", 320]]
    assert {f["field"]: f["value"] for f in drill["scope"]["filters"]} == {
        "订单状态": "已完成", "商品类别": "食品", "订单日期": "2026-02"}
    replay = ask(client, url, "重新执行第三次查询")
    assert replay["rows"] == contribution["rows"]
    assert replay["context"]["referenced_message_id"] == contribution["message_id"]
    assert client.get(url).json()["messages"][-1]["result"]["scope"] == contribution["scope"]


def test_drill_multiple_levels_retains_scope_and_switches_month(client):
    url, _ = start(client)
    ask(client, url, "按月汇总已完成订单的订单金额")
    cats = ask(client, url, "只看2月，按商品类别下钻")
    assert cats["rows"] == [["食品", 320], ["家居", 120], ["文具", 100]]
    result = ask(client, url, "只看食品，按销售地区和商品名称下钻")
    assert result["rows"] == [["华南", "咖啡豆", 320]]
    result = ask(client, url, "3月呢？")
    assert result["rows"] == [["华东", "红茶", 90]]
    assert sum(f["operator"] == "month" for f in result["scope"]["filters"]) == 1
    assert ask(client, url, "环比呢？")["change"] == -230


def test_composition_question_returns_category_pie(client):
    url, _ = start(client)
    result = ask(client, url, "2026年2月已完成订单各商品类别的销售额构成")
    assert result["analysis_action"] == "drilldown"
    assert result["chart_type"] == "pie"
    assert result["rows"] == [["食品", 320], ["家居", 120], ["文具", 100]]
    assert sum(row[1] for row in result["rows"]) == 540
    assert {f["field"]: f["value"] for f in result["scope"]["filters"]} == {
        "订单状态": "已完成",
        "订单日期": "2026-02",
    }


def test_month_clarification_is_persistent_bound_and_one_use(client):
    url, _ = start(client, YEARS)
    previous = ask(client, url, "按月统计金额合计")
    pending = ask(client, url, "2月同比", status="clarification_required")
    assert set(pending["options"]) == {"2025-02", "2026-02"}
    assert client.get(url).json()["context"]["message_id"] == previous["message_id"]
    restart()
    token = pending["clarification_id"]
    other, _ = start(client)
    for path, choice in ((other, "2026-02"), (url, "2000-02")):
        ask(client, path, status="error", http=400, clarification_id=token, choice=choice)
    result = ask(client, url, clarification_id=token, choice="2026-02")
    assert (result["change"], result["change_rate"]) == (50, 1)
    ask(client, url, status="error", http=400, clarification_id=token, choice="2026-02")
    split = ask(client, url, "按部门拆分变化贡献")
    assert split["scope"]["comparison"] == "yoy"
    assert split["rows"] == [["乙", None, 30, 30, 0.6], ["甲", 50, 70, 20, 0.4]]
    zero = ask(client, url, "改成环比")
    assert zero["change"] == 100 and zero["change_rate"] is None and zero["warnings"]
    missing = ask(client, url, "2026年3月呢？")
    assert missing["current"]["value"] is None and missing["change"] is None


def test_navigate_from_highest_month_and_back_two_levels(client):
    url, _ = start(client)
    monthly = ask(client, url, "按月统计已完成订单销售额")
    categories = ask(client, url, "只看刚才最高的那个月，按类别下钻")
    assert categories["rows"] == [["食品", 320], ["家居", 120], ["文具", 100]]
    regions = ask(client, url, "只看食品类别，按地区下钻")
    assert regions["rows"] == [["华南", 320]]
    restart()
    assert ask(client, url, "返回上一级")["rows"] == categories["rows"]
    assert ask(client, url, "回到上一层")["rows"] == monthly["rows"]
    ask(client, url, "返回上一级", status="error", http=400)


def test_count_change_and_named_filter_match_direct_b_request(client):
    url, _ = start(client)
    answer = ask(client, url, "订单状态=已完成，2026年2月订单数环比，按商品类别拆分贡献")
    direct = client.post(url + "/analysis/contribution", json=answer["scope"]).json()
    assert answer["rows"] == direct["rows"]
    assert answer["change"] == 1
    assert answer["scope"]["measure"] is None
    assert answer["scope"]["filters"] == [{"field": "订单状态", "operator": "eq", "value": "已完成"}]
    assert ask(client, url, "改按地区拆分")["scope"]["dimension"] == "销售地区"


def test_tampered_file_cannot_be_replayed(client):
    url, fid = start(client)
    previous = ask(client, url, "数据概览")
    history.get_store()._file_path(fid).write_bytes(b"item,count\nA,10\n")
    ask(client, url, "重新执行第一次查询", http=409, status="error")
    assert client.get(url).json()["context"]["message_id"] == previous["message_id"]


def test_multiple_choices_and_ambiguous_dates(client):
    url, _ = start(client, "注册日期,成交日期,分区,金额\n2025-12-11,2026-01-11,A,30\n"
                           "2026-01-11,2026-02-11,B,42\n".encode())
    result = ask(client, url, "按分区分析变化贡献", status="clarification_required")
    for key, selection in (("analysis_measure", "金额"), ("analysis_operation", "合计"),
                           ("analysis_date", "成交日期"), ("analysis_month", "2026-02"),
                           ("analysis_comparison", "环比")):
        assert result["id"] == key and selection in result["options"]
        result = ask(client, url, clarification_id=result["clarification_id"], choice=selection,
                     status="success" if key == "analysis_comparison" else "clarification_required")
    assert result["change"] == 12
    assert len(client.get(url).json()["messages"]) == 1


def test_switch_and_detach_during_clarification(client):
    url, first = start(client)
    second = upload(client, "other.csv", YEARS)
    client.post(url + "/files", json={"file_id": second})
    original = ask(client, url, "2026年2月已完成订单销售额环比", file_id=first)
    other = ask(client, url, "第二张表2026年2月金额合计同比", file_id=first)
    assert other["file_id"] == second and other["change"] == 50
    split = ask(client, url, "换回第一张表，按类别分析变化贡献", file_id=first)
    assert split["file_id"] == first and split["change"] == original["change"] == 292
    pending = ask(client, url, "第二张表重新开始分析，金额合计同比", status="clarification_required")
    client.delete(url + "/files/" + second)
    error = ask(client, url, clarification_id=pending["clarification_id"], choice="2026-02",
                status="error", http=409)
    assert error["code"] == "INVALID_ARGUMENT"


@pytest.mark.parametrize("question", [
    "2026年2月利润环比", "3月比1月增长了多少", "2026年13月销售额环比", "按月统计不存在字段合计",
    "按地区和商品类别拆分贡献", "已完成订单数据概览", "按地区下钻前5名", "2026年2月销售额同比和环比",
    "按月统计去重人数", "2026年2月平均订单金额环比贡献按地区拆分",
])
def test_unrepresentable_scope_preserves_last_success(client, question):
    url, _ = start(client)
    previous = ask(client, url, "2026-02已完成订单金额环比")
    failure = ask(client, url, question, status="error")
    assert failure["code"] == "NOT_ANALYZABLE"
    assert client.get(url).json()["context"]["message_id"] == previous["message_id"]
