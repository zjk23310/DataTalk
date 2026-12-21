// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ForecastView } from './ForecastView';
import { postMonthlyForecast } from '../api/client';
import { forecastResult } from '../test/forecastFixture';

vi.mock('../api/client', () => ({ postMonthlyForecast: vi.fn() }));
vi.mock('./ChartPanel', () => ({ ChartPanel: () => <div>历史与预测折线图</div> }));
const file = { file_id: 'file-1', filename: 'test.csv', row_count: 16, warnings: [], columns: [
  { name: '日期', type: 'date' as const }, { name: '金额', type: 'number' as const }, { name: '类别', type: 'string' as const },
] };
let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement('div'); document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount()); container.remove(); vi.resetAllMocks();
});

function select(label: string, value: string) {
  const control = container.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  act(() => { control.value = value; control.dispatchEvent(new Event('change', { bubbles: true })); });
}
function check(index: number) {
  const checkbox = container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')[index];
  act(() => checkbox.click());
}
function fillForm() {
  select('日期列', '日期'); select('数值列', '金额'); select('统计口径', 'sum');
  select('预测方法', 'naive'); select('预测月数', '2');
  check(0); check(1); check(2);
}

describe('ForecastView', () => {
  it('requires every explicit confirmation and renders returned forecasts and backtests', async () => {
    vi.mocked(postMonthlyForecast).mockResolvedValue(forecastResult());
    act(() => root.render(<ForecastView currentFile={file} requiresUpload={false} onUpload={() => {}} />));
    const submit = () => container.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    expect(submit().disabled).toBe(true);
    fillForm();
    expect(submit().disabled).toBe(false);
    await act(async () => { submit().click(); });
    expect(postMonthlyForecast).toHaveBeenCalledWith({
      file_id: 'file-1', date_field: '日期', value_field: '金额', aggregation: 'sum', periods: 2, method: 'naive',
      confirmed: { complete_months: true, consistent_units: true, all_rows: true },
    });
    expect(container.textContent).toContain('历史月度数据');
    expect(container.textContent).toContain('2024-09');
    expect(container.textContent).toContain('回测误差');
    expect(container.textContent).toContain('历史与预测折线图');
    expect(container.textContent).toContain('结果不会保存到历史会话');
    select('预测月数', '3');
    expect(container.textContent).not.toContain('预测结果');
  });
  it('shows actionable backend errors and does not fabricate results', async () => {
    vi.mocked(postMonthlyForecast).mockResolvedValue({ status: 'error', code: 'INVALID_ARGUMENT', message: '月份不连续' });
    act(() => root.render(<ForecastView currentFile={file} requiresUpload={false} onUpload={() => {}} />));
    fillForm();
    await act(async () => { container.querySelector<HTMLButtonElement>('button[type="submit"]')!.click(); });
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('月份不连续');
    expect(container.textContent).not.toContain('预测结果');
  });
  it('does not allow submission without each confirmation', () => {
    act(() => root.render(<ForecastView currentFile={file} requiresUpload={false} onUpload={() => {}} />));
    fillForm();
    for (let i = 0; i < 3; i += 1) {
      check(i);
      expect(container.querySelector<HTMLButtonElement>('button[type="submit"]')!.disabled).toBe(true);
      check(i);
    }
    expect(postMonthlyForecast).not.toHaveBeenCalled();
  });
  it('shows a clear warning when required field types are absent', () => {
    const invalidFile = { ...file, columns: [{ name: '类别', type: 'string' as const }] };
    act(() => root.render(<ForecastView currentFile={invalidFile} requiresUpload={false} onUpload={() => {}} />));
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('日期列');
    expect(container.querySelector<HTMLButtonElement>('button[type="submit"]')!.disabled).toBe(true);
  });
  it('asks for re-upload when there is no active current file', () => {
    const onUpload = vi.fn();
    act(() => root.render(<ForecastView currentFile={file} requiresUpload onUpload={onUpload} />));
    expect(container.textContent).toContain('重新上传');
    act(() => container.querySelector<HTMLButtonElement>('button')!.click());
    expect(onUpload).toHaveBeenCalledOnce();
    expect(postMonthlyForecast).not.toHaveBeenCalled();
  });
});
