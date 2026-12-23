import { describe, expect, it } from 'vitest';
import type { HistorySession } from '../api/history';
import { historyToChat } from './history';

const session: HistorySession = {
  session_id: 's1', title: '测试', updated_at: '2026-01-01T00:00:00Z',
  file: { file_id: 'f1', filename: 'test.csv', row_count: 1, columns: [], warnings: [], available: true, message: '' },
  messages: [{ message_id: 'm1', question: '总数？', status: 'clarification_required', confirmed: {}, result: null, error: null,
    created_at: '2026-01-01T00:00:00Z', clarification: { id: 'unit', question: '单位？', options: { minutes: '分钟' }, clarification_id: 'token', expires_at: '2099-01-01T00:00:00Z' } }],
};
describe('history restoration', () => {
  it('restores the original question and actionable clarification', () => {
    const items = historyToChat(session);
    expect(items[0]).toMatchObject({ kind: 'user', text: '总数？', fileId: 'f1' });
    expect(items[1]).toMatchObject({ kind: 'clarification', sessionId: 's1', clarificationId: 'token', expiredOrCancelled: false, fileId: 'f1' });
  });
  it('maps restored messages to their own file_id for per-table display', () => {
    const multi: HistorySession = {
      ...session,
      messages: [
        { ...session.messages[0], message_id: 'm1', file_id: 'f2' },
        {
          message_id: 'm2', question: '第二张表总数？', status: 'success', file_id: null,
          confirmed: {}, error: null, created_at: '2026-01-01T00:01:00Z', clarification: null,
          result: { status: 'success', sql: 'SELECT 1', columns: ['value'], rows: [[1]], source: 'test.csv', message: '' },
        },
      ],
    };
    const items = historyToChat(multi);
    expect(items[0]).toMatchObject({ kind: 'user', fileId: 'f2' });
    expect(items[1]).toMatchObject({ kind: 'clarification', fileId: 'f2' });
    expect(items[2]).toMatchObject({ kind: 'user', fileId: 'f1' });
    expect(items[3]).toMatchObject({ kind: 'result', fileId: 'f1' });
  });
  it('disables a saved clarification if the file is missing or the token is expired', () => {
    expect(historyToChat({ ...session, file: { ...session.file, available: false } })[1]).toMatchObject({ expiredOrCancelled: true });
    const old = { ...session, messages: [{ ...session.messages[0], clarification: { ...session.messages[0].clarification!, expires_at: '2000-01-01T00:00:00Z' } }] };
    expect(historyToChat(old)[1]).toMatchObject({ expiredOrCancelled: true });
  });
});
