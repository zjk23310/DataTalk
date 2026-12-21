import { describe, expect, it } from 'vitest';
import { forecastChartSpec, forecastFormError, type ForecastForm } from './forecast';
import { forecastResult } from '../test/forecastFixture';

const valid: ForecastForm = { dateField: '日期', valueField: '金额', aggregation: 'sum', method: 'naive', periods: 3, completeMonths: true, consistentUnits: true, allRows: true };

describe('forecast input and chart', () => {
  it('requires fields, a valid horizon and all three confirmations', () => {
    expect(forecastFormError(valid)).toBeNull();
    expect(forecastFormError({ ...valid, dateField: '' })).toContain('日期');
    expect(forecastFormError({ ...valid, periods: 7 })).toContain('1 至 6');
    for (const key of ['completeMonths', 'consistentUnits', 'allRows'] as const) {
      expect(forecastFormError({ ...valid, [key]: false })).toContain('确认');
    }
  });
  it('plots history and forecast separately with a shared boundary point', () => {
    const chart = forecastChartSpec(forecastResult());
    expect(chart?.categories).toHaveLength(10);
    expect(chart?.series[0].values.slice(-3)).toEqual([24, null, null]);
    expect(chart?.series[1].values.slice(-3)).toEqual([24, 24, 24]);
  });
  it('keeps high precision strings in the table instead of rounding a chart', () => {
    const result = forecastResult();
    result.monthly_series[0].value = '1000000000000000.01';
    expect(forecastChartSpec(result)).toBeNull();
  });
});
