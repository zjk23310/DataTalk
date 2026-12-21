import type { ForecastRequest, ForecastResult } from '../api/client';

export const forecastRequest: ForecastRequest = {
  file_id: 'file-1', date_field: '日期', value_field: '金额', aggregation: 'sum', periods: 2, method: 'naive',
  confirmed: { complete_months: true, consistent_units: true, all_rows: true },
};

export function forecastResult(): ForecastResult {
  const points = [
    { month: '2024-07', actual: 21, predicted: 18, error: 3 },
    { month: '2024-08', actual: 24, predicted: 21, error: 3 },
  ];
  return {
    status: 'success', source: 'test.csv', date_field: '日期', value_field: '金额', aggregation: 'sum',
    scope: 'all_rows', sql: 'SELECT ... FROM sales',
    monthly_series: Array.from({ length: 8 }, (_, i) => ({ month: `2024-${String(i + 1).padStart(2, '0')}`, value: (i + 1) * 3, row_count: 2 })),
    forecast: {
      requested_method: 'naive', selected_method: 'naive', history_count: 8, holdout_count: 2, window: 3,
      forecast: [{ month: '2024-09', value: 24 }, { month: '2024-10', value: 24 }],
      backtest: { naive: { mae: 3, rmse: 3, points }, moving_average: { mae: 6, rmse: 6, points } },
    },
  };
}
