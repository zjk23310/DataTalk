import type { AgentPlan, AgentPlanStep, ColumnInfo } from '../types';

const AGENT_SALES_EXAMPLES = [
  '已完成订单的订单金额合计是多少？',
  '各商品类别的订单金额合计是多少？',
  '订单金额合计最高的前五个商品是什么？',
  '列出订单金额最高的前五条记录，展示订单编号、订单日期、订单金额',
  '已完成订单包含多少种商品？',
  '已完成订单有多少笔？',
];

const AGENT_TIME_EXAMPLES = [
  '各应用的使用时长是多少？',
  '浏览器每天的使用时长是多少？',
  '各应用的使用时长前五名',
  '列出开始时间最早的 5 条记录，展示应用、开始时间、结束时间',
  '每天的使用时长是多少？',
];

const AGENT_TOOL_LABELS: Record<string, string> = {
  filter: '筛选',
  calculate_duration: '计算时长',
  select: '选择字段',
  aggregate: '聚合',
  sort: '排序',
  limit: '限制数量',
};

const AGGREGATE_OPERATION_LABELS: Record<string, string> = {
  sum: '求和',
  avg: '平均值',
  count: '计数',
  max: '最大值',
  min: '最小值',
  distinct_count: '去重计数',
};

function textList(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : [];
}

function fieldList(fields: string[], max = 4): string {
  const shown = fields.slice(0, max).join('、');
  return fields.length > max ? `${shown} 等 ${fields.length} 个字段` : shown;
}

function formatStep(step: AgentPlanStep): string {
  const args = step.arguments ?? {};
  if (step.tool === 'select') {
    const fields = textList(args.fields);
    if (fields.length > 0) {
      return `选择字段（${fieldList(fields)}）`;
    }
  }
  if (step.tool === 'aggregate') {
    const measure = typeof args.measure === 'string' ? args.measure : '';
    const operation = typeof args.operation === 'string'
      ? AGGREGATE_OPERATION_LABELS[args.operation] ?? args.operation
      : '';
    const groups = textList(args.group_by);
    if (measure && operation) {
      return `聚合（${operation}「${measure}」${groups.length > 0 ? `，按 ${groups.join('、')}` : ''}）`;
    }
  }
  if (step.tool === 'sort') {
    const field = typeof args.field === 'string' ? args.field : '';
    const direction = args.direction === 'asc' ? '升序' : args.direction === 'desc' ? '降序' : '';
    if (field) {
      return `排序（${field}${direction ? ` ${direction}` : ''}）`;
    }
  }
  if (step.tool === 'limit') {
    const count = typeof args.count === 'number' ? args.count : null;
    if (count !== null) {
      return `限制数量（${count}）`;
    }
  }
  if (step.tool === 'calculate_duration') {
    const start = typeof args.start === 'string' ? args.start : '';
    const end = typeof args.end === 'string' ? args.end : '';
    if (start && end) {
      return `计算时长（${start} → ${end}）`;
    }
  }
  return AGENT_TOOL_LABELS[step.tool] ?? step.tool;
}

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
    .map(formatStep);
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
