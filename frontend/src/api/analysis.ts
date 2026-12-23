import { malformedResponse, postJsonRequest, toApiError } from './client';
import type {
  AnalysisCommonResponse,
  AnalysisFilter,
  AnalysisOperation,
  ApiErrorResponse,
  ComparisonResponse,
  ContributionResponse,
  DrilldownResponse,
} from '../types';

const ANALYSIS_TIMEOUT_MS = 45_000;

export type AnalysisResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: ApiErrorResponse };

export interface DrilldownRequest {
  file_id: string;
  operation: AnalysisOperation;
  measure?: string | null;
  filters?: AnalysisFilter[];
  group_by: string[];
  month_field?: string | null;
}

export interface ComparisonRequest {
  file_id: string;
  operation: AnalysisOperation;
  measure?: string | null;
  filters?: AnalysisFilter[];
  date_field: string;
  month: string;
  comparison: 'mom' | 'yoy';
}

export interface ContributionRequest extends ComparisonRequest {
  operation: 'sum' | 'count';
  dimension: string;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isScalarOrNull(value: unknown): boolean {
  return value === null || typeof value === 'string' || typeof value === 'number';
}

function isCommonAnalysis(payload: Record<string, unknown>): payload is Record<string, unknown> & AnalysisCommonResponse {
  return (
    payload.status === 'success' &&
    typeof payload.session_id === 'string' &&
    typeof payload.file_id === 'string' &&
    typeof payload.source === 'string' &&
    isObject(payload.scope) &&
    typeof payload.scope.file_id === 'string' &&
    Array.isArray(payload.sql_statements) &&
    Array.isArray(payload.warnings)
  );
}

function isDrilldownPayload(payload: Record<string, unknown>): boolean {
  return (
    isCommonAnalysis(payload) &&
    Array.isArray(payload.scope.group_by) &&
    Array.isArray(payload.columns) &&
    payload.columns.every((column) => typeof column === 'string') &&
    Array.isArray(payload.rows) &&
    payload.rows.every((row) => Array.isArray(row)) &&
    typeof payload.sql === 'string' &&
    typeof payload.message === 'string' &&
    typeof payload.row_count === 'number' &&
    typeof payload.missing_count === 'number'
  );
}

function isPeriod(value: unknown): boolean {
  return (
    isObject(value) &&
    typeof value.start === 'string' &&
    typeof value.end === 'string' &&
    typeof value.row_count === 'number' &&
    typeof value.missing_count === 'number' &&
    isScalarOrNull(value.value)
  );
}

function isComparisonPayload(payload: Record<string, unknown>): boolean {
  return (
    isCommonAnalysis(payload) &&
    isPeriod(payload.baseline) &&
    isPeriod(payload.current) &&
    isScalarOrNull(payload.change) &&
    (payload.change_rate === null || typeof payload.change_rate === 'number')
  );
}

function isContributionPayload(payload: Record<string, unknown>): boolean {
  return (
    isComparisonPayload(payload) &&
    Array.isArray(payload.columns) &&
    payload.columns.every((column) => typeof column === 'string') &&
    Array.isArray(payload.rows) &&
    payload.rows.every((row) => Array.isArray(row))
  );
}

async function postAnalysis<T>(
  sessionId: string,
  action: 'drilldown' | 'comparison' | 'contribution',
  body: object,
  validate: (payload: Record<string, unknown>) => boolean,
): Promise<AnalysisResult<T>> {
  const result = await postJsonRequest(
    `/api/sessions/${encodeURIComponent(sessionId)}/analysis/${action}`,
    body,
    ANALYSIS_TIMEOUT_MS,
    '分析请求超时，请缩小分析范围或稍后重试。',
    '无法连接本地后端服务（127.0.0.1:8000），请确认 uvicorn 已启动。',
  );
  if (!result.ok) {
    return { ok: false, error: result.error };
  }
  const { payload, httpStatus } = result;
  if (payload.status === 'error') {
    return { ok: false, error: toApiError(payload, httpStatus, '分析请求失败，请稍后重试。') };
  }
  if (!validate(payload)) {
    return { ok: false, error: malformedResponse(httpStatus) };
  }
  return { ok: true, data: payload as unknown as T };
}

export function postSessionDrilldown(
  sessionId: string,
  body: DrilldownRequest,
): Promise<AnalysisResult<DrilldownResponse>> {
  return postAnalysis(sessionId, 'drilldown', body, isDrilldownPayload);
}

export function postSessionComparison(
  sessionId: string,
  body: ComparisonRequest,
): Promise<AnalysisResult<ComparisonResponse>> {
  return postAnalysis(sessionId, 'comparison', body, isComparisonPayload);
}

export function postSessionContribution(
  sessionId: string,
  body: ContributionRequest,
): Promise<AnalysisResult<ContributionResponse>> {
  return postAnalysis(sessionId, 'contribution', body, isContributionPayload);
}
