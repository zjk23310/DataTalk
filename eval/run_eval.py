#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DataTalk 评测脚本：跑测试集并比对标准答案。

只依赖标准库，Python 3.8+。

用法：
    python eval/run_eval.py --check                       # 只校验测试集
    python eval/run_eval.py --mock                        # 流水线自检
    python eval/run_eval.py --suite clarify --mock        # 澄清集自检
python eval/run_eval.py --base-url http://127.0.0.1:8000
python eval/run_eval.py --base-url http://127.0.0.1:8000 --suite clarify
python eval/run_eval.py --base-url http://127.0.0.1:8000 --ids Q03,Q09,Q11
python eval/run_eval.py --suite sales-rich --base-url http://127.0.0.1:8000
    python eval/run_eval.py --suite time-interval --base-url http://127.0.0.1:8000

判定口径见 eval/README.md；改判定规则必须同步改 README 并走 PR review。
"""

import argparse
import csv
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RESULTS = os.path.join(HERE, "results")

TYPES = {"number", "pairs", "text", "refuse", "empty"}
TOL_ABS = 1.0     # 绝对容差
TOL_REL = 0.005   # 相对容差 0.5%

# 拒答判定：优先看错误码（确定性），没有错误码时才退回关键词（兜底）。
# 关键词刻意不含「超出」「不能」「不建议」——超时/配额类错误会因此被误判成「正确拒答」。
REFUSE_CODES = {"OUT_OF_SCOPE", "UNSUPPORTED_FIELD", "NO_SUCH_FIELD", "NOT_ANALYZABLE"}
REFUSE_WORDS = ("无法", "缺少", "不存在", "不支持", "无此字段")

# 测试集映射：file 相对于 eval/，data 相对于仓库根目录。
# kind=agent 的套件调用 /api/agent/questions，并按 agent_answers 自动回答澄清。
SUITES = {
    "questions": {"file": "questions.csv", "data": "data/sample_sales.csv", "kind": "questions"},
    "clarify": {"file": "clarification.csv", "data": "data/sample_sales.csv", "kind": "clarify"},
    "sales-rich": {"file": "questions_sales_rich.csv", "data": "data/sales_rich.csv", "kind": "questions"},
    "sales-edge": {"file": "questions_sales_edge_cases.csv", "data": "data/sales_edge_cases.csv", "kind": "questions"},
    "sales-volume": {"file": "questions_sales_volume_5000.csv", "data": "data/sales_volume_5000.csv", "kind": "questions"},
    "time-duration": {"file": "time_questions_duration.csv", "data": "data/time_stats_duration.csv", "kind": "agent"},
    "time-interval": {"file": "time_questions_interval.csv", "data": "data/time_stats_interval.csv", "kind": "agent"},
}


def split_expected(value):
    """把 expected_clarifications / expected_message_contains 的管道分隔值拆成列表。"""
    return [part.strip() for part in str(value or "").split("|") if part.strip()]


# ---------------------------------------------------------------- 工具

def load_csv(path):
    """读 CSV：优先 UTF-8（含 BOM），失败再按 GBK 重试——Excel 导出的中文 CSV 常是 GBK。"""
    last = None
    for enc in ("utf-8-sig", "gbk"):
        try:
            with open(path, encoding=enc, newline="") as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError as ex:
            last = ex
    raise last


def to_number(s):
    """从任意单元格里抽出第一个数字；失败返回 None。"""
    if s is None:
        return None
    t = str(s).replace(",", "").replace("，", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


def close(a, b):
    return abs(a - b) <= max(TOL_ABS, abs(b) * TOL_REL)


def parse_pairs(text):
    """'食品:650|家居:532' -> {'食品': 650.0, ...}"""
    out = {}
    for part in str(text).split("|"):
        if not part.strip():
            continue
        k, _, v = part.partition(":")
        n = to_number(v)
        if k.strip() and n is not None:
            out[k.strip()] = n
    return out


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def data_cells(resp):
    """只取「结果数据」：结果行 + answer/answer_text。

    刻意不含 columns / sql / message —— 否则 SQL 里的 `LIMIT 4`、
    提示里的「耗时 4 ms」都会被当成答案命中，产生假通过。
    """
    out = []
    for row in resp.get("rows") or []:
        if isinstance(row, (list, tuple)):
            out.extend(row)
        else:
            out.append(row)
    for key in ("answer", "answer_text"):
        if resp.get(key):
            out.append(resp[key])
    return out


# ---------------------------------------------------------------- 判定

def judge(item, resp):
    """返回 (是否通过, 说明, 判定依据)；判定依据取值：code / keyword / value / status"""
    want = item["expected_type"]
    exp_val = item.get("expected_value") or ""
    status = (resp.get("status") or "").lower()

    if want == "refuse":
        code = str(resp.get("code") or "").upper()
        if code:                                  # 首选：错误码，确定性判定
            return (code in REFUSE_CODES, f"按错误码判定：{code}", "code")
        text = norm(resp.get("message") or resp.get("answer") or "")
        hit = (status == "error" and not (resp.get("rows") or [])
               and any(w in text for w in REFUSE_WORDS))
        if hit:                                   # 兜底：没有错误码时才看措辞
            return True, "按关键词兜底判定（建议补错误码）", "keyword"
        return False, f"未按预期拒答（status={status or '?'}，code=无，rows={len(resp.get('rows') or [])}）", "keyword"

    if status == "clarification_required":
        return False, "本应直接回答，却进入澄清", "value"

    if want == "empty":
        rows = resp.get("rows") or []
        return (len(rows) == 0, "空结果" if not rows else f"返回了 {len(rows)} 行", "value")

    if want == "number":
        target = to_number(exp_val)
        for c in data_cells(resp):
            n = to_number(c)
            if n is not None and target is not None and close(n, target):
                return True, f"匹配 {n}", "value"
        return False, f"未匹配期望值 {exp_val}", "value"

    if want == "pairs":
        want_d = parse_pairs(exp_val)
        got = {}
        for row in resp.get("rows") or []:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                n = to_number(row[1])
                if n is not None:
                    got[str(row[0]).strip()] = n
        if not got:
            return False, "响应里没有可解析的键值对", "value"
        if set(got) != set(want_d):
            return False, f"分组键不一致：期望 {sorted(want_d)}，实际 {sorted(got)}", "value"
        bad = [k for k in want_d if not close(got[k], want_d[k])]
        if bad:
            return False, "数值不一致：" + "、".join(f"{k}(期望 {want_d[k]}，实际 {got[k]})" for k in bad), "value"
        return True, "全部键值匹配", "value"

    # text：任一结果单元格包含期望文本即算通过（不看 SQL/提示，避免 SQL 里的同名字段值造成假通过）
    target = norm(exp_val)
    for c in data_cells(resp):
        if target and target in norm(c):
            return True, f"命中 {exp_val}", "value"
    return False, f"未命中期望文本 {exp_val}", "value"


def self_test():
    """判定器自检：排除假通过的情况。

    目前有两个方向较危险：系统崩溃/超时被当成拒答；答案数字只出现在 SQL 或提示里。
    """
    refuse = {"id": "SELF", "suite": "self", "category": "self", "question": "",
              "expected_type": "refuse", "expected_value": "", "expected_sql": ""}
    number = dict(refuse, expected_type="number", expected_value="1432")
    cases = [
        ("拒答：错误码命中", refuse, {"status": "error", "code": "OUT_OF_SCOPE", "message": "x"}, True),
        ("拒答：错误码不命中", refuse, {"status": "error", "code": "INTERNAL_ERROR", "message": "x"}, False),
        ("拒答：无码但措辞正确", refuse, {"status": "error", "message": "该列在当前数据中不存在"}, True),
        ("拒答：超时/配额不得算拒答", refuse, {"status": "error", "message": "模型服务超出配额"}, False),
        ("拒答：成功响应带关键词", refuse, {"status": "success", "message": "无法回答", "rows": [[1]]}, False),
        ("数值：正常命中", number, {"status": "success", "rows": [[1432]]}, True),
        ("数值：容差内 1439", number, {"status": "success", "rows": [[1439]]}, True),
        ("数值：超容差 1445", number, {"status": "success", "rows": [[1445]]}, False),
        ("数值：数字只在 SQL 里", number, {"status": "success", "rows": [], "sql": "SELECT 1432"}, False),
    ]
    bad = []
    for name, item, resp, want in cases:
        ok, note, _ = judge(item, resp)
        if ok != want:
            bad.append(f"{name}：期望 {'PASS' if want else 'FAIL'}，实际 {'PASS' if ok else 'FAIL'}（{note}）")
    return bad, len(cases)


# ---------------------------------------------------------------- 数据源

def mock_response(item):
    """按标准答案伪造一个合规响应，用于验证比对逻辑本身。"""
    message = item.get("expected_message_contains", "")
    if "expect_clarify" in item:                      # 澄清集
        if str(item.get("expect_clarify", "")).strip().lower() == "true":
            return {"status": "clarification_required", "question": "请确认口径", "options": ["选项A", "选项B"]}
        return {"status": "success", "columns": ["结果"], "rows": [["（模拟回答）"]]}
    if item["expected_type"] == "refuse":
        return {"status": "error", "code": "OUT_OF_SCOPE", "message": "无法回答：表中缺少必要字段"}
    if item["expected_type"] == "pairs":
        rows = [[k, v] for k, v in parse_pairs(item["expected_value"]).items()]
        return {"status": "success", "columns": ["分组", "值"], "rows": rows, "message": message}
    return {"status": "success", "columns": ["结果"], "rows": [[item["expected_value"]]], "message": message}


def http_json(url, payload=None, timeout=60):
    """POST JSON 并返回解析结果；非 2xx 时同样读取响应体，保留 status、code 与 message。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            resp = json.loads(body)
        except json.JSONDecodeError:
            resp = {}
        if not isinstance(resp, dict):
            resp = {}
        resp.setdefault("status", "error")
        resp.setdefault("code", "")
        resp.setdefault("message", f"HTTP {exc.code} {exc.reason}")
        resp["http_status"] = exc.code
        return resp


def http_upload(base, path, timeout=120):
    boundary = "----DataTalkEvalBoundary"
    fn = os.path.basename(path)
    if any(ord(ch) > 127 for ch in fn):      # 头部只放 ASCII，避免编码问题
        fn = "upload.csv"
    with open(path, "rb") as f:
        content = f.read()
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{fn}\"\r\n"
            f"Content-Type: text/csv\r\n\r\n").encode("utf-8")
    body = head + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/api/files", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def agent_query(base, file_id, question, answer_map, timeout=60):
    """调用 /api/agent/questions，并按服务端要求逐项回答澄清。

    返回 (最终响应, 已询问的澄清项列表, 流程错误说明)。
    不把本地 answers 直接提交给服务端；只提交当前澄清项的选择。
    """
    url = base.rstrip("/") + "/api/agent/questions"
    resp = http_json(url, {"file_id": file_id, "question": question}, timeout=timeout)
    asked = []
    for _ in range(8):
        if (resp.get("status") or "").lower() != "clarification_required":
            return resp, asked, ""
        cid = str(resp.get("id") or "")
        token = resp.get("clarification_id")
        session_id = resp.get("session_id")
        if not cid or not token or not session_id:
            return resp, asked, "澄清响应缺少 id、clarification_id 或 session_id"
        asked.append(cid)
        if cid not in answer_map:
            return resp, asked, f"未预期或未配置的澄清项：{cid}"
        payload = {
            "file_id": file_id,
            "session_id": session_id,
            "clarification_id": token,
            "choice": answer_map[cid],
        }
        resp = http_json(url, payload, timeout=timeout)
    return resp, asked, "澄清轮数超过上限"


# ---------------------------------------------------------------- 校验

def check_testset(path):
    rows = load_csv(path)
    problems = []
    if not rows:
        return ["测试集为空"], {}
    need = ["id", "suite", "category", "question", "expected_type", "expected_value", "expected_sql"]
    miss = [c for c in need if c not in rows[0]]
    if miss:
        problems.append(f"缺少列：{miss}")
    seen = set()
    dist = {}
    for r in rows:
        qid = r.get("id", "")
        if not qid:
            problems.append("存在空 id 的行")
        if qid in seen:
            problems.append(f"id 重复：{qid}")
        seen.add(qid)
        t = r.get("expected_type", "")
        if t not in TYPES:
            problems.append(f"{qid}: expected_type 非法（{t}）")
        if t in ("number", "pairs", "text") and not (r.get("expected_value") or "").strip():
            problems.append(f"{qid}: 缺少 expected_value")
        if t == "refuse" and (r.get("expected_value") or "").strip():
            problems.append(f"{qid}: 拒答题不应有 expected_value")
        if t == "number" and to_number(r.get("expected_value")) is None:
            problems.append(f"{qid}: expected_value 不是数字")
        if t == "pairs" and not parse_pairs(r.get("expected_value")):
            problems.append(f"{qid}: expected_value 不是 key:value|... 格式")
        dist[r.get("category", "?")] = dist.get(r.get("category", "?"), 0) + 1

    has_answers = "agent_answers" in rows[0]
    has_expected = "expected_clarifications" in rows[0]
    if has_answers != has_expected:
        problems.append("agent_answers 与 expected_clarifications 必须同时存在")
    if has_answers and has_expected:
        for r in rows:
            qid = r.get("id", "")
            try:
                answer_map = json.loads(r.get("agent_answers") or "")
            except json.JSONDecodeError:
                problems.append(f"{qid}: agent_answers 不是合法 JSON")
                continue
            if not isinstance(answer_map, dict) or any(
                    not isinstance(k, str) or not k or not isinstance(v, str) or not v
                    for k, v in answer_map.items()):
                problems.append(f"{qid}: agent_answers 必须是字符串键值对象")
                continue
            expected = split_expected(r.get("expected_clarifications"))
            if set(answer_map) != set(expected):
                problems.append(
                    f"{qid}: agent_answers 的键与 expected_clarifications 不一致")
    return problems, dist


def check_clarify(path):
    """校验澄清集：列齐全、id 唯一、expect_clarify 只能是 true/false。"""
    rows = load_csv(path)
    if not rows:
        return ["澄清集为空"], {}
    problems = []
    need = ["id", "question", "ambiguity_type", "expect_clarify", "clarification_point", "acceptable_options"]
    miss = [c for c in need if c not in rows[0]]
    if miss:
        problems.append(f"缺少列：{miss}")
    seen = set()
    pos = neg = 0
    for r in rows:
        qid = r.get("id", "")
        if qid in seen:
            problems.append(f"id 重复：{qid}")
        seen.add(qid)
        flag = str(r.get("expect_clarify", "")).strip().lower()
        if flag == "true":
            pos += 1
            if not (r.get("clarification_point") or "").strip():
                problems.append(f"{qid}: 应澄清却没写 clarification_point")
        elif flag == "false":
            neg += 1
        else:
            problems.append(f"{qid}: expect_clarify 必须是 true/false（实际 {flag!r}）")
    return problems, {"正向": pos, "负向": neg}


# ---------------------------------------------------------------- 主流程

def git_commit():
    try:
        return subprocess.check_output(["git", "-C", REPO, "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return "unknown"


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser(description="DataTalk 评测脚本")
    ap.add_argument("--suite", choices=list(SUITES), default="questions")
    ap.add_argument("--mode", choices=["mock", "http"], default=None,
                    help="默认：有 --base-url 则 http，否则 mock")
    ap.add_argument("--mock", action="store_true", help="等价于 --mode mock")
    ap.add_argument("--base-url", default=None,
                    help="后端地址；有则 http，否则 mock")
    ap.add_argument("--data", default=None,
                    help="数据文件路径；默认由 --suite 决定")
    ap.add_argument("--file", default=None, help="测试集路径，默认取 eval/ 下对应文件")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 题，用于简易测试")
    ap.add_argument("--ids", default="", help="逗号分隔的题目 ID，只跑指定题，用于先复测失败项")
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    suite_conf = SUITES[args.suite]
    suite_file = args.file or os.path.join(HERE, suite_conf["file"])
    data_file = args.data or os.path.join(REPO, suite_conf["data"])

    if suite_conf["kind"] == "clarify":
        problems, dist = check_clarify(suite_file)
    else:
        problems, dist = check_testset(suite_file)
    if args.check or suite_conf["kind"] == "clarify":
        if problems:
            print("测试集校验失败：")
            for p in problems:
                print("  -", p)
            if args.check:
                return 1
        else:
            print(f"测试集校验通过：{os.path.basename(suite_file)}")
        if dist:
            print("分布：", ", ".join(f"{k}={v}" for k, v in sorted(dist.items())))
        if args.check:
            bad, total = self_test()
            if bad:
                print(f"判定器自检失败（{len(bad)}/{total}）：")
                for b in bad:
                    print("  -", b)
                return 1
            print(f"判定器自检通过（{total} 条）")
            return 0

    mode = args.mode or ("mock" if args.mock else ("http" if args.base_url else "mock"))
    if mode == "http" and not args.base_url:
        args.base_url = "http://127.0.0.1:8000"
    items = load_csv(suite_file)
    if args.ids.strip():
        wanted = {part.strip().upper() for part in args.ids.split(",") if part.strip()}
        known = {it["id"].upper() for it in items}
        unknown = sorted(wanted - known)
        if unknown:
            print("未知题目 ID：" + ", ".join(unknown))
            return 2
        items = [it for it in items if it["id"].upper() in wanted]
    if args.limit:
        items = items[:args.limit]

    run = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "suite": args.suite,
        "api": "agent" if suite_conf["kind"] == "agent" else "questions",
        "commit": git_commit(),
        "base_url": args.base_url if mode == "http" else None,
        "data_sha1": sha1(data_file) if os.path.exists(data_file) else None,
        "model": os.environ.get("DATATALK_MODEL", "(未设置)"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "total": len(items),
        "results": [],
    }

    file_id = None
    if mode == "http":
        up = http_upload(args.base_url, data_file, timeout=args.timeout)
        file_id = up.get("file_id") or up.get("id")
        if not file_id:
            print("上传失败：" + json.dumps(up, ensure_ascii=False))
            return 2

    kind = suite_conf["kind"]
    passed = 0
    for it in items:
        t0 = time.time()
        asked = []
        flow_error = ""
        if mode == "mock":
            resp = mock_response(it)
            if kind == "agent":
                asked = split_expected(it.get("expected_clarifications"))
        else:
            if kind == "agent":
                try:
                    answer_map = json.loads(it.get("agent_answers") or "{}")
                except json.JSONDecodeError:
                    answer_map = {}
                if not isinstance(answer_map, dict):
                    answer_map = {}
                try:
                    resp, asked, flow_error = agent_query(
                        args.base_url, file_id, it["question"], answer_map, timeout=args.timeout)
                except Exception as ex:
                    resp = {"status": "error", "message": f"请求失败：{ex}"}
            else:
                payload = {"file_id": file_id, "question": it["question"]}
                try:
                    resp = http_json(args.base_url.rstrip("/") + "/api/questions", payload, timeout=args.timeout)
                except Exception as ex:                       # 网络/超时不当作通过
                    resp = {"status": "error", "message": f"请求失败：{ex}"}
        dt = round((time.time() - t0) * 1000)

        if kind == "clarify":
            expect = (it.get("expect_clarify", "").strip().lower() == "true")
            got = (resp.get("status", "").lower() == "clarification_required")
            ok = (got == expect)
            note = "按预期澄清" if (ok and expect) else ("按预期直接回答" if ok else "澄清行为不符预期")
            judged_by = "status"
        else:
            ok, note, judged_by = judge(it, resp)
            if kind == "agent":
                if flow_error:
                    ok, note, judged_by = False, flow_error, "agent"
                elif "expected_clarifications" in it:
                    expected = split_expected(it.get("expected_clarifications"))
                    if len(asked) != len(expected) or set(asked) != set(expected):
                        ok = False
                        note = f"澄清项不符：期望 {expected or '无'}，实际 {asked or '无'}"
                        judged_by = "agent"
                if ok:
                    missing = [frag for frag in split_expected(it.get("expected_message_contains"))
                               if frag not in str(resp.get("message") or "")]
                    if missing:
                        ok = False
                        note = "提示信息缺少：" + "、".join(missing)
                        judged_by = "agent"
        passed += 1 if ok else 0

        entry = {
            "id": it["id"],
            "question": it["question"],
            "expected": it.get("expected_value", ""),
            "expected_type": it.get("expected_type", ""),
            "ok": ok,
            "note": note,
            "judged_by": judged_by,
            "ms": dt,
            "status": resp.get("status"),
            "code": resp.get("code", ""),
            "sql": resp.get("sql", ""),
        }
        if kind == "agent":
            entry["clarifications"] = asked
            if flow_error:
                entry["flow_error"] = flow_error
        run["results"].append(entry)
        print(f"[{'PASS' if ok else 'FAIL'}] {it['id']} {it['question'][:28]}  {note}")

    run["passed"] = passed
    run["accuracy"] = round(passed / max(len(items), 1), 4)
    # 有多少题是"没有错误码、只能按措辞兜底"判出来的 —— 这个数字应逐次降到 0
    run["refuse_by_keyword"] = sum(1 for r in run["results"] if r.get("judged_by") == "keyword")

    os.makedirs(RESULTS, exist_ok=True)
    tag = "MOCK" if mode == "mock" else "RUN"
    stamp = time.strftime("%Y%m%d-%H%M")
    base = f"{stamp}-{args.suite}-{tag}"
    with open(os.path.join(RESULTS, base + ".json"), "w", encoding="utf-8") as f:
        json.dump(run, f, ensure_ascii=False, indent=2)

    lines = [f"# {args.suite} 评测结果（{tag}）", "",
             f"- 时间：{run['time']}　提交：`{run['commit']}`　模式：{mode}",
             f"- 数据：`{os.path.basename(data_file)}`（sha1 {run['data_sha1']}）",
             f"- 通过：{passed}/{len(items)}（{run['accuracy'] * 100:.1f}%）"]
    if run["refuse_by_keyword"]:
        lines.append(f"- 拒答按关键词兜底：{run['refuse_by_keyword']} 题（说明后端还没给错误码，见 docs/api-draft.md）")
    lines.append("")
    if mode == "mock":
        lines += ["> 这是流水线自检，**不是实验结论**。数字由标准答案伪造，仅用于验证比对逻辑。", ""]
    lines += ["| ID | 结果 | 说明 | 耗时(ms) |", "| --- | --- | --- | --- |"]
    for r in run["results"]:
        lines.append(f"| {r['id']} | {'PASS' if r['ok'] else 'FAIL'} | {r['note']} | {r['ms']} |")
    with open(os.path.join(RESULTS, base + ".md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"\n{passed}/{len(items)} 通过，结果写入 eval/results/{base}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
