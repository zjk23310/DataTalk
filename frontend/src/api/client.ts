import type { ApiErrorResponse, FileInfo, QuestionApiResponse } from '../types';

const DEFAULT_TIMEOUT_MS = 45_000;
const UPLOAD_TIMEOUT_MS = 180_000;

export interface UploadResult {
  ok: true;
  data: FileInfo;
}

export interface UploadFailure {
  ok: false;
  error: ApiErrorResponse;
}

async function parseJsonSafe(response: Response): Promise<Record<string, unknown> | null> {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    const parsed = JSON.parse(text);
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function toApiError(
  payload: Record<string, unknown> | null,
  httpStatus: number,
  fallbackMessage: string,
): ApiErrorResponse {
  if (payload && typeof payload.code === 'string' && typeof payload.message === 'string') {
    return {
      status: 'error',
      code: payload.code,
      message: payload.message,
      httpStatus,
    };
  }
  // FastAPI validation errors return {"detail": ...}
  if (payload && payload.detail) {
    return {
      status: 'error',
      code: httpStatus === 413 ? 'RESOURCE_EXCEEDED' : 'INVALID_ARGUMENT',
      message: typeof payload.detail === 'string' ? payload.detail : fallbackMessage,
      httpStatus,
    };
  }
  return {
    status: 'error',
    code:
      httpStatus === 408
        ? 'TIMEOUT'
        : httpStatus === 413
          ? 'RESOURCE_EXCEEDED'
          : httpStatus >= 500
            ? 'DEPENDENCY_UNAVAILABLE'
            : 'INVALID_ARGUMENT',
    message: fallbackMessage,
    httpStatus,
  };
}

function malformedResponse(httpStatus?: number): ApiErrorResponse {
  return {
    status: 'error',
    code: 'DEPENDENCY_UNAVAILABLE',
    message: '接口返回结构不完整，请核对后端服务状态。',
    httpStatus,
  };
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isClarificationPayload(payload: Record<string, unknown>, requireSession: boolean): boolean {
  if (
    typeof payload.clarification_id !== 'string' ||
    typeof payload.id !== 'string' ||
    typeof payload.question !== 'string' ||
    !isObject(payload.options) ||
    !Object.values(payload.options).every((value) => typeof value === 'string')
  ) {
    return false;
  }
  return !requireSession || typeof payload.session_id === 'string';
}

function isSuccessPayload(payload: Record<string, unknown>): boolean {
  return (
    Array.isArray(payload.columns) &&
    payload.columns.every((column) => typeof column === 'string') &&
    Array.isArray(payload.rows) &&
    payload.rows.every((row) => Array.isArray(row)) &&
    typeof payload.sql === 'string' &&
    typeof payload.source === 'string'
  );
}

function toErrorResponse(payload: Record<string, unknown>, httpStatus: number): ApiErrorResponse {
  return {
    status: 'error',
    code: typeof payload.code === 'string' ? payload.code : 'NOT_ANALYZABLE',
    message: typeof payload.message === 'string' ? payload.message : '无法完成该查询。',
    httpStatus,
  };
}

interface JsonPostSuccess {
  ok: true;
  payload: Record<string, unknown>;
  httpStatus: number;
}

interface JsonPostFailure {
  ok: false;
  error: ApiErrorResponse;
}

async function postJsonRequest(
  endpoint: string,
  body: object,
  timeoutMs: number,
  timeoutMessage: string,
  networkMessage: string,
): Promise<JsonPostSuccess | JsonPostFailure> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    const payload = await parseJsonSafe(response);

    if (!response.ok) {
      return {
        ok: false,
        error: toApiError(payload, response.status, '请求处理失败，请稍后重试。'),
      };
    }
    if (!payload) {
      return { ok: false, error: malformedResponse(response.status) };
    }
    return { ok: true, payload, httpStatus: response.status };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return {
        ok: false,
        error: {
          status: 'error',
          code: 'TIMEOUT',
          message: timeoutMessage,
        },
      };
    }
    return {
      ok: false,
      error: {
        status: 'error',
        code: 'DEPENDENCY_UNAVAILABLE',
        message: networkMessage,
      },
    };
  } finally {
    clearTimeout(timer);
  }
}

export async function uploadCsvFile(
  file: File,
  baseUrl = '',
): Promise<UploadResult | UploadFailure> {
  const formData = new FormData();
  formData.append('file', file);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), UPLOAD_TIMEOUT_MS);

  try {
    const response = await fetch(`${baseUrl}/api/files`, {
      method: 'POST',
      body: formData,
      signal: controller.signal,
    });
    const payload = await parseJsonSafe(response);
    if (!response.ok) {
      return {
        ok: false,
        error: toApiError(payload, response.status, '文件上传失败，请检查文件格式与大小。'),
      };
    }
    if (!payload || typeof payload.file_id !== 'string') {
      return {
        ok: false,
        error: {
          status: 'error',
          code: 'DEPENDENCY_UNAVAILABLE',
          message: '上传响应格式异常，请确认后端版本是否一致。',
          httpStatus: response.status,
        },
      };
    }
    return { ok: true, data: payload as unknown as FileInfo };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return {
        ok: false,
        error: {
          status: 'error',
          code: 'TIMEOUT',
          message: '文件上传超时，请检查文件体积或本地服务状态后重试。',
        },
      };
    }
    return {
      ok: false,
      error: {
        status: 'error',
        code: 'DEPENDENCY_UNAVAILABLE',
        message: '无法连接本地后端服务（127.0.0.1:8000），请先启动 FastAPI 服务。',
      },
    };
  } finally {
    clearTimeout(timer);
  }
}

export interface AskQuestionPayload {
  file_id: string;
  question?: string;
  clarification_id?: string;
  choice?: string;
}

export interface AgentQuestionPayload {
  file_id: string;
  session_id: string;
  question?: string;
  clarification_id?: string;
  choice?: string;
}

export async function postQuestion(
  body: AskQuestionPayload,
  baseUrl = '',
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<QuestionApiResponse> {
  const result = await postJsonRequest(
    `${baseUrl}/api/questions`,
    body,
    timeoutMs,
    '请求等待超时，请缩小查询范围或稍后重试。',
    '无法连接本地后端服务（127.0.0.1:8000），请确认 uvicorn 已启动。',
  );
  if (!result.ok) {
    return result.error;
  }

  const { payload, httpStatus } = result;
  if (typeof payload.status !== 'string') {
    return malformedResponse(httpStatus);
  }
  if (payload.status === 'error') {
    return toErrorResponse(payload, httpStatus);
  }
  if (payload.status === 'clarification_required') {
    return isClarificationPayload(payload, false)
      ? (payload as unknown as QuestionApiResponse)
      : malformedResponse(httpStatus);
  }
  if (payload.status === 'success') {
    if (!isSuccessPayload(payload)) {
      return malformedResponse(httpStatus);
    }
    if (typeof payload.message !== 'string') {
      payload.message = '';
    }
    return payload as unknown as QuestionApiResponse;
  }
  return malformedResponse(httpStatus);
}

export async function postAgentQuestion(
  body: AgentQuestionPayload,
  baseUrl = '',
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<QuestionApiResponse> {
  const result = await postJsonRequest(
    `${baseUrl}/api/agent/questions`,
    body,
    timeoutMs,
    '请求等待超时，请缩小分析范围或稍后重试。',
    '无法连接本地后端服务（127.0.0.1:8000），请确认 uvicorn 已启动。',
  );
  if (!result.ok) {
    return result.error;
  }

  const { payload, httpStatus } = result;
  if (typeof payload.status !== 'string') {
    return malformedResponse(httpStatus);
  }
  if (payload.status === 'error') {
    return toErrorResponse(payload, httpStatus);
  }
  if (payload.status === 'clarification_required') {
    return isClarificationPayload(payload, true)
      ? (payload as unknown as QuestionApiResponse)
      : malformedResponse(httpStatus);
  }
  if (payload.status === 'success') {
    if (!isSuccessPayload(payload) || typeof payload.session_id !== 'string') {
      return malformedResponse(httpStatus);
    }
    if (typeof payload.message !== 'string') {
      payload.message = '';
    }
    return payload as unknown as QuestionApiResponse;
  }
  return malformedResponse(httpStatus);
}
