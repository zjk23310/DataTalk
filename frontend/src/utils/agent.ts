import type { AgentPlan, ColumnInfo } from '../types';

const AGENT_SALES_EXAMPLES = [
  '已完成订单的订单金额合计是多少？',
  '各商品类别的订单金额合计是多少？',
  '订单金额合计最高的前五个商品是什么？',
  '已完成订单有多少笔？',
];

const AGENT_TIME_EXAMPLES = [
  '各应用的使用时长是多少？',
  '浏览器每天的使用时长是多少？',
  '各应用的使用时长前五名',
  '每天的使用时长是多少？',
];

const AGENT_TOOL_LABELS: Record<string, string> = {
  filter: '筛选',
  calculate_duration: '计算时长',
  aggregate: '聚合',
  sort: '排序',
  limit: '限制数量',
};

const FILTER_OPERATOR_SQL: Record<string, string> = {
  eq: '=',
  ne: '<>',
  gt: '>',
  gte: '>=',
  lt: '<',
  lte: '<=',
};

export function createSessionId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `session-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function formatAgentPlanSteps(plan?: AgentPlan | null): string[] {
  if (!plan || !Array.isArray(plan.steps)) {
    return [];
  }
  return plan.steps
    .filter((step) => step && typeof step.tool === 'string')
    .map((step) => AGENT_TOOL_LABELS[step.tool] ?? step.tool);
}

function quoteIdentifier(name: string): string {
  return `"${name.replace(/"/g, '""')}"`;
}

function quoteValue(value: unknown): string {
  if (value === null || value === undefined) {
    return 'NULL';
  }
  if (typeof value === 'string') {
    return `'${value.replace(/'/g, "''")}'`;
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return String(value);
  }
  return `'${String(value).replace(/'/g, "''")}'`;
}

export function extractPlanFilters(plan?: AgentPlan | null): string[] {
  if (!plan || !Array.isArray(plan.steps)) {
    return [];
  }
  const filters: string[] = [];
  for (const step of plan.steps) {
    if (!step || step.tool !== 'filter' || !step.arguments || typeof step.arguments !== 'object') {
      continue;
    }
    const { field, operator, value } = step.arguments as {
      field?: unknown;
      operator?: unknown;
      value?: unknown;
    };
    if (typeof field !== 'string' || typeof operator !== 'string') {
      continue;
    }
    const symbol = FILTER_OPERATOR_SQL[operator] ?? operator;
    filters.push(`${quoteIdentifier(field)} ${symbol} ${quoteValue(value)}`);
  }
  return filters;
}

export function getAgentExampleQuestions(columns: ColumnInfo[]): string[] {
  const names = columns.map((column) => column.name);
  const hasStart = names.some((name) => /(开始|起始|start)/i.test(name));
  const hasEnd = names.some((name) => /(结束|终止|end)/i.test(name));
  const hasDuration = names.some((name) => /(时长|用时|耗时|duration|time_spent)/i.test(name));
  if ((hasStart && hasEnd) || hasDuration) {
    return [...AGENT_TIME_EXAMPLES];
  }
  return [...AGENT_SALES_EXAMPLES];
}
