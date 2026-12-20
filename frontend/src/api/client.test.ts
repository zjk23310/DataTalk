import { afterEach, describe, expect, it, vi } from 'vitest';
import { postQuestion, uploadCsvFile } from './client';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('API client', () => {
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
});
