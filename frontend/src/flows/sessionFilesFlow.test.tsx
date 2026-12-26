// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

vi.mock('../components/ChartPanel', () => ({ ChartPanel: () => null }));

const columns = [
  { name: '商品类别', type: 'string' as const },
  { name: '订单金额', type: 'number' as const },
];
const primaryFile = {
  file_id: 'file-a',
  filename: 'sales-a.csv',
  row_count: 12,
  size_bytes: 1024,
  columns,
  warnings: [],
  format: 'csv',
  suggested_questions: ['文件A推荐问题'],
  available: true,
  message: '',
};
const secondaryFile = {
  file_id: 'file-b',
  filename: 'sales-b.xlsx',
  row_count: 3,
  size_bytes: 1536,
  columns,
  warnings: [],
  format: 'xlsx',
  sheet: 'Summary',
  sheets: ['Data', 'Summary'],
  suggested_questions: ['文件B推荐问题'],
  available: true,
  message: '',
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

function detail(files: typeof primaryFile[]) {
  return {
    session_id: 'sess-1',
    title: files[0]?.filename ?? '会话',
    file: files[0],
    files,
    updated_at: '2026-12-27T01:00:00+00:00',
    messages: [],
    file_count: files.length,
    total_size_bytes: files.reduce((total, file) => total + (file.size_bytes ?? 0), 0),
    max_files: 20,
    max_bytes: 100 * 1024 * 1024,
  };
}

async function renderSession(
  initialFiles: typeof primaryFile[],
  removeResponse?: (fileId: string) => Response,
) {
  let files = [...initialFiles];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/sessions' && (!init?.method || init.method === 'GET')) {
      return jsonResponse({
        sessions: files.length ? [{ ...detail(files), message_count: 0, last_question: null }] : [],
      });
    }
    if (url === '/api/sessions/sess-1' && (!init?.method || init.method === 'GET')) {
      return jsonResponse(detail(files));
    }
    if (url === '/api/sessions/sess-1/analysis/overview') {
      return jsonResponse({ file_id: 'file-a', summary: '', duplicate_count: 0, fields: [] });
    }
    if (url.startsWith('/api/sessions/sess-1/files/') && init?.method === 'DELETE') {
      const fileId = decodeURIComponent(url.split('/').pop() ?? '');
      if (removeResponse) return removeResponse(fileId);
      files = files.filter((file) => file.file_id !== fileId);
      return jsonResponse({
        ...detail(files),
        removed_file_id: fileId,
        file_deleted: true,
      });
    }
    return jsonResponse({ sessions: [] });
  });
  vi.stubGlobal('fetch', fetchMock);

  await act(async () => {
    root.render(<App />);
  });
  const historyNav = Array.from(container.querySelectorAll('button')).find((button) =>
    button.textContent?.includes('历史会话'),
  )!;
  await act(async () => {
    historyNav.click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  const openButton = Array.from(container.querySelectorAll('button')).find((button) =>
    button.textContent?.includes('打开会话'),
  )!;
  await act(async () => {
    openButton.click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(container.querySelector('.chat-layout')).not.toBeNull();
  return fetchMock;
}

function topSelect(): HTMLSelectElement {
  return container.querySelector<HTMLSelectElement>(
    '.chat-dataset-pill select[aria-label="切换当前数据表"]',
  )!;
}

function setSelectValue(select: HTMLSelectElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
  setter?.call(select, value);
  select.dispatchEvent(new Event('change', { bubbles: true }));
}

async function waitUntil(check: () => boolean, tries = 30) {
  for (let i = 0; i < tries; i += 1) {
    if (check()) return true;
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
  return check();
}

describe('session multi-file management', () => {
  it('shows table count and session usage, then removes a secondary table', async () => {
    const fetchMock = await renderSession([primaryFile, secondaryFile]);
    const quota = container.querySelector('.dataset-quota')!;
    expect(quota.textContent).toContain('会话容量 2.5 KB / 100 MB');
    expect(quota.textContent).toContain('剩余 99.998 MB');
    expect(quota.textContent).toContain('数据表数 2 / 20');
    expect(quota.textContent).toContain('还可添加 18 个');
    expect(quota.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow')).toBe('0');
    expect(container.querySelector('button[aria-label="移除 sales-a.csv"]')).toBeNull();
    expect(container.querySelector('button[aria-label="移除 sales-b.xlsx（Summary）"]')).not.toBeNull();

    act(() => setSelectValue(topSelect(), 'file-b'));
    expect(topSelect().value).toBe('file-b');

    const removeButton = container.querySelector<HTMLButtonElement>(
      'button[aria-label="移除 sales-b.xlsx（Summary）"]',
    )!;
    await act(async () => {
      removeButton.click();
    });
    expect(await waitUntil(() => container.querySelectorAll('.dataset-file-item').length === 1)).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/sessions/sess-1/files/file-b',
      expect.objectContaining({ method: 'DELETE' }),
    );
    expect(topSelect().value).toBe('file-a');
    expect(topSelect().value).not.toBe('file-b');
    expect(container.querySelector('.dataset-quota')?.textContent).toContain('数据表数 1 / 20');
    expect(container.querySelector('.dataset-quota')?.textContent).toContain('会话容量 1 KB / 100 MB');
    expect(container.querySelector('.dataset-attach-card')?.textContent).not.toContain('sales-b.xlsx');
  });

  it('shows a server error and keeps the list when removal fails', async () => {
    await renderSession([primaryFile, secondaryFile], () =>
      jsonResponse({ code: 'INVALID_ARGUMENT', message: '文件移除失败，请稍后重试。' }, 409),
    );
    const removeButton = container.querySelector<HTMLButtonElement>(
      'button[aria-label="移除 sales-b.xlsx（Summary）"]',
    )!;
    await act(async () => {
      removeButton.click();
    });
    expect(await waitUntil(() =>
      Boolean(container.querySelector('.dataset-attach-card .banner-danger')?.textContent?.includes('文件移除失败')),
    )).toBe(true);
    expect(container.querySelectorAll('.dataset-file-item')).toHaveLength(2);
  });

  it('warns and disables adding when the data-table count reaches 20', async () => {
    const files = Array.from({ length: 20 }, (_, index) => ({
      ...primaryFile,
      file_id: `file-${index}`,
      filename: `table-${index}.csv`,
      row_count: index + 1,
    }));
    await renderSession(files);
    const quota = container.querySelector('.dataset-quota')!;
    expect(quota.textContent).toContain('数据表数 20 / 20');
    expect(quota.textContent).toContain('还可添加 0 个');
    expect(quota.textContent).toContain('已达到 20 个数据表上限');
    const addButton = Array.from(container.querySelectorAll<HTMLButtonElement>('.dataset-attach-actions button'))
      .find((button) => button.textContent?.includes('添加数据表'))!;
    expect(addButton.disabled).toBe(true);
    expect(container.querySelectorAll('.dataset-file-remove')).toHaveLength(19);
  });

  it('warns and disables adding when the session capacity reaches 100 MB', async () => {
    const half = { ...primaryFile, size_bytes: 50 * 1024 * 1024 };
    const second = { ...secondaryFile, size_bytes: 50 * 1024 * 1024 };
    await renderSession([half, second]);
    const quota = container.querySelector('.dataset-quota')!;
    expect(quota.textContent).toContain('会话容量 100 MB / 100 MB');
    expect(quota.textContent).toContain('剩余 0 B');
    expect(quota.textContent).toContain('会话容量已满（100 MB）');
    expect(quota.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow')).toBe('100');
    const addButton = Array.from(container.querySelectorAll<HTMLButtonElement>('.dataset-attach-actions button'))
      .find((button) => button.textContent?.includes('添加数据表'))!;
    expect(addButton.disabled).toBe(true);
  });
});
