"""Explicit monthly CSV forecast endpoint; no model or history side effects."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from .errors import DataError
from .forecast_data import forecast_csv_monthly

router = APIRouter()


class ForecastConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    complete_months: StrictBool
    consistent_units: StrictBool
    all_rows: StrictBool


class MonthlyForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: StrictStr = Field(min_length=1, max_length=128)
    date_field: StrictStr = Field(min_length=1, max_length=128)
    value_field: StrictStr = Field(min_length=1, max_length=128)
    aggregation: Literal["sum", "avg"]
    periods: StrictInt = Field(ge=1, le=6)
    method: Literal["auto", "naive", "moving_average"]
    window: StrictInt = Field(default=3, ge=1)
    confirmed: ForecastConfirmation


@router.post("/api/forecasts/monthly")
def monthly_forecast(request: MonthlyForecastRequest) -> dict:
    if not (request.confirmed.complete_months and request.confirmed.consistent_units and request.confirmed.all_rows):
        raise DataError(
            "INVALID_ARGUMENT",
            "请确认历史月份完整、数值单位及业务范围一致，并确认全表统计口径。",
        )
    result = forecast_csv_monthly(
        request.file_id,
        date_field=request.date_field,
        value_field=request.value_field,
        aggregation=request.aggregation,
        periods=request.periods,
        method=request.method,
        window=request.window,
    )
    return {"status": "success", **result}
