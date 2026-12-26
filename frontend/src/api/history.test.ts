import { afterEach, describe, expect, it, vi } from 'vitest';
import { askHistory, attachHistoryFile, createHistory, deleteHistory, getHistory, listHistory, removeHistoryFile } from './history';

afterEach(() => vi.unstubAllGlobals());
describe('history API', () => {
  it('associates a second CSV with the existing session', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ session_id: 's1', files: [{ filename: 'a.csv' }, { filename: 'b.csv' }] })));
    vi.stubGlobal('fetch', fetchMock);
    const result = await attachHistoryFile('s1', 'f2');
    expect(result.ok && result.data.files?.[1].filename).toBe('b.csv');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/s1/files');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ file_id: 'f2' });
  });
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
  it('deletes a session with DELETE', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'success' })));
    vi.stubGlobal('fetch', fetchMock);
    const result = await deleteHistory('s1');
    expect(result.ok).toBe(true);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/s1');
    expect(fetchMock.mock.calls[0][1].method).toBe('DELETE');
  });
  it('removes a secondary file from the session and returns the updated session', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      session_id: 's1',
      files: [{ file_id: 'f1' }],
      removed_file_id: 'f2',
      file_deleted: true,
    })));
    vi.stubGlobal('fetch', fetchMock);
    const result = await removeHistoryFile('s1', 'f2');
    expect(result.ok && result.data.files?.map((file) => file.file_id)).toEqual(['f1']);
    expect(result.ok && result.data.removed_file_id).toBe('f2');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sessions/s1/files/f2');
    expect(fetchMock.mock.calls[0][1].method).toBe('DELETE');
  });
});
