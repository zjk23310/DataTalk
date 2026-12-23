import type { ChatItem, ConfirmedStep } from '../types';
import type { HistorySession } from '../api/history';

export function historyToChat(session: HistorySession): ChatItem[] {
  return session.messages.flatMap((message): ChatItem[] => {
    const timestamp = new Date(message.created_at).toLocaleString('zh-CN');
    const fileId = typeof message.file_id === 'string' && message.file_id
      ? message.file_id
      : session.file.file_id;
    const confirmedSteps: ConfirmedStep[] = Object.entries(message.confirmed || {}).map(([id, choice]) => ({ id, question: id, choiceKey: choice, choiceLabel: choice }));
    const items: ChatItem[] = [{ id: `${message.message_id}-user`, kind: 'user', fileId, text: message.question, timestamp }];
    if (message.status === 'success' && message.result) {
      items.push({ id: `${message.message_id}-result`, kind: 'result', fileId, originalQuestion: message.question, data: message.result, confirmedSteps, timestamp });
    } else if (message.status === 'clarification_required' && message.clarification) {
      const c = message.clarification;
      items.push({ id: `${message.message_id}-clarification`, kind: 'clarification', mode: 'agent', fileId, originalQuestion: message.question, sessionId: session.session_id, clarificationId: c.clarification_id, ruleId: c.id, prompt: c.question, options: c.options, previousSteps: confirmedSteps, stepNumber: confirmedSteps.length + 1, expiredOrCancelled: !session.file.available || Date.parse(c.expires_at) <= Date.now(), timestamp });
    } else if (message.status === 'error') {
      items.push({ id: `${message.message_id}-error`, kind: 'error', fileId, originalQuestion: message.question, error: { status: 'error', code: message.error?.code || 'DEPENDENCY_UNAVAILABLE', message: message.error?.message || '分析未完成，请重新提问。' }, timestamp });
    }
    return items;
  });
}
