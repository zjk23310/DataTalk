"""Local, conservative column interpretation. Never send rows or samples to a model."""

import re

# Match complete names after splitting English case, spaces and separators.
_LABELS = {
    "id": "编号", "code": "编码", "name": "名称", "date": "日期", "time": "时间",
    "type": "类型", "category": "类别", "status": "状态", "region": "地区",
    "city": "城市", "country": "国家", "department": "部门", "gender": "性别",
    "age": "年龄", "year": "年份", "month": "月份", "description": "描述",
    "order": "订单", "order_no": "订单编号", "order_number": "订单编号",
    "sales": "销售额", "sales_region": "销售地区", "sales_amount": "销售金额",
    "total_amount": "总金额", "amount": "金额", "price": "价格", "unit_price": "单价",
    "total_sales": "销售总额", "total_price": "总价", "order_total": "订单总额",
    "order_qty": "订单数量", "product_category": "商品类别", "customer_name": "客户姓名",
    "quantity": "数量", "qty": "数量", "revenue": "收入", "profit": "利润",
    "customer": "客户", "user": "用户", "product": "商品", "item": "项目",
    "student": "学生", "class": "班级", "subject": "科目", "score": "成绩",
    "student_name": "学生姓名", "course": "课程", "course_name": "课程名称",
    "classroom": "教室", "semester": "学期", "school": "学校", "major": "专业",
    "exam": "考试", "exam_score": "考试成绩", "test_score": "测试成绩",
    "app": "应用", "application": "应用", "activity": "活动", "duration": "时长",
    "start_at": "开始时间", "end_at": "结束时间", "created_at": "创建时间", "updated_at": "更新时间",
    "first_name": "名", "last_name": "姓", "email": "电子邮箱", "phone": "电话",
    "student_no": "学生编号", "class_name": "班级名称", "class_id": "班级编号",
    "time_spent": "使用时长", "start": "开始", "end": "结束", "start_time": "开始时间",
    "end_time": "结束时间", "minutes": "分钟", "hours": "小时", "seconds": "秒",
    "duration_min": "时长（分钟）", "steps": "步数", "exercise": "运动",
    "workout": "运动", "book": "图书", "loan": "借阅", "reader": "读者",
    "loan_days": "借阅天数", "value": "数值", "temperature": "温度",
}
_SUFFIXES = {"id", "code", "name", "date", "time", "type", "category", "status",
             "amount", "price", "quantity", "score", "duration", "minutes", "hours", "seconds"}
_ID = re.compile(r"编号$|编码$|学号$|工号$|订单号$|手机号$|邮编$|(?:^|_)(?:id|code|no|sku|uuid|phone|zip)$", re.I)
_GROUP = re.compile(r"(类别|类型|地区|区域|班级|科目|课程|专业|学期|部门|应用|状态|城市|性别|考试|年份|月份|名称|活动)$")
_TOTAL = re.compile(r"金额|销售额|总额|总价|数量|利润|收入|时长|步数")
_MEASURE = re.compile(r"成绩|分数|金额|销售额|总额|总价|时长|步数|天数|收入|利润")
_DIMENSION = re.compile(r"类别|类型|班级|应用|地区|部门")


def _interpret(column):
    name, kind = column["name"], column["type"]
    key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    key = re.sub(r"[\s_-]+", "_", key).lower()
    label = _LABELS.get(key)
    if not label:
        root, _, suffix = key.rpartition("_")
        if root in _LABELS and suffix in _SUFFIXES:
            label = _LABELS[root] + _LABELS[suffix]
    text = label or name
    if _ID.search(key) or _ID.search(text):
        role, description = "identifier", "可用于区分记录或对象，建议查看不同值数量。"
    elif kind == "date":
        role, description = "date", "可按日期筛选或按月查看变化。"
    elif _GROUP.search(text) or text.endswith(("日期", "时间")):
        role, description = "dimension", "可按取值分组，比较不同组的记录数。"
    elif kind == "number":
        role = "measure"
        description = "可比较各组的合计和变化。" if _TOTAL.search(text) else "可比较平均值、最大值和最小值。"
    else:
        role, description = "text", "可按原始文本筛选或统计不同值。"
    if kind == "string" and text.endswith(("日期", "时间")):
        description = "当前识别为文本，按日期分析前需核对格式。"
    elif kind == "string" and _MEASURE.search(text):
        description = "当前识别为文本，数值统计前需核对格式和单位。"
    elif role == "identifier" and column.get("non_null_count"):
        repeated = column["non_null_count"] - column["distinct_count"]
        description = (f"非空编号中有 {repeated} 条重复，统计对象数时建议去重。"
                       if repeated else "非空编号没有重复，可用于定位记录。")
    return {**column, "label_zh": label or (name if re.search(r"[\u4e00-\u9fff]", name) else None),
            "role": role, "description": description}


def _pick(fields, role, preferred=None):
    choices = [f for f in fields if f["role"] == role]
    if preferred:
        choices.sort(key=lambda f: not preferred.search(f["label_zh"] or f["name"]))
    return choices[0] if choices else None


def suggested_questions(columns):
    """Only use schema metadata, so clicking an example cannot forward a row value."""
    return _questions([_interpret(c) for c in columns])


def _questions(fields):
    metric = _pick(fields, "measure", _MEASURE)
    group = _pick(fields, "dimension", _DIMENSION) or _pick(fields, "text")
    identifier = _pick(fields, "identifier")
    day = _pick(fields, "date")
    questions = []
    if metric:
        name = metric["name"]
        op = "合计" if _TOTAL.search(metric["label_zh"] or name) else "平均值"
        if group:
            questions.append(f"按{group['name']}分组，{name}的{op}是多少？")
        else:
            questions.append(f"{name}的{op}是多少？")
        questions.append(f"{name}的最大值是多少？")
        questions.append(f"{name}的最小值是多少？")
        if day and "时长" not in (metric["label_zh"] or name) and "订单数" not in name:
            questions.append(f"按{day['name']}逐月统计{name}的{op}")
    elif group:
        labels = {f["label_zh"] for f in fields}
        if {"开始时间", "结束时间"} <= labels and group["label_zh"] in ("应用", "应用名称"):
            questions.append(f"各{group['name']}的使用时长是多少？")
        questions.append(f"按{group['name']}分组，各有多少条记录？")
    target = identifier or group or day
    if target:
        questions.append(f"{target['name']}有多少个不同的非空值？")
    if not questions:
        questions.append("这张表有多少条记录？")
    return questions


def describe(fields, total, duplicates):
    """Enrich the existing aggregates without additional SQL or examples from raw cells."""
    fields = [_interpret(f) for f in fields]
    labels = {f["label_zh"] or f["name"] for f in fields}
    topics = [
        ("学生成绩", {"学生编号", "学生姓名", "学号", "班级", "科目", "考试", "课程", "课程名称"},
         {"成绩", "考试成绩", "分数", "测试成绩"}),
        ("销售订单", {"订单编号", "订单日期", "订单状态", "订单号", "商品类别", "商品名称"},
         {"金额", "订单金额", "总金额", "销售额", "销售金额", "销售总额", "订单总额", "总价", "销售数量", "数量", "单价"}),
        ("图书借阅", {"图书类别", "借阅编号", "读者类型"}, {"借阅天数", "借阅日期"}),
        ("运动记录", {"运动类型"}, {"步数", "运动时长", "运动时长分钟"}),
        ("应用使用记录", {"应用", "应用名称"}, {"使用时长", "时长", "开始时间"}),
    ]
    matches = [topic for topic, left, right in topics if labels & left and labels & right]
    topic = matches[0] if len(matches) == 1 else None
    if not matches and "名称" in labels and "时长" in labels:
        topic = "时长记录"
    parts = [f"根据字段推测，这是一张{topic}表。" if topic else ""]
    parts.append(f"全表共 {total} 行、{len(fields)} 列。")
    day = _pick(fields, "date")
    group = _pick(fields, "dimension", _DIMENSION) or _pick(fields, "text")
    metric = _pick(fields, "measure", _MEASURE)

    def display(field):
        return f"「{field['label_zh'] or field['name']}」"

    if day:
        parts.append(f"{display(day)}从 {day['min']} 到 {day['max']}。")
    if group:
        parts.append(f"{display(group)}有 {group['distinct_count']} 个不同的非空值。")
    if metric:
        if metric["distinct_count"] == 1:
            parts.append(f"{display(metric)}的非空值均为 {metric['min']}。")
        else:
            parts.append(f"{display(metric)}的非空值介于 {metric['min']} 和 {metric['max']} 之间。")
    if topic == "销售订单" and "订单状态" in labels:
        parts.append("计算销售额前，请确认要纳入哪些订单状态。")
    if topic == "学生成绩" and {"科目", "考试"} <= labels:
        parts.append("比较班级成绩时，建议先选定同一科目和考试。")
    if topic in ("应用使用记录", "时长记录"):
        parts.append("统计时长前，请先核对时间单位和重叠记录的处理方式。")
    missing = [f for f in fields if f["missing_count"]]
    if missing:
        top = max(missing, key=lambda f: f["missing_count"])
        parts.append(f"{len(missing)} 列含缺失值，其中「{top['name']}」缺失 {top['missing_count']} 行。")
    else:
        parts.append("未发现空值。")
    parts.append(f"整行重复 {duplicates} 行。" if duplicates else "未发现整行重复。")
    return {"fields": fields, "summary": "".join(parts), "suggested_questions": _questions(fields)}
