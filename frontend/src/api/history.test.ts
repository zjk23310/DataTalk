import { afterEach, describe, expect, it, vi } from 'vitest';
import { askHistory, createHistory, getHistory, listHistory } from './history';

afterEach(() => vi.unstubAllGlobals());
describe('history API', () => {
  it('creates a session and sends clarification choices without a client-side plan', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ session_id: 'session-1' })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'success', session_id: 'session-1' })));
    vi.stubGlobal('fetch', fetchMock);
    const created = await createHistory('file-1');
    expect(created.ok).toBe(true);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ file_id: 'file-1' });
    await askHistory('session-1', { clarification_id: 'token', choice: 'minutes' });
    expect(fetchMock.mock.calls[1][0]).toBe('/api/sessions/session-1/questions');
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ clarification_id: 'token', choice: 'minutes' });
  });
  it('loads session lists and surfaces missing file errors', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ sessions: [{ session_id: 's' }] })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ code: 'INVALID_ARGUMENT', message: '文件缺失' }), { status: 404 })));
    const list = await listHistory();
    expect(list.ok && list.data.sessions[0].session_id).toBe('s');
    const result = await getHistory('missing');
    expect(!result.ok && result.error.message).toBe('文件缺失');
  });
});
