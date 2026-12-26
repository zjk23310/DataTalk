import { describe, expect, it } from 'vitest';
import type { ColumnInfo } from '../types';
import {
  answerSummary,
  createSessionId,
  extractPlanFilters,
  formatAgentPlanSteps,
  getAgentExampleQuestions,
} from './agent';

describe('agent utilities', () => {
  it('shows the formula and every named metric including zero, null and precise decimals', () => {
    const base = { status: 'success' as const, source: 'items.csv', message: '', sql: '' };
    const product = { status: 'ready', steps: [{
      tool: 'sum_product', arguments: { left: 'Qty', right: 'Price', group_by: ['区域'] },
    }] };
    expect(formatAgentPlanSteps(product)).toEqual(['逐行相乘后求和（Qty × Price，按 区域 分组）']);
    expect(answerSummary({ ...base, plan: product, columns: ['区域', 'Qty × Price 合计'],
      rows: [['东', 0.00001]] }, null)).toContain('「Qty × Price 合计」为 0.00001');
    const multi = { status: 'ready', steps: [{
      tool: 'multi_aggregate', arguments: { metrics: [
        { measure: '客户', operation: 'distinct_count' }, { measure: '金额', operation: 'sum' },
      ] },
    }] };
    expect(formatAgentPlanSteps(multi)).toEqual(['多指标汇总（「客户」去重计数、「金额」求和）']);
    expect(answerSummary({ ...base, plan: multi, columns: ['客户 非空去重数', '金额 合计'],
      rows: [[0, null]] }, null)).toBe('「客户 非空去重数」0，「金额 合计」没有可用值。');
  });

  it('formats agent plan tools with fields, operations, sorting and limit details', () => {
    expect(
      formatAgentPlanSteps({
        status: 'ready',
        steps: [
          { tool: 'filter', arguments: { field: '订单状态', operator: 'eq', value: '已完成' } },
          { tool: 'calculate_duration', arguments: { start: '开始时间', end: '结束时间' } },
          { tool: 'select', arguments: { fields: ['日期', '温度'] } },
          { tool: 'aggregate', arguments: {
            measure: '学号', operation: 'distinct_count', group_by: [],
          } },
          { tool: 'sort', arguments: { field: 'value', direction: 'desc' } },
          { tool: 'limit', arguments: { count: 10 } },
        ],
      }),
    ).toEqual([
      '筛选',
      '计算时长（开始时间 → 结束时间）',
      '选择字段（日期、温度）',
      '聚合（去重计数「学号」）',
      '排序（value 降序）',
      '限制数量（10）',
    ]);
    expect(formatAgentPlanSteps(undefined)).toEqual([]);
  });

  it('builds readable filters from agent plan steps', () => {
    expect(
      extractPlanFilters({
        status: 'ready',
        steps: [
          {
            tool: 'filter',
            arguments: { field: '订单状态', operator: 'eq', value: '已完成' },
          },
          {
            tool: 'filter',
            arguments: { field: '订单金额', operator: 'gte', value: 100 },
          },
          {
            tool: 'aggregate',
            arguments: { measure: '订单金额', operation: 'sum' },
          },
        ],
      }),
    ).toEqual(['"订单状态" = \'已完成\'', '"订单金额" >= 100']);
  });

  it('uses only available columns if server recommendations are missing', () => {
    const timeColumns: ColumnInfo[] = [
      { name: '应用', type: 'string' },
      { name: '开始时间', type: 'string' },
      { name: '结束时间', type: 'string' },
    ];
    expect(getAgentExampleQuestions(timeColumns)[0]).toContain('使用时长');

    const existingDurationColumns: ColumnInfo[] = [
      { name: '应用', type: 'string' },
      { name: '使用时长', type: 'number' },
    ];
    expect(getAgentExampleQuestions(existingDurationColumns)[0]).toContain('使用时长');

    const salesColumns: ColumnInfo[] = [
      { name: '订单状态', type: 'string' },
      { name: '订单金额', type: 'number' },
    ];
    expect(getAgentExampleQuestions(salesColumns)[0]).toContain('订单金额');
    expect(getAgentExampleQuestions([{name: '学号', type: 'number'}])).toEqual(['学号有多少个不同的非空值？']);
  });

  it('describes returned groups without mistaking the first row for a maximum', () => {
    const result = {
      status: 'success' as const, source: 'marks.csv', message: '', sql: '',
      columns: ['科目', 'value'], rows: [['语文', 0], ['数学', 90]],
      plan: {status: 'ready', steps: [{tool: 'aggregate', arguments: {
        measure: '成绩', operation: 'avg', group_by: ['科目'],
      }}]},
    };
    expect(answerSummary(result, null)).toBe('按科目分组，返回 2 组。以语文为例，「成绩」的平均值为 0。');
    expect(answerSummary({...result, rows: [['语文', null]]}, null)).toContain('没有可用的统计值');
    expect(answerSummary({...result, summary: '已有概览'}, null)).toBe('已有概览');
    expect(answerSummary({...result, rows: []}, null)).toBe('');
  });

  it('creates a non-empty unique session id', () => {
    const first = createSessionId();
    const second = createSessionId();
    expect(first.length).toBeGreaterThan(0);
    expect(second.length).toBeGreaterThan(0);
    expect(first).not.toBe(second);
  });
});
