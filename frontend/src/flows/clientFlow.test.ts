import { afterEach, describe, expect, it, vi } from 'vitest';
import { postAgentQuestion, postQuestion, uploadCsvFile } from '../api/client';
import { createSampleSalesFile } from '../data/sampleSales';
import { createSampleTimeFile } from '../data/sampleTime';

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('sample data client flows', () => {
  it('uploads sample_sales.csv and runs a classic query', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({
          file_id: 'sales-file',
          filename: 'sample_sales.csv',
          row_count: 12,
          columns: [
            { name: '订单编号', type: 'string' },
            { name: '订单日期', type: 'date' },
            { name: '商品名称', type: 'string' },
            { name: '商品类别', type: 'string' },
            { name: '销售地区', type: 'string' },
            { name: '销售数量', type: 'number' },
            { name: '订单金额', type: 'number' },
            { name: '订单状态', type: 'string' },
          ],
          warnings: [],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'success',
          columns: ['商品类别', '订单金额'],
          rows: [
            ['食品', 650],
            ['家居', 532],
          ],
          sql: 'SELECT "商品类别", SUM("订单金额") FROM "sales" GROUP BY 1',
          source: 'sample_sales.csv',
          message: '',
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const file = createSampleSalesFile();
    expect(file.name).toBe('sample_sales.csv');
    const upload = await uploadCsvFile(file);
    expect(upload.ok).toBe(true);
    if (!upload.ok) {
      throw new Error('sample upload failed');
    }
    expect(upload.data.row_count).toBe(12);

    const result = await postQuestion({
      file_id: upload.data.file_id,
      question: '已完成订单的订单金额合计是多少？',
    });
    expect(result.status).toBe('success');
    if (result.status === 'success') {
      expect(result.rows).toEqual([
        ['食品', 650],
        ['家居', 532],
      ]);
      expect(result.source).toBe('sample_sales.csv');
    }
    expect(fetchMock.mock.calls[0][0]).toBe('/api/files');
    expect(fetchMock.mock.calls[1][0]).toBe('/api/questions');
  });

  it('uploads sample_time.csv and completes the continuous Agent clarification flow', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({
          file_id: 'time-file',
          filename: 'sample_time.csv',
          row_count: 10,
          columns: [
            { name: '应用', type: 'string' },
            { name: '开始时间', type: 'string' },
            { name: '结束时间', type: 'string' },
          ],
          warnings: [],
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'clarification_required',
          session_id: 'sess-flow',
          clarification_id: 'tok-1',
          id: 'timezone',
          question: '开始和结束时间采用哪个时区？',
          options: { UTC: 'UTC', 'Asia/Shanghai': '中国标准时间（上海）' },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'clarification_required',
          session_id: 'sess-flow',
          clarification_id: 'tok-2',
          id: 'cross_day',
          question: '跨过午夜的记录如何按天统计？',
          options: { split: '按自然日拆分', start_day: '全部计入开始日期' },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'clarification_required',
          session_id: 'sess-flow',
          clarification_id: 'tok-3',
          id: 'overlap',
          question: '重叠记录如何统计？',
          options: { separate: '分别累计每条记录', union: '合并重叠时间后统计' },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'clarification_required',
          session_id: 'sess-flow',
          clarification_id: 'tok-4',
          id: 'unit',
          question: '计算结果希望使用什么单位？',
          options: { seconds: '秒', minutes: '分钟', hours: '小时' },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          status: 'success',
          session_id: 'sess-flow',
          columns: ['应用', 'value'],
          rows: [
            ['浏览器', 210],
            ['编辑器', 120],
            ['零时长', 0],
          ],
          sql: 'WITH "filtered" AS (...) SELECT "应用", SUM("duration_seconds") FROM "intervals" GROUP BY "应用"',
          source: 'sample_time.csv',
          message: '已跳过 3 条空值或无法解析的时间记录、1 条结束早于开始的记录。',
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
              {
                tool: 'aggregate',
                arguments: {
                  measure: 'duration_seconds',
                  operation: 'sum',
                  group_by: ['应用'],
                  measure_kind: 'duration',
                },
              },
            ],
          },
        }),
      );
    vi.stubGlobal('fetch', fetchMock);

    const file = createSampleTimeFile();
    expect(file.name).toBe('sample_time.csv');
    const upload = await uploadCsvFile(file);
    expect(upload.ok).toBe(true);
    if (!upload.ok) {
      throw new Error('time upload failed');
    }
    const fileId = upload.data.file_id;

    let response = await postAgentQuestion({
      file_id: fileId,
      session_id: 'sess-flow',
      question: '各应用的使用时长是多少？',
    });
    expect(response.status).toBe('clarification_required');
    if (response.status !== 'clarification_required') {
      throw new Error('expected timezone clarification');
    }
    expect(response.id).toBe('timezone');

    for (const [choice, expectedId] of [
      ['Asia/Shanghai', 'cross_day'],
      ['split', 'overlap'],
      ['separate', 'unit'],
    ] as const) {
      response = await postAgentQuestion({
        file_id: fileId,
        session_id: response.session_id ?? 'sess-flow',
        clarification_id: response.clarification_id,
        choice,
      });
      expect(response.status).toBe('clarification_required');
      if (response.status !== 'clarification_required') {
        throw new Error(`expected ${expectedId} clarification`);
      }
      expect(response.id).toBe(expectedId);
    }

    const final = await postAgentQuestion({
      file_id: fileId,
      session_id: 'sess-flow',
      clarification_id: response.clarification_id,
      choice: 'minutes',
    });
    expect(final.status).toBe('success');
    if (final.status === 'success') {
      expect(final.rows).toEqual([
        ['浏览器', 210],
        ['编辑器', 120],
        ['零时长', 0],
      ]);
      expect(final.plan?.steps).toHaveLength(2);
      expect(final.clarifications).toEqual({
        timezone: 'Asia/Shanghai',
        cross_day: 'split',
        overlap: 'separate',
        unit: 'minutes',
      });
    }

    expect(fetchMock).toHaveBeenCalledTimes(6);
    for (const call of fetchMock.mock.calls.slice(1)) {
      expect(call[0]).toBe('/api/agent/questions');
    }
    const lastBody = JSON.parse(fetchMock.mock.calls[5][1].body);
    expect(lastBody).toMatchObject({
      file_id: 'time-file',
      session_id: 'sess-flow',
      clarification_id: 'tok-4',
      choice: 'minutes',
    });
  });
});
