import { describe, expect, it } from 'vitest';
import type { ColumnInfo } from '../types';
import {
  createSessionId,
  extractPlanFilters,
  formatAgentPlanSteps,
  getAgentExampleQuestions,
} from './agent';

describe('agent utilities', () => {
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

  it('selects time examples for start/end or duration data and sales examples otherwise', () => {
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
  });

  it('creates a non-empty unique session id', () => {
    const first = createSessionId();
    const second = createSessionId();
    expect(first.length).toBeGreaterThan(0);
    expect(second.length).toBeGreaterThan(0);
    expect(first).not.toBe(second);
  });
});
