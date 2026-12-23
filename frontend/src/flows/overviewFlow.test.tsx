// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from '../App';
import { OverviewView } from '../components/OverviewView';

vi.mock('../components/ChartPanel', () => ({ ChartPanel: () => null }));

const scores = {
  file_id: 'scores', filename: 'scores.csv', row_count: 2, warnings: [],
  columns: [{ name: 'exam_score', type: 'number' as const }],
  suggested_questions: ['exam_score的最大值是多少？'],
};
const overview = {
  file_id: 'scores', summary: '成绩有一项缺失。', duplicate_count: 0,
  fields: [{ ...scores.columns[0], label_zh: '考试成绩', role: 'measure',
    description: '可比较平均值。', min: 80, max: 80, mean: 80, distinct_count: 1,
    missing_count: 1, missing_rate: 0.5 }],
};
let container: HTMLDivElement;
let root: Root;
const response = (body: unknown) => new Response(JSON.stringify(body));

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
});

async function click(label: string) {
  const button = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes(label));
  expect(button, label).toBeDefined();
  await act(async () => { button!.click(); });
}

it('profiles an upload before creating a session and uses its suggestions in both modes', async () => {
  const fetchMock = vi.fn(async (path: string) => {
    if (path === '/api/files') return response(scores);
    if (path === '/api/files/overview') return response(overview);
    return response({ sessions: [] });
  });
  vi.stubGlobal('fetch', fetchMock);
  await act(async () => { root.render(<App />); });
  const input = container.querySelector('input[type=file]')!;
  Object.defineProperty(input, 'files', { value: [new File(['exam_score\n80'], scores.filename)] });
  await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); });
  // CSV 选中后先进入待上传面板：提示不支持选择工作表，且工作表输入置灰禁用
  expect(container.textContent).toContain('已选择 CSV 文件：scores.csv');
  expect(container.textContent).toContain('不支持选择工作表');
  const sheetInput = container.querySelector<HTMLInputElement>('.pending-sheet-panel input')!;
  expect(sheetInput.disabled).toBe(true);
  expect(sheetInput.placeholder).toContain('CSV 不支持选择工作表');
  await click('上传 CSV 文件');
  await click('查看完整数据概览');
  expect(container.textContent).toContain(overview.summary);
  expect(container.textContent).toContain('考试成绩');
  expect(container.textContent).toContain('50.0%');
  expect(fetchMock).toHaveBeenCalledWith('/api/files/overview', expect.objectContaining({
    method: 'POST', body: JSON.stringify({file_id: 'scores'}),
  }));
  await click('去提问分析');
  expect(container.textContent).toContain('查看数据概览和缺失值');
  expect(container.textContent).toContain(scores.suggested_questions[0]);
  await click('经典 SQL 问答');
  expect(container.textContent).toContain(scores.suggested_questions[0]);
  expect(container.textContent).not.toContain('销售额');
  expect(container.textContent).not.toContain('查看数据概览和缺失值');
  expect(fetchMock).not.toHaveBeenCalledWith('/api/sessions', expect.objectContaining({method: 'POST'}));
});

it('keeps fields available on errors and retries within the selected session', async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(new Response('{"message":"分析超时"}', {status: 408}))
    .mockResolvedValueOnce(response(overview));
  vi.stubGlobal('fetch', fetchMock);
  await act(async () => {
    root.render(<OverviewView currentFile={scores} sessionId="sid" onNavigate={() => {}} />);
  });
  expect(container.textContent).toContain('分析超时');
  expect(container.textContent).toContain('exam_score');
  await click('重新分析');
  expect(container.textContent).toContain(overview.summary);
  expect(fetchMock).toHaveBeenLastCalledWith('/api/sessions/sid/analysis/overview',
    expect.objectContaining({body: JSON.stringify({file_id: 'scores'})}));
});
