import { describe, expect, it } from 'vitest';
import { postMonthlyForecast, uploadCsvFile } from '../api/client';

// Opt in only for a local backend with an isolated DATATALK_DATA_DIR.
const base = (import.meta as ImportMeta & { env: Record<string, string | undefined> }).env.VITE_DATATALK_TEST_BASE_URL;

describe.skipIf(!base)('monthly forecast live API', () => {
  it('uploads synthetic CSV and displays the exact returned series and forecast', async () => {
    const rows = Array.from({ length: 8 }, (_, i) => `2024-${String(i + 1).padStart(2, '0')}-01,${(i + 1) * 3}`);
    const upload = await uploadCsvFile(new File([`date,amount\n${rows.join('\n')}\n`], 'forecast-test.csv'), base);
    expect(upload.ok).toBe(true);
    if (!upload.ok) throw new Error(upload.error.message);
    const response = await postMonthlyForecast({
      file_id: upload.data.file_id, date_field: 'date', value_field: 'amount', aggregation: 'sum', periods: 2, method: 'naive',
      confirmed: { complete_months: true, consistent_units: true, all_rows: true },
    }, base);
    expect(response.status).toBe('success');
    if (response.status !== 'success') throw new Error(response.message);
    expect(response.monthly_series.map((p) => p.value)).toEqual([3, 6, 9, 12, 15, 18, 21, 24]);
    expect(response.forecast.forecast.map((p) => p.value)).toEqual([24, 24]);
    expect(response.forecast.backtest.naive.mae).toBe(3);
  });
});
