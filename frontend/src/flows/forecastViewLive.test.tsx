// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ForecastView } from '../components/ForecastView';

// Both variables must point to a synthetic file on an isolated local server.
const vars = (import.meta as ImportMeta & { env: Record<string, string | undefined> }).env;
const base = vars.VITE_DATATALK_TEST_BASE_URL;
const fileId = vars.VITE_DATATALK_TEST_FILE_ID;
vi.mock('../components/ChartPanel', () => ({ ChartPanel: () => <div>折线图</div> }));

let root: Root | undefined;
let container: HTMLDivElement | undefined;
afterEach(() => {
  if (root) act(() => root?.unmount());
  container?.remove();
  root = undefined; container = undefined;
  vi.unstubAllGlobals();
});

describe.skipIf(!base || !fileId)('forecast form with a live local backend', () => {
  it('submits confirmed UI choices and renders actual monthly and forecast values', async () => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    const originalFetch = globalThis.fetch;
    // jsdom AbortSignal belongs to a different realm from Node fetch. Timeout
    // behavior is exercised separately; this adapter tests the live request.
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
      originalFetch(typeof input === 'string' && input.startsWith('/') ? `${base}${input}` : input,
        { ...init, signal: undefined }));
    container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
    const node = container;
    const info = { file_id: fileId!, filename: 'forecast-test.csv', row_count: 8, warnings: [], columns: [
      { name: 'date', type: 'date' as const }, { name: 'amount', type: 'number' as const },
    ] };
    act(() => root!.render(<ForecastView currentFile={info} requiresUpload={false} onUpload={() => {}} />));
    const select = (label: string, value: string) => {
      const element = node.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
      act(() => { element.value = value; element.dispatchEvent(new Event('change', { bubbles: true })); });
    };
    select('日期列', 'date'); select('数值列', 'amount'); select('统计口径', 'sum');
    select('预测方法', 'naive'); select('预测月数', '2');
    for (const checkbox of node.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')) act(() => checkbox.click());
    await act(async () => { node.querySelector<HTMLButtonElement>('button[type="submit"]')!.click(); });
    for (let i = 0; i < 100 && !node.textContent?.includes('预测结果'); i += 1) {
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
    }
    expect(node.textContent).toContain('预测结果');
    expect(node.textContent).toContain('2024-09');
    expect(node.textContent).toContain('回测误差');
    const tables = [...node.querySelectorAll('table')];
    expect(tables[0].textContent).toContain('2024-08');
    expect(tables[1].textContent).toContain('2024-0924');
    expect(tables[1].textContent).toContain('2024-1024');
    expect(tables[2].textContent).toContain('朴素法3');
  });
});
