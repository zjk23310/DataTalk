import type {
  ApiErrorResponse,
  CellValue,
  ChartKind,
  ChartResultHint,
} from '../types';
import { toApiError } from './client';

export interface ReportItemInput {
  question: string;
  source: string;
  sheet?: string | null;
  summary?: string;
  filters?: string[];
  columns: string[];
  rows: CellValue[][];
  chart_type?: ChartKind | 'table' | null;
  chart?: ChartResultHint | null;
  warnings?: string[];
  sql?: string;
}

export interface ReportSummary {
  report_id: string;
  title: string;
  item_count: number;
  created_at: string;
  updated_at: string;
}

export interface Report extends Omit<ReportSummary, 'item_count'> {
  item_count: number;
  items: ReportItemInput[];
}

type Result<T> = { ok: true; data: T } | { ok: false; error: ApiErrorResponse };

async function request<T>(path: string, method = 'GET', body?: object): Promise<Result<T>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45_000);
  try {
    const response = await fetch(path, {
      method,
      signal: controller.signal,
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
    });
    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = null;
      }
    }
    if (!response.ok) {
      return {
        ok: false,
        error: toApiError(
          payload && typeof payload === 'object' ? payload as Record<string, unknown> : null,
          response.status,
          '报告请求失败，请稍后重试。',
        ),
      };
    }
    return { ok: true, data: payload as T };
  } catch (err) {
    const timeout = err instanceof DOMException && err.name === 'AbortError';
    return {
      ok: false,
      error: {
        status: 'error',
        code: timeout ? 'TIMEOUT' : 'DEPENDENCY_UNAVAILABLE',
        message: timeout ? '报告请求超时，请刷新后重试。' : '无法连接报告服务，请检查后端连接。',
      },
    };
  } finally {
    clearTimeout(timer);
  }
}

export const listReports = async () => {
  const result = await request<{ reports?: ReportSummary[] }>('/api/reports');
  if (!result.ok) {
    return result;
  }
  const reports = Array.isArray(result.data?.reports) ? result.data.reports : [];
  return { ok: true as const, data: { reports } };
};
export const getReport = (id: string) => request<Report>(`/api/reports/${encodeURIComponent(id)}`);
export const createReport = (title: string, items: ReportItemInput[]) =>
  request<Report>('/api/reports', 'POST', { title, items });
export const deleteReport = (id: string) =>
  request<{ status: string }>(`/api/reports/${encodeURIComponent(id)}`, 'DELETE');
