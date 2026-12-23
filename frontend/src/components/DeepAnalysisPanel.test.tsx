// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FileInfo } from '../types';
import { DeepAnalysisPanel } from './DeepAnalysisPanel';

vi.mock('./ChartPanel', () => ({
  ChartPanel: ({ kind }: { kind: string }) => <div data-testid="deep-chart-kind">{kind}</div>,
}));

const file: FileInfo = {
  file_id: 'file-1',
  filename: 'sample_sales.csv',
  row_count: 12,
  warnings: [],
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
};

const scopeBase = {
  file_id: 'file-1',
  operation: 'sum',
  measure: '订单金额',
  filters: [],
  date_field: '订单日期',
  month: '2026-02',
  comparison: 'mom',
};

const comparisonPayload = {
  status: 'success',
  session_id: 'sess-1',
  file_id: 'file-1',
  source: 'sample_sales.csv',
  sheet: null,
  scope: scopeBase,
  sql_statements: ['SELECT baseline_current'],
  warnings: ['仅统计文件中存在的记录，不保证月份已完整采集。'],
  baseline: { start: '2026-01-01', end: '2026-01-31', row_count: 2, missing_count: 0, value: 248 },
  current: { start: '2026-02-01', end: '2026-02-28', row_count: 3, missing_count: 0, value: 540 },
  change: 292,
  change_rate: null,
};

const contributionPayload = {
  ...comparisonPayload,
  scope: { ...scopeBase, dimension: '商品类别' },
  sql_statements: ['SELECT contribution'],
  columns: ['商品类别', 'baseline', 'current', 'change', 'contribution_rate'],
  rows: [
    ['食品', 160, 320, 160, 0.5479],
    ['文具', null, 100, 100, 0.3425],
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function setNativeValue(element: HTMLInputElement | HTMLSelectElement, value: string) {
  const prototype =
    element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set;
  setter?.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
  element.dispatchEvent(new Event('change', { bubbles: true }));
}

function buttonByText(label: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll('button')).find((candidate) =>
    candidate.textContent?.includes(label),
  );
  expect(button, label).toBeDefined();
  return button!;
}

function field<T extends HTMLInputElement | HTMLSelectElement>(label: string): T {
  const element = container.querySelector<T>(`[aria-label="${label}"]`);
  expect(element, label).not.toBeNull();
  return element!;
}

describe('DeepAnalysisPanel', () => {
  it('runs comparison and contribution, shows null rates as —, notes no causation, and has no duplicate drilldown', async () => {
    const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url.endsWith('/analysis/comparison')) return jsonResponse(comparisonPayload);
      if (url.endsWith('/analysis/contribution')) return jsonResponse(contributionPayload);
      return jsonResponse({ status: 'error', code: 'INVALID_ARGUMENT', message: '未知路径' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const ensureSessionId = vi.fn(async () => 'sess-unused');

    act(() => {
      root.render(
        <DeepAnalysisPanel file={file} sessionId="sess-1" ensureSessionId={ensureSessionId} />,
      );
    });
    act(() => buttonByText('展开面板').click());

    act(() => {
      setNativeValue(field<HTMLInputElement>('本期月份'), '2026-02');
      setNativeValue(field<HTMLSelectElement>('数值指标'), '订单金额');
    });
    await act(async () => {
      buttonByText('计算环比').click();
    });

    expect(ensureSessionId).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/sess-1/analysis/comparison');
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-02',
      comparison: 'mom',
    });

    const periodCards = Array.from(container.querySelectorAll('.period-card')).map(
      (card) => card.textContent ?? '',
    );
    expect(periodCards).toHaveLength(4);
    expect(periodCards[0]).toContain('248');
    expect(periodCards[1]).toContain('540');
    expect(periodCards[2]).toContain('292');
    expect(periodCards[3]).toContain('变化率');
    expect(periodCards[3]).toContain('—');
    expect(container.textContent).not.toContain('NaN');
    expect(container.textContent).not.toContain('Infinity');
    expect(container.textContent).toContain('不保证月份已完整采集');

    // 选择拆分维度后切换为 contribution，且聚合方式限制为 sum/count
    act(() => {
      setNativeValue(field<HTMLSelectElement>('变化贡献拆分维度'), '商品类别');
    });
    const operationOptions = Array.from(
      field<HTMLSelectElement>('聚合方式').options,
    ).map((option) => option.value);
    expect(operationOptions).toEqual(['sum', 'count']);

    await act(async () => {
      buttonByText('计算变化贡献').click();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toBe('/api/sessions/sess-1/analysis/contribution');
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      date_field: '订单日期',
      month: '2026-02',
      comparison: 'mom',
      dimension: '商品类别',
    });
    expect(container.textContent).toContain('仅说明各项如何组成净变化，不证明因果原因');
    expect(container.textContent).toContain('54.79%');
    expect(container.textContent).toContain('34.25%');
    const rows = Array.from(container.querySelectorAll('.deep-contribution-table tbody tr'));
    expect(rows).toHaveLength(2);
    expect(rows[1].textContent).toContain('文具');
    expect(rows[1].textContent).toContain('—');
    expect(container.querySelector('[data-testid="deep-chart-kind"]')?.textContent).toBe('difference');

    // 深度分析面板不再提供重复的贡献行下钻入口；点击行不会发起 drilldown 请求
    expect(container.querySelector('.deep-contribution-table button')).toBeNull();
    expect(container.textContent).not.toContain('下钻');
    await act(async () => {
      rows[0].dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('validates the month locally, creates a session when missing, and surfaces 422/business errors', async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) =>
      jsonResponse(
        {
          detail: [
            {
              type: 'string_pattern_mismatch',
              loc: ['body', 'month'],
              msg: "String should match pattern '^[0-9]{4}-(0[1-9]|1[0-2])$'",
            },
          ],
        },
        422,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    const ensureSessionId = vi.fn(async () => 'sess-created');

    act(() => {
      root.render(
        <DeepAnalysisPanel file={file} sessionId={null} ensureSessionId={ensureSessionId} />,
      );
    });
    act(() => buttonByText('展开面板').click());

    act(() => {
      setNativeValue(field<HTMLInputElement>('本期月份'), '2026-13');
    });
    await act(async () => {
      buttonByText('计算环比').click();
    });
    expect(container.textContent).toContain('格式为 YYYY-MM');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(ensureSessionId).not.toHaveBeenCalled();

    act(() => {
      setNativeValue(field<HTMLInputElement>('本期月份'), '2026-02');
      setNativeValue(field<HTMLSelectElement>('数值指标'), '订单金额');
    });
    await act(async () => {
      buttonByText('计算环比').click();
    });

    expect(ensureSessionId).toHaveBeenCalledWith('file-1');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/sess-created/analysis/comparison');
    expect(container.textContent).toContain('深度分析未成功');
    expect(container.textContent).toContain('INVALID_ARGUMENT');
    expect(container.textContent).toContain('HTTP 422');
    expect(container.textContent).toContain('String should match pattern');
    expect(container.querySelector('.comparison-grid')).toBeNull();

    // 业务错误（如 409 数据表不属于会话）同样显示错误卡片而不展示旧结果
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { status: 'error', code: 'INVALID_ARGUMENT', message: '所选数据表不属于当前会话。' },
        409,
      ),
    );
    await act(async () => {
      buttonByText('计算环比').click();
    });
    expect(container.textContent).toContain('所选数据表不属于当前会话。');
    expect(container.textContent).toContain('HTTP 409');
  });
});
