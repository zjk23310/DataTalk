// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ColumnInfo, DrilldownResponse, QuerySuccessResponse } from '../types';
import { postSessionDrilldown } from '../api/analysis';
import { ResultCard } from './ResultCard';

vi.mock('../api/analysis', () => ({
  postSessionDrilldown: vi.fn(),
}));

vi.mock('./ChartPanel', () => ({
  ChartPanel: ({
    spec,
    kind,
    onSelectCategory,
    drillHint,
  }: {
    spec: { categories: string[] };
    kind: string;
    onSelectCategory?: (category: string, index: number) => void;
    drillHint?: string;
  }) => (
    <div>
      <div data-testid="chart-kind">{kind}</div>
      {onSelectCategory && drillHint && <div data-testid="chart-drill-hint">{drillHint}</div>}
      {onSelectCategory &&
        spec.categories.map((category, index) => (
          <button
            key={index}
            type="button"
            data-testid={`chart-click-${index}`}
            onClick={() => onSelectCategory(category, index)}
          >
            {category}
          </button>
        ))}
    </div>
  ),
}));

const drilldownMock = vi.mocked(postSessionDrilldown);

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  drilldownMock.mockReset();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.clearAllMocks();
});

const columns: ColumnInfo[] = [
  { name: '订单编号', type: 'string' },
  { name: '订单日期', type: 'date' },
  { name: '商品名称', type: 'string' },
  { name: '商品类别', type: 'string' },
  { name: '销售地区', type: 'string' },
  { name: '销售数量', type: 'number' },
  { name: '订单金额', type: 'number' },
  { name: '订单状态', type: 'string' },
];

const baseFilters = [{ field: '订单状态', operator: 'eq' as const, value: '已完成' }];

const topData: QuerySuccessResponse = {
  status: 'success',
  session_id: 'sess-1',
  file_id: 'file-1',
  source: 'sample_sales.csv',
  sql: 'SELECT month_sql',
  message: '',
  summary: '按订单日期（按月）分组，统计订单金额合计；筛选匹配 12 条记录，生成 2 行结果。',
  filters: [],
  analysis_action: 'drilldown',
  columns: ['订单日期', 'value'],
  rows: [
    ['2026-02-01T00:00:00', 540],
    ['2026-01-01T00:00:00', 248],
  ],
  scope: {
    file_id: 'file-1',
    operation: 'sum',
    measure: '订单金额',
    filters: baseFilters,
    group_by: ['订单日期'],
    month_field: '订单日期',
  },
};

const layerOne: DrilldownResponse = {
  status: 'success',
  session_id: 'sess-1',
  file_id: 'file-1',
  source: 'sample_sales.csv',
  sheet: null,
  scope: {
    file_id: 'file-1',
    operation: 'sum',
    measure: '订单金额',
    filters: [...baseFilters, { field: '订单日期', operator: 'month', value: '2026-02' }],
    group_by: ['商品类别'],
    month_field: null,
  },
  columns: ['商品类别', 'value'],
  rows: [
    ['食品', 320],
    ['家居', 120],
  ],
  row_count: 3,
  missing_count: 0,
  sql: 'SELECT category_sql',
  message: '',
  sql_statements: ['SELECT category_sql'],
  warnings: [],
};

const layerTwo: DrilldownResponse = {
  ...layerOne,
  scope: {
    file_id: 'file-1',
    operation: 'sum',
    measure: '订单金额',
    filters: [
      ...baseFilters,
      { field: '订单日期', operator: 'month', value: '2026-02' },
      { field: '商品类别', operator: 'eq', value: '食品' },
    ],
    group_by: ['销售地区'],
    month_field: null,
  },
  columns: ['销售地区', 'value'],
  rows: [['华南', 320]],
  row_count: 2,
  sql: 'SELECT region_sql',
};

function renderCard(overrides: Partial<React.ComponentProps<typeof ResultCard>> = {}) {
  act(() => {
    root.render(
      <ResultCard
        originalQuestion="按月统计已完成订单销售额"
        data={topData}
        confirmedSteps={[]}
        onOpenSql={() => {}}
        sessionId="sess-1"
        fileColumns={columns}
        resetKey="sess-1:file-1"
        {...overrides}
      />,
    );
  });
}

function clickByText(label: string) {
  const button = Array.from(container.querySelectorAll('button')).find((b) =>
    b.textContent?.includes(label),
  );
  expect(button, label).toBeDefined();
  return button!;
}

describe('ResultCard drilldown stack', () => {
  it('drills from month to category with month filter and breadcrumb, then back and reset', async () => {
    drilldownMock
      .mockResolvedValueOnce({ ok: true, data: layerOne })
      .mockResolvedValueOnce({ ok: true, data: layerTwo })
      .mockResolvedValueOnce({ ok: true, data: layerOne })
      .mockResolvedValueOnce({ ok: true, data: { ...layerOne, scope: topData.scope!, columns: topData.columns, rows: topData.rows, sql: topData.sql } });

    renderCard();
    const dimensionSelect = container.querySelector<HTMLSelectElement>('.drilldown-dim-picker select');
    expect(dimensionSelect?.value).toBe('商品类别');
    expect(container.querySelector('[data-testid="chart-drill-hint"]')?.textContent).toContain('可下钻');
    expect(container.querySelector('[data-testid="chart-drill-hint"]')?.textContent).toContain('商品类别');

    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });

    expect(drilldownMock).toHaveBeenCalledTimes(1);
    expect(drilldownMock.mock.calls[0][0]).toBe('sess-1');
    expect(drilldownMock.mock.calls[0][1]).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      filters: [...baseFilters, { field: '订单日期', operator: 'month', value: '2026-02' }],
      group_by: ['商品类别'],
    });
    expect(container.textContent).toContain('订单日期 = 2026-02');
    expect(container.querySelector<HTMLSelectElement>('.drilldown-dim-picker select')?.value).toBe('销售地区');
    expect(container.textContent).toContain(
      '按 商品类别 分组，统计 订单金额合计；筛选匹配 3 条记录，生成 2 行结果。',
    );

    // 第二层：点击分类“食品”，追加 eq 过滤并切换到下一个维度
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });
    expect(drilldownMock).toHaveBeenCalledTimes(2);
    expect(drilldownMock.mock.calls[1][1]).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      filters: [
        ...baseFilters,
        { field: '订单日期', operator: 'month', value: '2026-02' },
        { field: '商品类别', operator: 'eq', value: '食品' },
      ],
      group_by: ['销售地区'],
    });
    expect(container.textContent).toContain('商品类别 = 食品');
    expect(container.textContent).toContain('华南');

    // 返回上一级：重发上一层的完整请求
    await act(async () => {
      clickByText('返回上一级').click();
    });
    expect(drilldownMock).toHaveBeenCalledTimes(3);
    expect(drilldownMock.mock.calls[2][1]).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      filters: [...baseFilters, { field: '订单日期', operator: 'month', value: '2026-02' }],
      group_by: ['商品类别'],
    });
    expect(container.textContent).not.toContain('商品类别 = 食品');
    expect(container.textContent).toContain('订单日期 = 2026-02');

    // 再返回顶层：重发顶层请求（含 month_field）
    await act(async () => {
      clickByText('返回上一级').click();
    });
    expect(drilldownMock).toHaveBeenCalledTimes(4);
    expect(drilldownMock.mock.calls[3][1]).toEqual({
      file_id: 'file-1',
      operation: 'sum',
      measure: '订单金额',
      filters: baseFilters,
      group_by: ['订单日期'],
      month_field: '订单日期',
    });
    expect(container.textContent).not.toContain('订单日期 = 2026-02');
  });

  it('resets to the top level without refetching and clears when resetKey changes', async () => {
    drilldownMock.mockResolvedValue({ ok: true, data: layerOne });
    renderCard();
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });
    expect(container.textContent).toContain('订单日期 = 2026-02');

    act(() => {
      clickByText('重置到顶层').click();
    });
    expect(drilldownMock).toHaveBeenCalledTimes(1);
    expect(container.textContent).not.toContain('订单日期 = 2026-02');

    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });
    expect(container.textContent).toContain('订单日期 = 2026-02');

    // 切换会话/数据表：resetKey 变化时必须清空下钻栈
    renderCard({ resetKey: 'sess-1:file-2' });
    expect(container.textContent).not.toContain('订单日期 = 2026-02');
    expect(container.textContent).toContain(
      '按订单日期（按月）分组，统计订单金额合计；筛选匹配 12 条记录，生成 2 行结果。',
    );
  });

  it('sends is_null without value for null groups and keeps high-precision strings verbatim', async () => {
    const precise = '00123456789012345678901234567890.1234';
    const categoryData: QuerySuccessResponse = {
      ...topData,
      summary: '',
      columns: ['商品类别', 'value'],
      rows: [
        [null, 12],
        [precise, '90071992547409931234.5'],
      ],
      scope: {
        file_id: 'file-1',
        operation: 'sum',
        measure: '订单金额',
        filters: baseFilters,
        group_by: ['商品类别'],
      },
    };
    drilldownMock.mockResolvedValue({
      ok: true,
      data: {
        ...layerOne,
        scope: {
          file_id: 'file-1',
          operation: 'sum',
          measure: '订单金额',
          filters: [...baseFilters, { field: '商品类别', operator: 'is_null' }],
          group_by: ['销售地区'],
        },
      },
    });
    renderCard({ data: categoryData });
    expect(container.querySelector<HTMLSelectElement>('.drilldown-dim-picker select')?.value).toBe('销售地区');

    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });
    const firstRequest = drilldownMock.mock.calls[0][1];
    expect(firstRequest.filters).toContainEqual({ field: '商品类别', operator: 'is_null' });
    const nullFilter = firstRequest.filters!.find((filter) => filter.operator === 'is_null');
    expect(nullFilter && 'value' in nullFilter).toBe(false);

    drilldownMock.mockClear();
    renderCard({ data: categoryData, resetKey: 'sess-1:file-1:refreshed' });
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-1"]')!.click();
    });
    expect(drilldownMock.mock.calls[0][1].filters).toContainEqual({
      field: '商品类别',
      operator: 'eq',
      value: precise,
    });
  });

  it('shows API errors inline and keeps the current layer', async () => {
    drilldownMock.mockResolvedValue({
      ok: false,
      error: { status: 'error', code: 'TIMEOUT', message: '分析请求超时，请缩小分析范围或稍后重试。', httpStatus: 408 },
    });
    renderCard();
    await act(async () => {
      container.querySelector<HTMLButtonElement>('[data-testid="chart-click-0"]')!.click();
    });
    expect(container.textContent).toContain('下钻未成功');
    expect(container.textContent).toContain('TIMEOUT');
    expect(container.textContent).toContain('HTTP 408');
    expect(container.textContent).not.toContain('订单日期 = 2026-02');
    // 仍在顶层，可继续尝试下钻
    expect(container.querySelector('[data-testid="chart-click-0"]')).not.toBeNull();
  });

  it('disables chart drilldown without a linked session, file columns, or next dimension', () => {
    renderCard({ sessionId: null, fileColumns: null });
    expect(container.querySelector('.drilldown-bar')).toBeNull();
    expect(container.querySelector('[data-testid="chart-click-0"]')).toBeNull();

    renderCard({ fileColumns: null });
    expect(container.querySelector('.drilldown-bar')).toBeNull();

    // 只有日期分组字段和数值列时，没有可下钻的下一维度
    renderCard({ fileColumns: columns.filter((c) => c.type === 'number' || c.name === '订单日期') });
    expect(container.querySelector('.drilldown-bar')).not.toBeNull();
    expect(container.querySelector('[data-testid="chart-click-0"]')).toBeNull();
  });
});
