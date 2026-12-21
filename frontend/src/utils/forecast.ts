import type { ForecastResult } from '../api/client';
import type { ChartSpec } from './chartUtils';

export interface ForecastForm {
  dateField: string;
  valueField: string;
  aggregation: '' | 'sum' | 'avg';
  method: '' | 'auto' | 'naive' | 'moving_average';
  periods: number;
  completeMonths: boolean;
  consistentUnits: boolean;
  allRows: boolean;
}

export function forecastFormError(form: ForecastForm): string | null {
  if (!form.dateField || !form.valueField || !form.aggregation || !form.method) return '请选择日期列、数值列、统计口径和预测方法。';
  if (!Number.isInteger(form.periods) || form.periods < 1 || form.periods > 6) return '预测期数必须为 1 至 6。';
  if (!form.completeMonths || !form.consistentUnits || !form.allRows) return '请先确认三项数据口径。';
  return null;
}

export function forecastChartSpec(result: ForecastResult): ChartSpec | null {
  // A numeric string may preserve precision that a JavaScript number cannot.
  if (result.monthly_series.some((p) => typeof p.value !== 'number' || !Number.isFinite(p.value))) return null;
  const history = result.monthly_series.map((p) => p.value as number);
  const future = result.forecast.forecast.map((p) => p.value);
  return {
    recommended: 'line', available: ['line'], xAxisName: '月份',
    categories: [...result.monthly_series.map((p) => p.month), ...result.forecast.forecast.map((p) => p.month)],
    series: [
      { name: '历史', values: [...history, ...future.map(() => null)] },
      { name: '预测', values: [...history.slice(0, -1).map(() => null), history[history.length - 1], ...future] },
    ],
  };
}

export const FORECAST_METHOD_NAMES: Record<string, string> = {
  naive: '朴素法', moving_average: '移动平均法', auto: '自动选择',
};
