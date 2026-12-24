// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Report, ReportItemInput } from '../api/reports';
import { createReport, deleteReport, getReport, listReports } from '../api/reports';
import { ReportView } from './ReportView';

vi.mock('../api/reports', () => ({
  listReports: vi.fn(),
  createReport: vi.fn(),
  getReport: vi.fn(),
  deleteReport: vi.fn(),
}));
vi.mock('./ChartPanel', () => ({ ChartPanel: () => <div data-testid="report-chart" /> }));

const item: ReportItemInput = {
  question: '按商品类别统计已完成订单的销售额',
  source: 'sample_sales.csv',
  summary: '筛选匹配 10 条记录，生成 3 行结果。',
  filters: ['订单状态 eq 已完成'],
  columns: ['商品类别', 'value'],
  rows: [['食品', 650]],
  chart_type: 'table',
  warnings: [],
};

const saved: Report = {
  report_id: 'r1',
  title: '测试报告',
  item_count: 1,
  items: [item],
  created_at: '2026-12-24T04:00:00Z',
  updated_at: '2026-12-24T04:00:00Z',
};

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  vi.mocked(listReports).mockResolvedValue({
    ok: true,
    data: { reports: [] },
  });
  vi.mocked(getReport).mockResolvedValue({ ok: true, data: saved });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  vi.resetAllMocks();
});

function setTitle(value: string) {
  const input = document.querySelector<HTMLInputElement>('#report-title')!;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
}

function buttonByText(label: string): HTMLButtonElement {
  const button = Array.from(container.querySelectorAll('button')).find((candidate) =>
    candidate.textContent?.includes(label),
  );
  expect(button, label).toBeDefined();
  return button!;
}

describe('ReportView', () => {
  it('saves the draft with the entered title and clears it', async () => {
    vi.mocked(createReport).mockResolvedValue({ ok: true, data: saved });
    const clear = vi.fn();
    await act(async () => {
      root.render(<ReportView draftItems={[item]} onClearDraft={clear} onRemoveDraftItem={() => {}} />);
    });
    act(() => setTitle('测试报告'));
    await act(async () => {
      buttonByText('保存报告').click();
    });
    expect(createReport).toHaveBeenCalledWith('测试报告', [item]);
    expect(clear).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain('测试报告');
  });

  it('opens a saved report and shows its source and rows', async () => {
    vi.mocked(listReports).mockResolvedValue({
      ok: true,
      data: {
        reports: [{
          report_id: 'r1',
          title: '测试报告',
          item_count: 1,
          created_at: saved.created_at,
          updated_at: saved.updated_at,
        }],
      },
    });
    await act(async () => {
      root.render(<ReportView draftItems={[]} onClearDraft={() => {}} onRemoveDraftItem={() => {}} />);
    });
    await act(async () => {
      buttonByText('打开报告').click();
    });
    expect(getReport).toHaveBeenCalledWith('r1');
    const content = container.textContent ?? '';
    expect(content).toContain('测试报告');
    expect(content).toContain('sample_sales.csv');
    expect(content).toContain('食品');
    expect(content).toContain('导出 HTML');
    const actionButtons = Array.from(container.querySelectorAll<HTMLButtonElement>('button'))
      .map((button) => button.textContent?.trim() ?? '');
    expect(actionButtons.indexOf('导出 PDF')).toBeGreaterThan(-1);
    expect(actionButtons.indexOf('导出 PDF')).toBeLessThan(actionButtons.indexOf('导出 HTML'));
  });

  it('confirms deletion inside the page instead of using a browser dialog', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
    vi.mocked(listReports).mockResolvedValue({
      ok: true,
      data: {
        reports: [{
          report_id: 'r1',
          title: '测试报告',
          item_count: 1,
          created_at: saved.created_at,
          updated_at: saved.updated_at,
        }],
      },
    });
    vi.mocked(deleteReport).mockResolvedValue({ ok: true, data: { status: 'deleted' } });
    await act(async () => {
      root.render(<ReportView draftItems={[]} onClearDraft={() => {}} onRemoveDraftItem={() => {}} />);
    });
    await act(async () => {
      buttonByText('删除').click();
    });
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(container.textContent).toContain('确认删除该报告？');
    await act(async () => {
      buttonByText('确认删除').click();
    });
    expect(deleteReport).toHaveBeenCalledWith('r1');
  });
});
