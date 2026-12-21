import pytest

from datatalk.session_boundary import two_file_question_issue

TWO_FILES = [
    {"filename": "sample_sales.csv", "position": 0},
    {"filename": "sample_time.csv", "position": 1},
]


@pytest.mark.parametrize("question", [
    "比较两份表",
    "对比两个 CSV 文件",
    "比较这两张 CSV 的订单金额合计是多少？",
    "对比这两个上传的文件的销售额",
    "分别统计两份刚刚导入的数据表",
    "比较这两份数据",
    "这两张表的订单金额一致吗？",
    "比较第一份和第二份",
    "把两个表合并后求和",
    "双表比较一下",
    "比较 sample_sales.csv 和 sample_time.csv 的订单金额",
    "两份数据的差异是什么？",
    "compare the two tables",
    "compare the two CSV files",
    "difference between both files",
    "compare both data sets",
])
def test_rejects_explicit_two_file_questions(question):
    issue = two_file_question_issue(question, TWO_FILES)
    assert issue is not None
    assert "暂不支持" in issue
    assert "第一份主文件" in issue


@pytest.mark.parametrize("question", [
    "第二份 CSV 的订单金额是多少？",
    "第二个 CSV 的订单金额是多少？",
    "第二份文件的订单金额是多少？",
    "第二份表格的订单金额是多少？",
    "另一份文件里有多少行？",
    "sample_time.csv 的订单金额是多少？",
    "second file 的订单金额是多少？",
    "the other CSV 有多少行？",
    "the other table 有多少行？",
])
def test_rejects_questions_that_only_target_the_second_file(question):
    issue = two_file_question_issue(question, TWO_FILES)
    assert issue is not None
    assert "第二份" in issue
    assert "只分析第一份主文件" in issue


@pytest.mark.parametrize("question", [
    "已完成订单的订单金额合计是多少？",
    "各商品类别的订单金额合计是多少？",
    "比较已完成和已取消订单的订单金额",
    "比较各商品类别的订单金额",
    "比较两个类别的销售额",
    "比较两份不同地区的销售额",
    "两个类别的销售额分别是多少？",
    "两份不同地区的销售额分别是多少？",
    "订单金额最高的前五个商品是什么？",
    "按月份展示销售额变化趋势",
    "第一份 CSV 的订单金额合计是多少？",
    "sample_sales.csv 的订单金额合计是多少？",
    "compare completed and cancelled orders by amount",
    "compare the two categories by sales",
    "第二份订单的金额是多少？",
])
def test_allows_single_table_questions(question):
    assert two_file_question_issue(question, TWO_FILES) is None


def test_single_file_session_is_not_screened():
    assert two_file_question_issue("比较两份表", TWO_FILES[:1]) is None


def test_ambiguous_second_reference_requests_a_clear_target():
    issue = two_file_question_issue("第二份的销售额是多少？", TWO_FILES)
    assert issue is not None
    assert "无法确定" in issue
    assert "明确指定" in issue


def test_substring_filenames_are_distinguished():
    files = [
        {"filename": "sales.csv.bak", "position": 0},
        {"filename": "sales.csv", "position": 1},
    ]
    assert two_file_question_issue("sales.csv.bak 的金额", files) is None
    assert two_file_question_issue("sales.csv 的金额", files) is not None


def test_identical_filenames_are_treated_as_ambiguous():
    files = [
        {"filename": "data.csv", "position": 0},
        {"filename": "data.csv", "position": 1},
    ]
    assert two_file_question_issue("data.csv 的金额", files) is not None
