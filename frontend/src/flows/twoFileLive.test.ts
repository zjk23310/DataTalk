import { afterEach, describe, expect, it, vi } from 'vitest';
import { uploadCsvFile } from '../api/client';
import { askHistory, attachHistoryFile, createHistory, getHistory } from '../api/history';

// Opt in only against an isolated local backend, never against user history.
const base = (import.meta as ImportMeta & { env: Record<string, string | undefined> }).env.VITE_DATATALK_TEST_BASE_URL;
afterEach(() => vi.unstubAllGlobals());

describe.skipIf(!base)('two CSV live API flow', () => {
  it('uploads, associates, confirms and restores two independent sums', async () => {
    const originalFetch = globalThis.fetch;
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
      originalFetch(typeof input === 'string' && input.startsWith('/') ? `${base}${input}` : input, init));
    const a = await uploadCsvFile(new File(['category,amount\nA,10\nB,20\n'], 'first.csv'));
    const b = await uploadCsvFile(new File(['category,amount\nA,100\nB,50\n'], 'second.csv'));
    expect(a.ok && b.ok).toBe(true);
    if (!a.ok || !b.ok) throw new Error('upload failed');
    const session = await createHistory(a.data.file_id);
    if (!session.ok) throw new Error(session.error.message);
    const id = session.data.session_id;
    const attached = await attachHistoryFile(id, b.data.file_id);
    expect(attached.ok && attached.data.files?.length).toBe(2);
    const question = await askHistory(id, { question: '比较这两张 CSV 的 amount 合计' });
    expect(question.status).toBe('clarification_required');
    if (question.status !== 'clarification_required') throw new Error('missing clarification');
    const choice = Object.entries(question.options).find(([, label]) => label.includes('amount'))?.[0];
    expect(choice).toBeDefined();
    const result = await askHistory(id, { clarification_id: question.clarification_id, choice });
    expect(result.status).toBe('success');
    if (result.status !== 'success') throw new Error('comparison failed');
    expect(result.rows).toEqual([['第1份：first.csv', 30], ['第2份：second.csv', 150]]);
    const restored = await getHistory(id);
    expect(restored.ok && restored.data.messages[0].result?.rows).toEqual(result.rows);
  });
});
