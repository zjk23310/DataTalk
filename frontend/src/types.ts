export type ColumnType = 'string' | 'number' | 'date';

export interface ColumnInfo {
  name: string;
  type: ColumnType;
}

export interface FileInfo {
  file_id: string;
  suggested_questions?: string[];
  filename: string;
  row_count: number;
  size_bytes?: number;
  columns: ColumnInfo[];
  warnings: string[];
  format?: 'csv' | 'xlsx';
  sheet?: string;
  sheets?: string[];
}

export interface Overview {
  file_id: string;
  summary: string;
  duplicate_count: number;
  fields: (ColumnInfo & {
    label_zh: string | null;
    role: 'identifier' | 'measure' | 'date' | 'dimension' | 'text';
    description: string;
    missing_count: number;
    missing_rate: number;
    distinct_count: number;
    min?: number | string;
    max?: number | string;
    mean?: number;
  })[];
}

export type ErrorCode =
  | 'OUT_OF_SCOPE'
  | 'NO_SUCH_FIELD'
  | 'UNSUPPORTED_FIELD'
  | 'NOT_ANALYZABLE'
  | 'NOT_SUPPORTED'
  | 'INVALID_ARGUMENT'
  | 'POLICY_DENIED'
  | 'TIMEOUT'
  | 'EXECUTION_ERROR'
  | 'RESOURCE_EXCEEDED'
  | 'DEPENDENCY_UNAVAILABLE';

export type QuestionMode = 'agent' | 'classic';

export interface AgentPlanStep {
  tool: string;
  arguments: Record<string, unknown>;
}

export interface AgentPlan {
  status: string;
  steps: AgentPlanStep[];
  confirmed?: Record<string, string>;
}

export interface ApiErrorResponse {
  status: 'error';
  code: ErrorCode | string;
  message: string;
  httpStatus?: number;
}

export interface ClarificationResponse {
  status: 'clarification_required';
  id: string;
  question: string;
  options: Record<string, string>;
  clarification_id: string;
  session_id?: string;
}

export type CellValue = string | number | boolean | null;

export type ChartKind = 'bar' | 'horizontalBar' | 'line' | 'difference';

export interface ChartSeriesData {
  name: string;
  values: (number | null)[];
}

export interface ChartResultHint {
  kind: ChartKind;
  available?: ChartKind[];
  x_axis_name?: string;
  categories: string[];
  series: ChartSeriesData[];
  difference?: ChartSeriesData;
  note?: string;
  sort_basis?: string;
  top_n?: number;
  total_rows?: number;
}

export interface QuerySuccessResponse {
  status: 'success';
  sql: string;
  columns: string[];
  rows: CellValue[][];
  source: string;
  message: string;
  clarifications?: Record<string, string>;
  generation_attempts?: number;
  filters?: string[];
  chart_type?: ChartKind | 'table' | null;
  chart?: ChartResultHint | null;
  summary?: string;
  context_reset?: boolean;
  analysis_action?: 'overview' | 'comparison' | 'contribution' | 'drilldown';
  chart_columns?: string[];
  chart_rows?: CellValue[][];
  session_id?: string;
  unit?: string;
  plan?: AgentPlan;
}

export type QuestionApiResponse =
  | ClarificationResponse
  | QuerySuccessResponse
  | ApiErrorResponse;

export interface ConfirmedStep {
  id: string;
  question: string;
  choiceKey: string;
  choiceLabel: string;
}

export type ChatItem =
  | {
      id: string;
      kind: 'user';
      text: string;
      timestamp: string;
    }
  | {
      id: string;
      kind: 'loading';
      mode: QuestionMode;
      question: string;
      startedAt: number;
      stepLabel: string;
    }
  | {
      id: string;
      kind: 'clarification';
      mode: QuestionMode;
      originalQuestion: string;
      clarificationId: string;
      sessionId?: string;
      ruleId: string;
      prompt: string;
      options: Record<string, string>;
      stepNumber: number;
      previousSteps: ConfirmedStep[];
      resolvedChoiceKey?: string;
      resolvedChoiceLabel?: string;
      submitting?: boolean;
      expiredOrCancelled?: boolean;
      timestamp: string;
    }
  | {
      id: string;
      kind: 'result';
      originalQuestion: string;
      data: QuerySuccessResponse;
      confirmedSteps: ConfirmedStep[];
      timestamp: string;
    }
  | {
      id: string;
      kind: 'error';
      originalQuestion: string;
      error: ApiErrorResponse;
      timestamp: string;
    };

export type ActiveTab = 'upload' | 'overview' | 'chat' | 'history';

export interface SqlDrawerPayload {
  question: string;
  sql: string;
  source: string;
  clarifications: Record<string, string>;
  filters: string[];
  rowCount: number;
  generationAttempts?: number;
}
