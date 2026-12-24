// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { QuerySuccessResponse } from '../types';
import { ResultCard } from './ResultCard';

vi.mock('./ChartPanel', () => ({
  ChartPanel: ({ kind }: { kind: string }) => <div data-testid="chart-kind">{kind}</div>,
}));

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
  vi.resetAllMocks();
});

const data: QuerySuccessResponse = {
  status: 'success',
  sql: '',
  columns: ['应用', '第一份（小时）', '第二份（小时）', '第二份减第一份（小时）'],
  rows: [['A', 2, 3, 1], ['B', 1, 0, -1]],
  source: 'first.xlsx、second.xlsx',
  message: '请核对口径。',
  chart_type: 'difference',
  chart: {
    kind: 'difference',
    available: ['difference', 'horizontalBar'],
    x_axis_name: '应用',
    categories: ['A', 'B'],
    series: [
      { name: '第一份（小时）', values: [2, 1] },
      { name: '第二份（小时）', values: [3, 0] },
    ],
    difference: { name: '第二份减第一份（小时）', values: [1, -1] },
    note: '按绝对变化展示前 2 项，完整结果见数据表。',
  },
};

describe('ResultCard chart semantics', () => {
  it('shows reset confirmation once without a query or duration explanation', () => {
    const reset = {...data, context_reset: true, message: '已重置上下文', columns: ['说明'], rows: [['已重置上下文']]};
    act(() => {
      root.render(<ResultCard originalQuestion="重置上下文" data={reset} confirmedSteps={[]} onOpenSql={() => {}} />);
    });
    expect(container.textContent).toBe('已重置上下文');
  });
  it('uses the recommended chart tab and switches to the requested semantic view', () => {
    act(() => {
      root.render(
        <ResultCard originalQuestion="比较" data={data} confirmedSteps={[]} onOpenSql={() => {}} />,
      );
    });
    const tabs = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
    expect(tabs.map((tab) => tab.textContent?.trim())).toEqual([
      '差值图',
      '横向柱状图',
      '数据表',
    ]);
    expect(container.querySelector('[data-testid="chart-kind"]')?.textContent).toBe('difference');
    expect(container.textContent).toContain('完整结果见数据表');

    const horizontal = tabs.find((tab) => tab.textContent?.includes('横向柱状图'));
    expect(horizontal).toBeDefined();
    act(() => horizontal!.click());
    expect(container.querySelector('[data-testid="chart-kind"]')?.textContent).toBe('horizontalBar');
  });

  it('shows a pie chart tab for composition results', () => {
    const composition: QuerySuccessResponse = {
      ...data,
      columns: ['商品类别', 'value'],
      rows: [
        ['食品', 320],
        ['家居', 120],
        ['文具', 100],
      ],
      chart_type: 'pie',
      chart: null,
    };
    act(() => {
      root.render(
        <ResultCard originalQuestion="各商品类别销售额构成" data={composition} confirmedSteps={[]} onOpenSql={() => {}} />,
      );
    });
    const tabs = Array.from(container.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
    expect(tabs.map((tab) => tab.textContent?.trim())).toEqual([
      '饼图',
      '柱状图',
      '横向柱状图',
      '数据表',
    ]);
    expect(container.querySelector('[data-testid="chart-kind"]')?.textContent).toBe('pie');
  });

  it('adds the current result and chart to the report draft', async () => {
    const onAddToReport = vi.fn();
    act(() => {
      root.render(
        <ResultCard
          originalQuestion="比较"
          data={data}
          confirmedSteps={[]}
          onOpenSql={() => {}}
          onAddToReport={onAddToReport}
        />,
      );
    });
    const add = Array.from(container.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent?.includes('加入报告'));
    expect(add).toBeDefined();
    await act(async () => add!.click());
    expect(onAddToReport).toHaveBeenCalledWith(expect.objectContaining({
      question: '比较',
      source: 'first.xlsx、second.xlsx',
      chart_type: 'difference',
      rows: data.rows,
    }));
    const added = Array.from(container.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent?.includes('已加入报告'));
    expect(added).toBeDefined();
    await act(async () => added!.click());
    expect(onAddToReport).toHaveBeenCalledTimes(2);
  });
});
