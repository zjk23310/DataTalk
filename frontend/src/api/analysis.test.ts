import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  postSessionComparison,
  postSessionContribution,
  postSessionDrilldown,
} from './analysis';

const common = {
  status: 'success',
  session_id: 'session-1',
  file_id: 'file-1',
  source: 'sample_sales.csv',
  sheet: null,
  sql_statements: ['SELECT 1'],
  warnings: [],
};

const drilldownResponse = {
  ...common,
  scope: {
    file_id: 'file-1',
    operation: 'sum',
    measure: '订单金额',
    filters: [{ field: '订单状态', operator: 'eq', value: '已完成' }],
    group_by: ['商品类别'],
    month_field: null,
  },
  columns: ['商品类别', 'value'],
  rows: [['食品', 320], ['家居', 120], [null, 10]],
  row_count: 3,
  missing_count: 0,
  sql: 'SELECT ...',
  message: '',
};

const comparisonResponse = {
  ...common,
  scope: {
    file_id: 'file-1',
    operation: 'sum',
    measure: '订单金额',
    filters: [],
    date_field: '订单日期',
    month: '2026-02',
    comparison: 'mom',
  },
  baseline: { start: '2026-01-01', end: '2026-01-31', row_count: 2, missing_count: 0, value: 248 },
  current: { start: '2026-02-01', end: '2026-02-28', row_count: 3, missing_count: 0, value: 540 },
  change: 292,
  change_rate: 1.1774193548387097,
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('analysis API', () => {
  it('posts drilldown requests to the session analysis endpoint and preserves raw values', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(drilldownResponse), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const body = {
      file_id: 'file-1',
      operation: 'sum' as const,
      measure: '订单金额',
      filters: [{ field: '订单状态', operator: 'eq' as const, value: '已完成' }],
      group_by: ['商品类别'],
    };
    const result = await postSessionDrilldown('session-1', body);
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.data.rows).toEqual([['食品', 320], ['家居', 120], [null, 10]]);
      expect(result.data.scope.group_by).toEqual(['商品类别']);
    }
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/session-1/analysis/drilldown');
    const [, init] = fetchMock.mock.calls[0];
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual(body);
  });

  it('preserves high-precision numeric strings and null cells verbatim', async () => {
    const precise = {
      ...drilldownResponse,
      rows: [['超长编号', '123456789012345678901234567890.12345678'], [null, null]],
    };
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify(precise), { status: 200 })),
    );
    const result = await postSessionDrilldown('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      group_by: ['商品类别'],
    });
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.data.rows[0][0]).toBe('超长编号');
      expect(result.data.rows[0][1]).toBe('123456789012345678901234567890.12345678');
      expect(result.data.rows[1][1]).toBeNull();
    }
  });

  it('surfaces FastAPI 422 detail arrays instead of a generic failure message', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [
              {
                type: 'string_pattern_mismatch',
                loc: ['body', 'month'],
                msg: "String should match pattern '^[0-9]{4}-(0[1-9]|1[0-2])$'",
              },
            ],
          }),
          { status: 422 },
        ),
      ),
    );
    const result = await postSessionComparison('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-13',
      comparison: 'mom',
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe('INVALID_ARGUMENT');
      expect(result.error.httpStatus).toBe(422);
      expect(result.error.message).toContain('month');
      expect(result.error.message).toContain('String should match pattern');
    }
  });

  it.each([
    [403, 'POLICY_DENIED'],
    [404, 'INVALID_ARGUMENT'],
    [409, 'INVALID_ARGUMENT'],
  ])('maps business error payloads for HTTP %s', async (status, code) => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'error',
            code,
            message: status === 409 ? '所选数据表不属于当前会话。' : '分析被拒绝。',
          }),
          { status },
        ),
      ),
    );
    const result = await postSessionContribution('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-02',
      comparison: 'mom',
      dimension: '商品类别',
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe(code);
      expect(result.error.httpStatus).toBe(status);
      expect(result.error.message).toContain(status === 409 ? '不属于当前会话' : '分析被拒绝');
    }
  });

  it('maps aborted requests to TIMEOUT', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new DOMException('aborted', 'AbortError')),
    );
    const result = await postSessionDrilldown('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      group_by: ['商品类别'],
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe('TIMEOUT');
      expect(result.error.message).toContain('超时');
    }
  });

  it('rejects malformed success payloads instead of displaying them', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ ...common, scope: { file_id: 'file-1' }, columns: ['商品类别'] }),
          { status: 200 },
        ),
      ),
    );
    const result = await postSessionDrilldown('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      group_by: ['商品类别'],
    });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe('DEPENDENCY_UNAVAILABLE');
      expect(result.error.message).toContain('结构不完整');
    }
  });

  it('parses comparison and contribution responses', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(comparisonResponse), { status: 200 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ...comparisonResponse,
            scope: { ...comparisonResponse.scope, dimension: '商品类别', operation: 'sum' },
            columns: ['商品类别', 'baseline', 'current', 'change', 'contribution_rate'],
            rows: [['食品', 160, 320, 160, 0.5479], ['文具', null, 100, 100, 0.3425]],
          }),
          { status: 200 },
        ),
      );
    vi.stubGlobal('fetch', fetchMock);

    const compared = await postSessionComparison('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-02',
      comparison: 'mom',
    });
    expect(compared.ok).toBe(true);
    if (compared.ok) {
      expect(compared.data.change).toBe(292);
      expect(compared.data.change_rate).toBeCloseTo(1.1774, 3);
    }

    const contributed = await postSessionContribution('session-1', {
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-02',
      comparison: 'mom',
      dimension: '商品类别',
    });
    expect(contributed.ok).toBe(true);
    if (contributed.ok) {
      expect(contributed.data.rows[1]).toEqual(['文具', null, 100, 100, 0.3425]);
    }
    expect(fetchMock.mock.calls[1][0]).toBe('/api/sessions/session-1/analysis/contribution');
  });
});
