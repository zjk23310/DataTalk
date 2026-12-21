import { afterEach, describe, expect, it, vi } from 'vitest';
import { postMonthlyForecast } from './client';
import { forecastRequest, forecastResult } from '../test/forecastFixture';

afterEach(() => vi.unstubAllGlobals());

describe('monthly forecast API', () => {
  it('sends explicit options and confirmations and parses the result', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(forecastResult())));
    vi.stubGlobal('fetch', fetchMock);
    const result = await postMonthlyForecast(forecastRequest);
    expect(result.status).toBe('success');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/forecasts/monthly');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual(forecastRequest);
  });
  it('exposes backend field and data errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 'INVALID_ARGUMENT', message: '月份不连续' }), { status: 400 })));
    expect(await postMonthlyForecast(forecastRequest)).toMatchObject({ status: 'error', code: 'INVALID_ARGUMENT', message: '月份不连续', httpStatus: 400 });
  });
  it('rejects malformed success responses rather than rendering inaccurate results', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'success', monthly_series: [] }))));
    expect(await postMonthlyForecast(forecastRequest)).toMatchObject({ status: 'error', code: 'DEPENDENCY_UNAVAILABLE' });
  });
  it('reports network failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
    expect(await postMonthlyForecast(forecastRequest)).toMatchObject({ status: 'error', code: 'DEPENDENCY_UNAVAILABLE' });
  });
  it('reports a timed-out request distinctly from a network failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation((_url: string, init: RequestInit) =>
      new Promise((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))))));
    expect(await postMonthlyForecast(forecastRequest, '', 1)).toMatchObject({ status: 'error', code: 'TIMEOUT' });
  });
});
