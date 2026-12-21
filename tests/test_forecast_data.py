import csv
from io import StringIO

import pytest

from datatalk.data_service import upload_csv
from datatalk.errors import DataError
from datatalk.forecast_data import forecast_csv_monthly


def upload(rows, header=("日期", "金额")):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    writer.writerows(rows)
    return upload_csv("forecast_test.csv", output.getvalue().encode("utf-8"))["file_id"]


def monthly_rows(count=8):
    return [(f"2024-{month:02d}-01", month) for month in range(1, count + 1)] + [
        (f"2024-{month:02d}-15", month * 2) for month in range(1, count + 1)
    ]


def prepare(file_id, **kwargs):
    return forecast_csv_monthly(file_id, date_field="日期", value_field="金额", **kwargs)


def test_monthly_sum_uses_all_rows_and_passes_series_to_forecast():
    file_id = upload(monthly_rows())
    result = prepare(file_id, aggregation="sum", periods=2, method="naive")
    assert result["scope"] == "all_rows"
    assert result["source"] == "forecast_test.csv"
    assert result["aggregation"] == "sum"
    assert result["monthly_series"] == [
        {"month": f"2024-{m:02d}", "value": 3 * m, "row_count": 2} for m in range(1, 9)
    ]
    assert result["forecast"]["forecast"] == [
        {"month": "2024-09", "value": 24.0}, {"month": "2024-10", "value": 24.0}
    ]
    assert result["forecast"]["backtest"]["naive"]["mae"] == 3
    assert '"sales"' in result["sql"]


def test_monthly_average_is_explicit_and_not_a_sum():
    result = prepare(upload(monthly_rows()), aggregation="avg", periods=1, method="naive")
    assert [item["value"] for item in result["monthly_series"]] == [1.5 * m for m in range(1, 9)]
    assert result["forecast"]["forecast"][0]["value"] == 12


def test_months_crossing_year_end_are_grouped_in_order():
    rows = [(f"2023-{m:02d}-01", m) for m in range(9, 13)] + [
        (f"2024-{m:02d}-01", m) for m in range(1, 5)
    ]
    result = prepare(upload(rows), aggregation="sum", periods=1)
    assert [row["month"] for row in result["monthly_series"]] == [
        "2023-09", "2023-10", "2023-11", "2023-12", "2024-01", "2024-02", "2024-03", "2024-04"
    ]
    assert result["forecast"]["forecast"][0]["month"] == "2024-05"


def test_missing_month_and_insufficient_months_are_not_filled():
    rows = monthly_rows(9)
    rows = [row for row in rows if not row[0].startswith("2024-04")]
    with pytest.raises(DataError, match="连续") as error:
        prepare(upload(rows), aggregation="sum")
    assert error.value.code == "INVALID_ARGUMENT"
    with pytest.raises(DataError, match="至少需要 8"):
        prepare(upload(monthly_rows(7)), aggregation="sum")


@pytest.mark.parametrize("extra, message", [(("", 4), "日期字段存在空值"), (("2024-03-20", ""), "数值字段存在空值")])
def test_missing_date_or_numeric_value_is_rejected(extra, message):
    with pytest.raises(DataError, match=message):
        prepare(upload(monthly_rows() + [extra]), aggregation="sum")


def test_missing_columns_and_wrong_column_types_are_rejected():
    file_id = upload(monthly_rows())
    with pytest.raises(DataError) as missing:
        forecast_csv_monthly(file_id, date_field="无", value_field="金额", aggregation="sum")
    assert missing.value.code == "NO_SUCH_FIELD"
    with pytest.raises(DataError) as wrong_date:
        forecast_csv_monthly(file_id, date_field="金额", value_field="金额", aggregation="sum")
    assert wrong_date.value.code == "UNSUPPORTED_FIELD"
    bad = upload([(f"2024-{m:02d}-01", "未完成") for m in range(1, 9)])
    with pytest.raises(DataError) as wrong_value:
        prepare(bad, aggregation="sum")
    assert wrong_value.value.code == "UNSUPPORTED_FIELD"


@pytest.mark.parametrize("aggregation", ["count", "SUM", "", None, "sum); DROP TABLE sales; --"])
def test_unsupported_aggregation_is_rejected(aggregation):
    file_id = upload(monthly_rows())
    with pytest.raises(DataError, match="统计口径"):
        prepare(file_id, aggregation=aggregation)


def test_invalid_forecast_arguments_and_expired_file_are_reported():
    first = upload(monthly_rows())
    with pytest.raises(DataError, match="1 至 6"):
        prepare(first, aggregation="sum", periods=7)
    upload(monthly_rows())
    with pytest.raises(DataError, match="已失效"):
        prepare(first, aggregation="sum")


def test_actual_quoted_column_names_cannot_inject_sql():
    field = '金额"; DROP TABLE sales; --'
    file_id = upload(monthly_rows(), header=("日期", field))
    result = forecast_csv_monthly(file_id, date_field="日期", value_field=field, aggregation="sum", method="naive")
    assert result["monthly_series"][-1]["value"] == 24
    assert result["forecast"]["forecast"][0]["value"] == 24


def test_large_decimal_aggregation_preserves_the_query_representation():
    rows = [(f"2024-{m:02d}-01", "1000000000000000.01") for m in range(1, 9)]
    result = prepare(upload(rows), aggregation="sum", method="naive", periods=1)
    assert result["monthly_series"][0]["value"] == "1000000000000000.01"
    assert result["forecast"]["forecast"][0]["value"] == pytest.approx(1000000000000000.01)
