import type { AgentPlanStep, ApiErrorResponse, FileInfo, Overview, QuestionApiResponse, QuerySuccessResponse } from '../types';

export interface HistoryFile extends FileInfo { available: boolean; message: string }
export interface HistoryMessage {
  message_id: string;
  question: string;
  file_id?: string | null;
  status: 'pending' | 'clarification_required' | 'success' | 'error';
  clarification: { id: string; question: string; options: Record<string, string>; clarification_id: string; expires_at: string } | null;
  confirmed: Record<string, string>;
  result: QuerySuccessResponse | null;
  error: { code: string; message: string } | null;
  created_at: string;
}
export interface HistorySession {
  session_id: string;
  title: string;
  file: HistoryFile;
  files?: HistoryFile[];
  updated_at: string;
  messages: HistoryMessage[];
  file_count?: number;
  total_size_bytes?: number;
  max_files?: number;
  max_bytes?: number;
  files_available?: boolean;
  files_message?: string;
}
export interface HistoryFileRemoval extends HistorySession {
  removed_file_id: string;
  file_deleted: boolean;
}
export type HistorySummary = Omit<HistorySession, 'messages'> & { message_count: number; last_question: string | null };
type Result<T> = { ok: true; data: T } | { ok: false; error: ApiErrorResponse };

async function request<T>(path: string, method = 'GET', body?: object): Promise<Result<T>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45_000);
  try {
    const response = await fetch(path, { method, signal: controller.signal,
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) });
    const payload: unknown = await response.json();
    if (!response.ok) {
      const value = payload as { code?: string; message?: string };
      return { ok: false, error: { status: 'error', code: value.code || 'INVALID_ARGUMENT', message: value.message || '历史会话请求失败。', httpStatus: response.status } };
    }
    return { ok: true, data: payload as T };
  } catch (err) {
    const timeout = err instanceof DOMException && err.name === 'AbortError';
    return { ok: false, error: { status: 'error', code: timeout ? 'TIMEOUT' : 'DEPENDENCY_UNAVAILABLE', message: timeout ? '历史会话请求超时，请刷新后确认结果再重试。' : '无法读取历史会话，请检查后端连接。' } };
  } finally { clearTimeout(timer); }
}

export const listHistory = () => request<{ sessions: HistorySummary[] }>('/api/sessions');
export async function rerunPlan(session: string, message: string, file: string, steps: AgentPlanStep[]) {
  const result = await request<QuestionApiResponse>(
    `/api/sessions/${encodeURIComponent(session)}/messages/${encodeURIComponent(message)}/rerun`,
    'POST', { file_id: file, steps },
  );
  return result.ok ? result.data : result.error;
}
export const getOverview = (sessionId: string | null, fileId: string) => request<Overview>(
  sessionId ? `/api/sessions/${encodeURIComponent(sessionId)}/analysis/overview` : '/api/files/overview',
  'POST', { file_id: fileId },
);
export const getHistory = (id: string) => request<HistorySession>(`/api/sessions/${encodeURIComponent(id)}`);
export const createHistory = (fileId: string) => request<HistorySession>('/api/sessions', 'POST', { file_id: fileId });
export const attachHistoryFile = (id: string, fileId: string) => request<HistorySession>(`/api/sessions/${encodeURIComponent(id)}/files`, 'POST', { file_id: fileId });
export const removeHistoryFile = (id: string, fileId: string) =>
  request<HistoryFileRemoval>(`/api/sessions/${encodeURIComponent(id)}/files/${encodeURIComponent(fileId)}`, 'DELETE');
export const deleteHistory = (id: string) =>
  request<{ status: string; files_deleted?: string[] }>(`/api/sessions/${encodeURIComponent(id)}`, 'DELETE');
export async function askHistory(
  id: string,
  body: { question?: string; clarification_id?: string; choice?: string; file_id?: string; file_ids?: string[] },
): Promise<QuestionApiResponse> {
  const result = await request<QuestionApiResponse>(`/api/sessions/${encodeURIComponent(id)}/questions`, 'POST', body);
  return result.ok ? result.data : result.error;
}
