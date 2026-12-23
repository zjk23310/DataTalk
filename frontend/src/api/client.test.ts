import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchExcelSheets, postAgentQuestion, postQuestion, uploadCsvFile } from './client';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('API client', () => {
  it('passes Excel sheet names through the upload URL query only when provided', async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(
        JSON.stringify({
          file_id: 'xlsx-1',
          filename: 'sales.xlsx',
          row_count: 2,
          columns: [{ name: '类别', type: 'string' }],
          warnings: [],
          format: 'xlsx',
          sheet: '汇总 表',
          sheets: ['数据', '汇总 表'],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    const file = new File(['xlsx'], 'sales.xlsx');

    const withSheet = await uploadCsvFile(file, { sheet: '汇总 表' });
    expect(withSheet.ok).toBe(true);
    if (withSheet.ok) {
      expect(withSheet.data.sheet).toBe('汇总 表');
      expect(withSheet.data.sheets).toEqual(['数据', '汇总 表']);
    }
    expect(fetchMock.mock.calls[0][0]).toBe('/api/files?sheet=%E6%B1%87%E6%80%BB%20%E8%A1%A8');

    await uploadCsvFile(file, { sheet: '   ' });
    expect(fetchMock.mock.calls[1][0]).toBe('/api/files');

    await uploadCsvFile(file);
    expect(fetchMock.mock.calls[2][0]).toBe('/api/files');
  });

  it('lists Excel sheets through /api/files/sheets and surfaces inspection errors', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ format: 'xlsx', sheets: ['订单明细', '类别汇总'], default_sheet: '订单明细' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: 'error',
            code: 'INVALID_ARGUMENT',
            message: '无法读取 .xlsx 文件，请确认文件未损坏、未加密且为有效的 Excel 工作簿。',
          }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ format: 'xlsx' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);
    const file = new File(['xlsx'], 'sample_sales_sheets.xlsx');

    const listed = await fetchExcelSheets(file);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/files/sheets');
    expect(fetchMock.mock.calls[0][1].method).toBe('POST');
    expect(fetchMock.mock.calls[0][1].body).toBeInstanceOf(FormData);
    expect(listed.ok).toBe(true);
    if (listed.ok) {
      expect(listed.data.sheets).toEqual(['订单明细', '类别汇总']);
      expect(listed.data.default_sheet).toBe('订单明细');
    }

    const broken = await fetchExcelSheets(file);
    expect(broken.ok).toBe(false);
    if (!broken.ok) {
      expect(broken.error.code).toBe('INVALID_ARGUMENT');
      expect(broken.error.message).toContain('无法读取 .xlsx');
    }

    const malformed = await fetchExcelSheets(file);
    expect(malformed.ok).toBe(false);
    if (!malformed.ok) {
      expect(malformed.error.code).toBe('DEPENDENCY_UNAVAILABLE');
      expect(malformed.error.message).toContain('工作表列表响应格式异常');
    }
  });

  it('parses the backend sheet-not-found error message clearly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'error',
            code: 'INVALID_ARGUMENT',
            message: '工作表「不存在」不存在或不可见。',
          }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );
    const result = await uploadCsvFile(new File(['xlsx'], 'sales.xlsx'), { sheet: '不存在' });
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe('INVALID_ARGUMENT');
      expect(result.error.message).toContain('工作表「不存在」不存在或不可见');
    }
  });

  it('parses non-2xx JSON error bodies for uploadCsvFile', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'error',
            code: 'INVALID_ARGUMENT',
            message: '列名重复，请将重复列重命名后再上传。',
          }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );
    const file = new File(['a,a\n1,2'], 'dup.csv', { type: 'text/csv' });
    const result = await uploadCsvFile(file);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error.code).toBe('INVALID_ARGUMENT');
      expect(result.error.httpStatus).toBe(400);
      expect(result.error.message).toContain('列名重复');
    }
  });

  it('sends choice key payload and returns structured clarification or success', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'clarification_required',
          id: 'order_status',
          question: '统计时应包含哪些订单？',
          options: { completed: '仅已完成订单', all: '全部订单（包括已取消订单）' },
          clarification_id: 'tok-2',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await postQuestion({
      file_id: 'f1',
      clarification_id: 'tok-1',
      choice: 'amount',
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init.body)).toEqual({
      file_id: 'f1',
      clarification_id: 'tok-1',
      choice: 'amount',
    });
    expect(res.status).toBe('clarification_required');
  });

  it('parses non-2xx POLICY_DENIED response on /api/questions', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'error',
            code: 'POLICY_DENIED',
            message: '仅允许单条只读查询。',
          }),
          { status: 400, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );

    const res = await postQuestion({ file_id: 'f1', question: 'DROP TABLE sales' });
    expect(res.status).toBe('error');
    if (res.status === 'error') {
      expect(res.code).toBe('POLICY_DENIED');
      expect(res.httpStatus).toBe(400);
    }
  });

  it('maps network failure to DEPENDENCY_UNAVAILABLE', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const res = await postQuestion({ file_id: 'f1', question: '测试' });
    expect(res.status).toBe('error');
    if (res.status === 'error') {
      expect(res.code).toBe('DEPENDENCY_UNAVAILABLE');
    }
  });

  it('sends session and clarification payloads to /api/agent/questions', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'clarification_required',
          session_id: 'sess-1',
          clarification_id: 'tok-1',
          id: 'unit',
          question: '计算结果希望使用什么单位？',
          options: { seconds: '秒', minutes: '分钟', hours: '小时' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await postAgentQuestion({
      file_id: 'f1',
      session_id: 'sess-1',
      question: '各应用的使用时长是多少？',
    });

    expect(fetchMock.mock.calls[0][0]).toBe('/api/agent/questions');
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse(init.body)).toEqual({
      file_id: 'f1',
      session_id: 'sess-1',
      question: '各应用的使用时长是多少？',
    });
    expect(res.status).toBe('clarification_required');
    if (res.status === 'clarification_required') {
      expect(res.session_id).toBe('sess-1');
      expect(res.id).toBe('unit');
    }
  });

  it('parses agent success with plan, unit and clarifications', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'success',
            session_id: 'sess-1',
            columns: ['应用', 'value'],
            rows: [['浏览器', 210]],
            sql: 'WITH "filtered" AS (...) SELECT ...',
            source: 'sample_time.csv',
            message: '已跳过 1 条空值或无法解析的时间记录。',
            unit: 'minutes',
            clarifications: {
              timezone: 'Asia/Shanghai',
              cross_day: 'split',
              overlap: 'separate',
              unit: 'minutes',
            },
            plan: {
              status: 'ready',
              steps: [
                { tool: 'calculate_duration', arguments: { start: '开始时间', end: '结束时间' } },
                { tool: 'aggregate', arguments: { measure: 'duration_seconds', operation: 'sum', group_by: ['应用'], measure_kind: 'duration' } },
              ],
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );

    const res = await postAgentQuestion({
      file_id: 'f1',
      session_id: 'sess-1',
      clarification_id: 'tok-1',
      choice: 'minutes',
    });
    expect(res.status).toBe('success');
    if (res.status === 'success') {
      expect(res.rows).toEqual([['浏览器', 210]]);
      expect(res.unit).toBe('minutes');
      expect(res.plan?.steps).toHaveLength(2);
      expect(res.clarifications?.unit).toBe('minutes');
    }
  });

  it('maps agent business errors returned with HTTP 200 as errors', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'error',
            code: 'NOT_ANALYZABLE',
            message: '模型提出了不支持的工具或参数。',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );

    const res = await postAgentQuestion({
      file_id: 'f1',
      session_id: 'sess-1',
      question: '删除文件',
    });
    expect(res.status).toBe('error');
    if (res.status === 'error') {
      expect(res.code).toBe('NOT_ANALYZABLE');
      expect(res.httpStatus).toBe(200);
    }
  });

  it('rejects malformed agent success or unknown status instead of showing success', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'success',
            columns: ['应用', 'value'],
            rows: [['浏览器', 210]],
            sql: 'SELECT 1',
            source: 'sample_time.csv',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );
    const missingSession = await postAgentQuestion({
      file_id: 'f1',
      session_id: 'sess-1',
      question: '问题',
    });
    expect(missingSession.status).toBe('error');
    if (missingSession.status === 'error') {
      expect(missingSession.code).toBe('DEPENDENCY_UNAVAILABLE');
    }

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ status: 'running' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    );
    const unknownStatus = await postQuestion({ file_id: 'f1', question: '问题' });
    expect(unknownStatus.status).toBe('error');
    if (unknownStatus.status === 'error') {
      expect(unknownStatus.code).toBe('DEPENDENCY_UNAVAILABLE');
    }
  });
});
