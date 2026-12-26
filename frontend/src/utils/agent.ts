import type { AgentPlan, AgentPlanStep, ColumnInfo, QuerySuccessResponse } from '../types';
import { formatCellValue } from './chartUtils';

const AGENT_TOOL_LABELS: Record<string, string> = {
  filter: '筛选',
  calculate_duration: '计算时长',
  select: '选择字段',
  aggregate: '聚合',
  sum_product: '逐行相乘后求和',
  multi_aggregate: '多指标汇总',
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

/** Summarize only observed output. A limited or unsorted first row is not necessarily the leader. */
export function answerSummary(data: QuerySuccessResponse, unit: string | null): string {
  if (data.summary) return data.summary;
  if (!data.rows.length) return '';
  const steps = data.plan?.steps ?? [];
  const aggregate = steps.find(step => step.tool === 'aggregate')?.arguments;
  const [first] = data.rows;
  const size = data.rows.length;
  if (steps.some(step => step.tool === 'multi_aggregate')) {
    return data.columns.map((label, i) =>
      `「${label}」${first[i] == null ? '没有可用值' : String(first[i])}`
    ).join('，') + '。';
  }
  if (steps.some(step => step.tool === 'sum_product')) {
    const i = data.columns.length - 1;
    const scope = i === 1 ? `按「${data.columns[0]}」分组，返回 ${size} 组。以「${first[0] ?? '空值'}」为例，` : '';
    return scope + `「${data.columns[i]}」${first[i] == null ? '没有可用值' : '为 ' + first[i]}。`;
  }
  if (aggregate) {
    const operation = String(aggregate.operation);
    const groups = textList(aggregate.group_by);
    const measure = aggregate.measure === 'duration_seconds' ? '时长' : String(aggregate.measure);
    const label = operation === 'count' ? '非空记录数'
      : operation === 'distinct_count' ? '不同非空值数量'
      : operation === 'sum' ? '合计' : AGGREGATE_OPERATION_LABELS[operation];
    if (label && first.length === groups.length + 1) {
      const value = first[groups.length];
      const scope = groups.length
        ? `按${groups.join('、')}分组，返回 ${size} 组。以${first.slice(0, -1).map(v => v == null ? '空值' : formatCellValue(v)).join('、')}为例，`
        : '';
      return scope + (value == null ? `「${measure}」没有可用的统计值。`
        : `「${measure}」的${label}为 ${formatCellValue(value)}${unit ?? ''}。`);
    }
  }
  if (steps.some(step => step.tool === 'select')) {
    const sort = steps.find(step => step.tool === 'sort')?.arguments;
    const order = sort ? `，按「${sort.field}」${sort.direction === 'asc' ? '升序' : '降序'}排列` : '';
    return `返回 ${size} 条明细${order}，展示${fieldList(data.columns)}。`;
  }
  if (size === 1 && first.length === 1 && first[0] != null) {
    return `「${data.columns[0]}」的查询结果为 ${formatCellValue(first[0])}。`;
  }
  return '';
}

function formatStep(step: AgentPlanStep): string {
  const args = step.arguments ?? {};
  if (step.tool === 'derive') {
    if ('field' in args) {
      const parts: Record<string, string> = {
        year: '年份', month: '年月', weekday: '星期（周一为 1）', weekday_type: '周一至周五或周末', hour: '小时',
      };
      const source = args.field === 'duration_date' ? '时长归属日期' : args.field;
      return `${args.name} = 从「${source}」提取${parts[String(args.operator)]}`;
    }
    const signs: Record<string, string> = { add: '+', subtract: '−', multiply: '×', divide: '÷' };
    const note = args.operator === 'divide' ? '（除数为零时留空）' : '';
    return `${args.name} = ${args.left} ${signs[String(args.operator)]} ${args.right}${note}`;
  }
  if (step.tool === 'sum_product') {
    const groups = textList(args.group_by);
    return `逐行相乘后求和（${args.left} × ${args.right}${groups.length ? '，按 ' + groups[0] + ' 分组' : ''}）`;
  }
  if (step.tool === 'multi_aggregate' && Array.isArray(args.metrics)) {
    const metrics = args.metrics.map(m => `「${m.measure}」${AGGREGATE_OPERATION_LABELS[m.operation] ?? m.operation}`);
    return `多指标汇总（${metrics.join('、')}）`;
  }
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

// Older uploads may not carry server-generated suggestions.
export function getAgentExampleQuestions(columns: ColumnInfo[]): string[] {
  const number = columns.find(c => c.type === 'number' && !/编号|编码|学号|id$/i.test(c.name));
  if (number) return [`${number.name}的最大值是多少？`, `${number.name}的最小值是多少？`];
  const names = columns.map(c => c.name);
  if (['应用', '开始时间', '结束时间'].every(name => names.includes(name))) {
    return ['各应用的使用时长是多少？'];
  }
  return names.length ? [`${names[0]}有多少个不同的非空值？`] : ['这张表有多少条记录？'];
}
