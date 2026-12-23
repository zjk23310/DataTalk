// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

vi.mock('../components/ChartPanel', () => ({ ChartPanel: () => null }));

const salesColumns = [
  { name: '订单编号', type: 'string' as const },
  { name: '订单日期', type: 'date' as const },
  { name: '商品类别', type: 'string' as const },
  { name: '订单金额', type: 'number' as const },
  { name: '订单状态', type: 'string' as const },
];

const csvFile = {
  file_id: 'csv-1',
  filename: 'sample_sales.csv',
  row_count: 12,
  size_bytes: 512,
  columns: salesColumns,
  warnings: [],
  format: 'csv',
  available: true,
  message: '',
  suggested_questions: ['订单金额合计是多少？'],
};

const xlsxFile = {
  file_id: 'xlsx-1',
  filename: 'sales.xlsx',
  row_count: 4,
  size_bytes: 1024,
  columns: salesColumns,
  warnings: [],
  format: 'xlsx',
  sheet: 'Summary',
  sheets: ['Data', 'Summary'],
  available: true,
  message: '',
  suggested_questions: ['订单金额合计是多少？'],
};

const overviewFor = (fileId: string) => ({
  file_id: fileId,
  summary: '',
  duplicate_count: 0,
  fields: [],
});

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

async function click(label: string) {
  const button = Array.from(container.querySelectorAll('button')).find((candidate) =>
    candidate.textContent?.includes(label),
  );
  expect(button, label).toBeDefined();
  await act(async () => {
    button!.click();
  });
}

function selectFile(input: HTMLInputElement, file: File) {
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  return act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

function setValue(element: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, value: string) {
  const prototype =
    element instanceof HTMLSelectElement
      ? HTMLSelectElement.prototype
      : element instanceof HTMLTextAreaElement
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(prototype, 'value')?.set;
  setter?.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
  element.dispatchEvent(new Event('change', { bubbles: true }));
}

async function waitUntil(check: () => boolean, tries = 30) {
  for (let i = 0; i < tries; i += 1) {
    if (check()) {
      return true;
    }
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
  return check();
}

const sheetOptions = () =>
  Array.from(
    container.querySelectorAll<HTMLOptionElement>('.pending-sheet-panel select option'),
  ).map((option) => option.value);

describe('Excel sheet upload flow', () => {
  it('loads xlsx sheet names into a dropdown, sends ?sheet=, keeps pending on error, and defaults when blank', async () => {
    let summaryUploads = 0;
    const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url === '/api/sessions') return jsonResponse({ sessions: [] });
      if (url === '/api/files/sheets') {
        return jsonResponse({ format: 'xlsx', sheets: ['Data', 'Summary'], default_sheet: 'Data' });
      }
      if (url === '/api/files?sheet=Summary') {
        summaryUploads += 1;
        if (summaryUploads === 1) {
          return jsonResponse(xlsxFile);
        }
        return jsonResponse(
          { status: 'error', code: 'INVALID_ARGUMENT', message: '工作表「Summary」不存在或不可见。' },
          400,
        );
      }
      if (url === '/api/files') {
        return jsonResponse({ ...xlsxFile, file_id: 'xlsx-2', sheet: 'Data' });
      }
      if (url === '/api/files/overview') {
        return jsonResponse(overviewFor('xlsx-1'));
      }
      return jsonResponse({ sessions: [] });
    });
    vi.stubGlobal('fetch', fetchMock);
    await act(async () => {
      root.render(<App />);
    });

    const fileInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(fileInput, new File(['xlsx'], 'sales.xlsx'));
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files')).toBe(false);
    expect(container.textContent).toContain('已选择 Excel 文件：sales.xlsx');
    expect(await waitUntil(() => sheetOptions().length > 1)).toBe(true);
    expect(sheetOptions()).toEqual(['', 'Data', 'Summary']);
    expect(container.querySelector('.pending-sheet-panel input')).toBeNull();

    const sheetSelect = container.querySelector<HTMLSelectElement>(
      '.pending-sheet-panel select[aria-label="工作表名称"]',
    )!;
    expect(sheetSelect.disabled).toBe(false);
    expect(sheetSelect.options[0].textContent).toContain('默认（首个可见工作表：Data）');
    act(() => setValue(sheetSelect, 'Summary'));
    expect(container.textContent).toContain('上传所选工作表');
    await click('上传所选工作表');

    const uploadCall = fetchMock.mock.calls.find(([url]) => url === '/api/files?sheet=Summary');
    expect(uploadCall?.[1]?.method).toBe('POST');
    expect(container.querySelector('.pending-sheet-panel')).toBeNull();
    expect(container.textContent).toContain('当前导入工作表：Summary');
    expect(container.textContent).toContain('工作簿可见工作表：Data、Summary');

    // 上传失败：保留待上传面板、展示后端错误且不覆盖当前有效文件
    const replaceInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(replaceInput, new File(['xlsx'], 'broken.xlsx'));
    expect(await waitUntil(() => sheetOptions().length > 1)).toBe(true);
    const secondSelect = container.querySelector<HTMLSelectElement>(
      '.pending-sheet-panel select[aria-label="工作表名称"]',
    )!;
    act(() => setValue(secondSelect, 'Summary'));
    await click('上传所选工作表');

    expect(container.textContent).toContain('工作表「Summary」不存在或不可见。');
    expect(container.textContent).toContain('已选择 Excel 文件：broken.xlsx');
    expect(container.textContent).toContain('当前导入工作表：Summary');
    expect(container.textContent).toContain('已载入文件：sales.xlsx');

    // 选择默认项：请求不带 sheet 查询参数
    act(() => setValue(secondSelect, ''));
    await click('上传（读取首个可见工作表）');
    const fileCalls = fetchMock.mock.calls.filter(([url]) => url === '/api/files');
    expect(fileCalls.length).toBeGreaterThan(0);
    expect(container.textContent).toContain('当前导入工作表：Data');
  });

  it('shows the sheet inspection error, disables confirm, and retries', async () => {
    let sheetCalls = 0;
    const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url === '/api/sessions') return jsonResponse({ sessions: [] });
      if (url === '/api/files/sheets') {
        sheetCalls += 1;
        if (sheetCalls === 1) {
          return jsonResponse(
            {
              status: 'error',
              code: 'INVALID_ARGUMENT',
              message: '无法读取 .xlsx 文件，请确认文件未损坏、未加密且为有效的 Excel 工作簿。',
            },
            400,
          );
        }
        return jsonResponse({ format: 'xlsx', sheets: ['Only'], default_sheet: 'Only' });
      }
      return jsonResponse({ sessions: [] });
    });
    vi.stubGlobal('fetch', fetchMock);
    await act(async () => {
      root.render(<App />);
    });
    const fileInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(fileInput, new File(['bad'], 'broken.xlsx'));
    expect(
      await waitUntil(() => container.querySelector('.sheet-inspect-error') !== null),
    ).toBe(true);
    expect(container.querySelector('.sheet-inspect-error')?.textContent).toContain('无法读取 .xlsx 文件');
    const confirmButton = container.querySelector<HTMLButtonElement>(
      '.pending-sheet-actions .btn-primary',
    )!;
    expect(confirmButton.disabled).toBe(true);
    expect(container.querySelector<HTMLSelectElement>('.pending-sheet-panel select')?.disabled).toBe(true);

    await click('重试读取');
    expect(await waitUntil(() => sheetOptions().length > 1)).toBe(true);
    expect(sheetOptions()).toEqual(['', 'Only']);
    expect(
      container.querySelector<HTMLButtonElement>('.pending-sheet-actions .btn-primary')?.disabled,
    ).toBe(false);
  });

  it('uses a xlsx sheet dropdown in chat attach, disables the input for CSV, and sends the selected sheet', async () => {
    let attachedFiles = [csvFile];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/sessions' && !init?.method) return jsonResponse({ sessions: [] });
      if (url === '/api/files') return jsonResponse(csvFile);
      if (url === '/api/files/sheets') {
        return jsonResponse({ format: 'xlsx', sheets: ['Data', 'Summary'], default_sheet: 'Data' });
      }
      if (url === '/api/files/overview') return jsonResponse(overviewFor('csv-1'));
      if (url === '/api/sessions' && init?.method === 'POST') {
        return jsonResponse({ session_id: 'sess-1', files: attachedFiles });
      }
      if (url === '/api/files?sheet=Summary') return jsonResponse(xlsxFile);
      if (url === '/api/sessions/sess-1/files' && init?.method === 'POST') {
        attachedFiles = [csvFile, xlsxFile];
        return jsonResponse({ session_id: 'sess-1', files: attachedFiles });
      }
      return jsonResponse({ sessions: [] });
    });
    vi.stubGlobal('fetch', fetchMock);
    await act(async () => {
      root.render(<App />);
    });
    const fileInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(fileInput, new File(['订单金额\n1'], 'sample_sales.csv'));
    await click('上传 CSV 文件');
    await click('开始对话分析');

    const attachCard = container.querySelector('.dataset-attach-card')!;
    const attachInput = attachCard.querySelector<HTMLInputElement>('input[type=file]')!;
    // 没有待添加文件时，不显示 Excel 工作表下拉/工作表输入区域
    expect(attachCard.querySelector('.dataset-attach-extra')).toBeNull();

    // 选中 CSV：出现待添加行并显示置灰的工作表输入与提示
    await selectFile(attachInput, new File(['订单金额\n2'], 'extra.csv'));
    const csvInput = attachCard.querySelector<HTMLInputElement>('.dataset-attach-extra input')!;
    expect(csvInput.disabled).toBe(true);
    expect(csvInput.placeholder).toContain('CSV 不支持选择工作表');
    expect(attachCard.textContent).toContain('CSV 不支持选择工作表');
    expect(attachCard.querySelector('.pending-attach-row')?.textContent).toContain('extra.csv');
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files/sheets')).toBe(false);
    await click('取消');
    expect(attachCard.querySelector('.pending-attach-row')).toBeNull();
    expect(attachCard.querySelector('.dataset-attach-extra')).toBeNull();

    // 选中 xlsx：读取可见工作表并渲染下拉列表
    await selectFile(attachInput, new File(['xlsx'], 'sales.xlsx'));
    const optionsLoaded = await waitUntil(
      () => attachCard.querySelectorAll('.dataset-attach-extra select option').length > 1,
    );
    expect(optionsLoaded).toBe(true);
    const sheetSelect = attachCard.querySelector<HTMLSelectElement>(
      '.dataset-attach-extra select[aria-label="工作表名称"]',
    )!;
    expect(sheetSelect.disabled).toBe(false);
    expect(Array.from(sheetSelect.options).map((option) => option.value)).toEqual(['', 'Data', 'Summary']);
    expect(attachCard.querySelector('.pending-attach-row')?.textContent).toContain('sales.xlsx');
    act(() => setValue(sheetSelect, 'Summary'));
    await click('确认添加');

    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files?sheet=Summary')).toBe(true);
    const attachCall = fetchMock.mock.calls.find(([url]) => url === '/api/sessions/sess-1/files');
    expect(attachCall).toBeDefined();
    expect(JSON.parse(String(attachCall?.[1]?.body))).toEqual({ file_id: 'xlsx-1' });

    const chips = Array.from(container.querySelectorAll('.dataset-file-chip')).map((chip) => chip.textContent ?? '');
    expect(chips[1]).toContain('sales.xlsx（Summary）');

    // 顶栏数据表名称改为下拉栏，可直接切换当前分析数据表
    const topSelect = container.querySelector<HTMLSelectElement>(
      '.chat-dataset-pill select[aria-label="切换当前数据表"]',
    )!;
    expect(topSelect.value).toBe('csv-1');
    expect(Array.from(topSelect.options).map((option) => option.textContent?.trim())).toEqual([
      'sample_sales.csv',
      'sales.xlsx（Summary）',
    ]);
    act(() => setValue(topSelect, 'xlsx-1'));
    expect(topSelect.value).toBe('xlsx-1');
    expect(container.querySelector('.chat-dataset-pill')?.textContent).toContain('4 行 / 5 列');
  });

  it('shows the CSV unsupported hint and disabled sheet input on the upload page', async () => {
    const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url === '/api/sessions') return jsonResponse({ sessions: [] });
      if (url === '/api/files') return jsonResponse(csvFile);
      return jsonResponse({ sessions: [] });
    });
    vi.stubGlobal('fetch', fetchMock);
    await act(async () => {
      root.render(<App />);
    });
    const fileInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(fileInput, new File(['订单金额\n1'], 'sample_sales.csv'));
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files')).toBe(false);
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files/sheets')).toBe(false);
    expect(container.textContent).toContain('已选择 CSV 文件：sample_sales.csv');
    expect(container.textContent).toContain('CSV 不支持选择工作表');
    const sheetInput = container.querySelector<HTMLInputElement>('.pending-sheet-panel input')!;
    expect(sheetInput.disabled).toBe(true);
    expect(sheetInput.getAttribute('aria-disabled')).toBe('true');
    expect(container.querySelector('.sheet-field-disabled')).not.toBeNull();

    await click('取消');
    expect(container.querySelector('.pending-sheet-panel')).toBeNull();
  });

  it('preserves sheet selections, deep analysis form values, and composer draft across tab switches', async () => {
    const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
      if (url === '/api/sessions') return jsonResponse({ sessions: [] });
      if (url === '/api/files') return jsonResponse(csvFile);
      if (url === '/api/files/sheets') {
        return jsonResponse({ format: 'xlsx', sheets: ['Data', 'Summary'], default_sheet: 'Data' });
      }
      if (url === '/api/files/overview') return jsonResponse(overviewFor('csv-1'));
      return jsonResponse({ sessions: [] });
    });
    vi.stubGlobal('fetch', fetchMock);
    await act(async () => {
      root.render(<App />);
    });
    const fileInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(fileInput, new File(['订单金额\n1'], 'sample_sales.csv'));
    await click('上传 CSV 文件');
    await click('开始对话分析');

    // 对话页：填写草稿、展开深度分析并填月份、选择一份待添加 CSV（工作表置灰）
    act(() => setValue(container.querySelector<HTMLTextAreaElement>('.composer-input')!, '草稿问题'));
    await click('展开面板');
    expect(container.querySelector('.deep-analysis-body')).not.toBeNull();
    act(() => setValue(container.querySelector<HTMLInputElement>('[aria-label="本期月份"]')!, '2026-02'));
    const attachInput = container.querySelector<HTMLInputElement>('.dataset-attach-card input[type=file]')!;
    await selectFile(attachInput, new File(['订单金额\n2'], 'extra.csv'));
    expect(container.querySelector('.pending-attach-row')).not.toBeNull();

    // 切到上传页再切回对话页：所有表单状态保留
    await click('上传数据');
    expect(container.querySelector<HTMLInputElement>('[aria-label="本期月份"]')!.closest('[hidden]')).not.toBeNull();
    await click('对话分析');
    expect(container.querySelector('.deep-analysis-body')).not.toBeNull();
    expect(container.querySelector<HTMLInputElement>('[aria-label="本期月份"]')!.value).toBe('2026-02');
    expect(container.querySelector<HTMLTextAreaElement>('.composer-input')!.value).toBe('草稿问题');
    expect(container.querySelector('.pending-attach-row')?.textContent).toContain('extra.csv');
    expect(
      container.querySelector<HTMLInputElement>('.dataset-attach-extra input')?.disabled,
    ).toBe(true);

    // 上传页待上传面板的工作表选择同样在切换后保留
    await click('上传数据');
    const uploadInput = container.querySelector<HTMLInputElement>('input[type=file]')!;
    await selectFile(uploadInput, new File(['xlsx'], 'sales.xlsx'));
    expect(await waitUntil(() => sheetOptions().length > 1)).toBe(true);
    const pendingSelect = container.querySelector<HTMLSelectElement>(
      '.pending-sheet-panel select[aria-label="工作表名称"]',
    )!;
    act(() => setValue(pendingSelect, 'Summary'));
    await click('数据概览');
    await click('上传数据');
    const restoredSelect = container.querySelector<HTMLSelectElement>(
      '.pending-sheet-panel select[aria-label="工作表名称"]',
    )!;
    expect(restoredSelect.value).toBe('Summary');
    expect(container.textContent).toContain('已选择 Excel 文件：sales.xlsx');
  });
});
