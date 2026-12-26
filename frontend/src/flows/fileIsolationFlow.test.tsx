// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

vi.mock('../components/ChartPanel', () => ({ ChartPanel: () => null }));

const fileAColumns = [
  { name: '商品类别', type: 'string' as const },
  { name: '订单金额', type: 'number' as const },
];

const fileA = {
  file_id: 'file-a',
  filename: 'sales-a.csv',
  row_count: 12,
  size_bytes: 512,
  columns: fileAColumns,
  warnings: [],
  format: 'csv',
  suggested_questions: ['文件A推荐问题'],
  available: true,
  message: '',
};

const fileB = {
  file_id: 'file-b',
  filename: 'sales-b.xlsx',
  row_count: 3,
  size_bytes: 1024,
  columns: fileAColumns,
  warnings: [],
  format: 'xlsx',
  sheet: 'Summary',
  sheets: ['Data', 'Summary'],
  suggested_questions: ['文件B推荐问题'],
  available: true,
  message: '',
};

const successA = {
  status: 'success',
  message_id: 'm1',
  context: { file_id: 'file-a' },
  plan: { status: 'ready', steps: [
    { tool: 'aggregate', arguments: { measure: '订单金额', operation: 'sum', measure_kind: 'other', group_by: ['商品类别'] } },
  ] },
  sql: 'SELECT category_a',
  columns: ['商品类别', 'value'],
  rows: [['食品', 650], ['家居', 532]],
  source: 'sales-a.csv',
  message: '',
  session_id: 'sess-1',
};

const successB = {
  status: 'success',
  sql: 'SELECT category_b',
  columns: ['商品类别', 'value'],
  rows: [['文具', 250], ['家居', 100]],
  source: 'sales-b.xlsx',
  message: '',
  session_id: 'sess-1',
};

const sessionDetail = {
  session_id: 'sess-1',
  title: 'sales-a.csv',
  file: fileA,
  files: [fileA, fileB],
  updated_at: '2026-12-23T10:03:00+00:00',
  messages: [
    {
      message_id: 'm1',
      question: '文件A的问题',
      file_id: 'file-a',
      status: 'success',
      clarification: null,
      confirmed: {},
      result: successA,
      error: null,
      created_at: '2026-12-23T10:01:00+00:00',
    },
    {
      message_id: 'm2',
      question: '文件B的问题',
      file_id: 'file-b',
      status: 'success',
      clarification: null,
      confirmed: {},
      result: successB,
      error: null,
      created_at: '2026-12-23T10:02:00+00:00',
    },
    {
      message_id: 'm3',
      question: '文件B待澄清问题',
      file_id: 'file-b',
      status: 'clarification_required',
      clarification: {
        id: 'order_status',
        question: '统计时应包含哪些订单？',
        options: { completed: '仅已完成订单', all: '全部订单' },
        clarification_id: 'tok-b',
        expires_at: '2099-01-01T00:00:00+00:00',
      },
      confirmed: {},
      result: null,
      error: null,
      created_at: '2026-12-23T10:03:00+00:00',
    },
  ],
};

const sessionSummary = {
  session_id: 'sess-1',
  title: 'sales-a.csv',
  file: fileA,
  files: [fileA, fileB],
  updated_at: '2026-12-23T10:03:00+00:00',
  message_count: 3,
  last_question: '文件B待澄清问题',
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

function setSelectValue(select: HTMLSelectElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')?.set;
  setter?.call(select, value);
  select.dispatchEvent(new Event('change', { bubbles: true }));
}

function setTextareaValue(textarea: HTMLTextAreaElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
  setter?.call(textarea, value);
  textarea.dispatchEvent(new Event('input', { bubbles: true }));
}

function topSelect(): HTMLSelectElement {
  return container.querySelector<HTMLSelectElement>(
    '.chat-dataset-pill select[aria-label="切换当前数据表"]',
  )!;
}

function chatText(): string {
  return container.querySelector('.chat-layout')?.textContent ?? '';
}

async function openSession() {
  let deleted = false;
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/sessions' && (!init?.method || init.method === 'GET')) {
      return jsonResponse({ sessions: deleted ? [] : [sessionSummary] });
    }
    if (url === '/api/sessions/sess-1' && init?.method === 'DELETE') {
      deleted = true;
      return jsonResponse({ status: 'success', files_deleted: ['file-a', 'file-b'] });
    }
    if (url === '/api/sessions/sess-1' && (!init?.method || init.method === 'GET')) {
      return jsonResponse(sessionDetail);
    }
    if (url === '/api/sessions/sess-1/analysis/overview') {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      return jsonResponse({
        file_id: body.file_id ?? 'file-a',
        summary: '概览',
        duplicate_count: 0,
        fields: [],
      });
    }
    if (url === '/api/sessions/sess-1/messages/m1/rerun') {
      return jsonResponse({ ...successA, message_id: 'm4', rows: [['食品', 325]],
        plan: { status: 'ready', steps: JSON.parse(String(init?.body)).steps } });
    }
    if (url === '/api/sessions/sess-1/questions' && init?.method === 'POST') {
      return jsonResponse(successA);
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

describe('per-file chat timeline isolation (frontend only)', () => {
  const click = async (text: string) => {
    const btn = Array.from(container.querySelectorAll<HTMLButtonElement>('.plan-editor button'))
      .find(b => b.textContent === text)!;
    await act(async () => btn.click());
  };

  it('keeps invalid edits in the form and resubmits only to the rerun endpoint', async () => {
    const fetchMock = await openSession();
    await click('调整分析条件');
    const measure = container.querySelector<HTMLSelectElement>('.plan-editor select')!;
    act(() => setSelectValue(measure, '商品类别'));
    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'INVALID_ARGUMENT', message: '求和需要数值字段' }, 400));
    await click('重新计算');
    expect(container.querySelector('.plan-editor [role="alert"]')?.textContent).toContain('求和需要数值字段');
    expect(measure.value).toBe('商品类别');
    expect(chatText()).not.toContain('调整分析条件并重新计算');
    act(() => setSelectValue(measure, '订单金额'));
    await click('重新计算');
    expect(container.querySelector('.plan-editor form')).toBeNull();
    expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/rerun'))).toHaveLength(2);
    expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/questions'))).toBe(false);
    expect(container.querySelectorAll('.plan-editor')).toHaveLength(2);
  });

  it('edits a restored plan on its own table and appends a separate answer', async () => {
    const fetchMock = await openSession();
    await click('调整分析条件');
    const operation = container.querySelector<HTMLOptionElement>('.plan-editor option[value="avg"]')!.closest('select')!;
    act(() => setSelectValue(operation, 'avg'));
    await click('添加排序');
    await click('限制行数');
    await click('重新计算');
    const call = fetchMock.mock.calls.find(([path]) => path === '/api/sessions/sess-1/messages/m1/rerun');
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      file_id: 'file-a', steps: [
        { tool: 'aggregate', arguments: { measure: '订单金额', operation: 'avg', measure_kind: 'other', group_by: ['商品类别'] } },
        { tool: 'sort', arguments: { field: 'value', direction: 'desc' } },
        { tool: 'limit', arguments: { count: 10 } },
      ],
    });
    expect(chatText()).toContain('650');
    expect(chatText()).toContain('325');
    expect(container.querySelectorAll('.plan-editor')).toHaveLength(2);
    await act(async () => setSelectValue(topSelect(), 'file-b'));
    expect(chatText()).not.toContain('325');
  });

  it('clears deleted files without sending a new overview request for them', async () => {
    const fetchMock = await openSession();
    await act(async () => setSelectValue(topSelect(), 'file-b'));
    const click = async (selector: string, label: string) => {
      const button = Array.from(container.querySelectorAll<HTMLButtonElement>(selector))
        .find((el) => el.textContent?.trim() === label);
      expect(button).toBeDefined();
      await act(async () => button!.click());
    };
    await click('.mobile-tab', '历史会话');
    await click('.history-actions button', '删除');
    await click('.history-actions button', '确认删除');
    expect(fetchMock.mock.calls.some(([url, init]) =>
      url === '/api/sessions/sess-1' && init?.method === 'DELETE',
    )).toBe(true);
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/files/overview')).toBe(false);
    expect(container.querySelector('.chat-layout')).toBeNull();
    expect(container.textContent).not.toContain('sales-a.csv');
    expect(container.textContent).not.toContain('sales-b.xlsx');
  });

  it('hides keyboard shortcuts on phones but keeps them on desktop', async () => {
    let mobile = true;
    let resize = () => {};
    vi.stubGlobal('matchMedia', () => ({
      get matches() { return mobile; },
      addEventListener: (_event: string, handler: () => void) => { resize = handler; },
      removeEventListener: vi.fn(),
    }));
    await openSession();
    const field = container.querySelector<HTMLTextAreaElement>('.composer-input')!;
    expect(field.placeholder).not.toContain('Enter');
    expect(field.placeholder).toContain('问题');
    mobile = false;
    act(() => resize());
    expect(field.placeholder).toContain('Shift+Enter');
  });

  it('shows only the selected table timeline and keeps pending clarifications per table', async () => {
    await openSession();

    expect(topSelect().value).toBe('file-a');
    expect(Array.from(topSelect().options).map((option) => option.textContent?.trim())).toEqual([
      'sales-a.csv',
      'sales-b.xlsx（Summary）',
    ]);
    expect(chatText()).toContain('文件A的问题');
    expect(chatText()).not.toContain('文件B的问题');
    expect(chatText()).not.toContain('文件B待澄清问题');
    expect(container.querySelector('.clarification-card')).toBeNull();
    expect(container.querySelector('.composer-lock-hint')).toBeNull();
    expect(container.querySelector<HTMLTextAreaElement>('.composer-input')?.disabled).toBe(false);

    // 切到第二张表：只显示第二张表的记录和待澄清卡片，并锁定该表输入
    act(() => setSelectValue(topSelect(), 'file-b'));
    expect(topSelect().value).toBe('file-b');
    expect(chatText()).toContain('文件B的问题');
    expect(chatText()).toContain('文件B待澄清问题');
    expect(chatText()).not.toContain('文件A的问题');
    expect(container.querySelector('.clarification-card')).not.toBeNull();
    expect(container.querySelector('.clarification-card')?.textContent).toContain('统计时应包含哪些订单？');
    expect(container.querySelector('.composer-lock-hint')).not.toBeNull();
    expect(container.querySelector<HTMLTextAreaElement>('.composer-input')?.disabled).toBe(true);

    // 切回第一张表：第一张表不受第二张表待澄清锁定影响
    act(() => setSelectValue(topSelect(), 'file-a'));
    expect(chatText()).toContain('文件A的问题');
    expect(chatText()).not.toContain('文件B的问题');
    expect(container.querySelector('.clarification-card')).toBeNull();
    expect(container.querySelector('.composer-lock-hint')).toBeNull();
    expect(container.querySelector<HTMLTextAreaElement>('.composer-input')?.disabled).toBe(false);
  });

  it('attaches live answers to the selected table only', async () => {
    const fetchMock = await openSession();

    act(() => setTextareaValue(
      container.querySelector<HTMLTextAreaElement>('.composer-input')!,
      '文件A追问',
    ));
    await act(async () => {
      container.querySelector<HTMLButtonElement>('.composer-send')!.click();
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const askCall = fetchMock.mock.calls.find(([url]) => url === '/api/sessions/sess-1/questions');
    expect(askCall).toBeDefined();
    expect(JSON.parse(String(askCall?.[1]?.body))).toMatchObject({
      question: '文件A追问',
      file_id: 'file-a',
    });
    expect(chatText()).toContain('文件A追问');
    expect(chatText()).not.toContain('文件B的问题');

    act(() => setSelectValue(topSelect(), 'file-b'));
    expect(chatText()).not.toContain('文件A追问');
    expect(chatText()).toContain('文件B的问题');
    act(() => setSelectValue(topSelect(), 'file-a'));
    expect(chatText()).toContain('文件A追问');
  });
});
