import { describe, expect, it } from 'vitest';
import {
  buildCsvContent,
  chartSpecFromHint,
  extractFiltersFromSql,
  formatCellValue,
  inferChartSpec,
  inferKpiSummary,
  tokenizeSqlLine,
} from './chartUtils';

describe('chartUtils', () => {
  it('recommends bar chart for categorical grouped rows', () => {
    const spec = inferChartSpec(
      ['商品类别', '销售额'],
      [
        ['食品', 650],
        ['家居', 532],
        ['文具', 250],
      ],
    );
    expect(spec).not.toBeNull();
    expect(spec?.recommended).toBe('bar');
    expect(spec?.categories).toEqual(['食品', '家居', '文具']);
    expect(spec?.series[0].values).toEqual([650, 532, 250]);
  });

  it('recommends a pie for composition queries with valid shares', () => {
    const spec = inferChartSpec(
      ['商品类别', 'value'],
      [
        ['食品', 320],
        ['家居', 120],
        ['文具', 100],
      ],
      'pie',
      true,
    );
    expect(spec?.recommended).toBe('pie');
    expect(spec?.available).toEqual(['pie', 'bar', 'horizontalBar']);
    expect(spec?.series[0].values).toEqual([320, 120, 100]);
  });

  it('recommends a pie for general two-column composition results', () => {
    const spec = inferChartSpec(
      ['商品类别', 'value'],
      [
        ['食品', 320],
        ['家居', 120],
        ['文具', 100],
      ],
      'pie',
    );
    expect(spec?.recommended).toBe('pie');
    expect(spec?.available).toEqual(['pie', 'bar', 'horizontalBar']);
  });

  it('does not recommend a pie for negative or missing values', () => {
    const negative = inferChartSpec(
      ['商品类别', 'value'],
      [['食品', 320], ['家居', -1]],
      'pie',
      true,
    );
    expect(negative?.recommended).not.toBe('pie');
    const missing = inferChartSpec(
      ['商品类别', 'value'],
      [['食品', 320], ['家居', null]],
      'pie',
      true,
    );
    expect(missing?.recommended).not.toBe('pie');
  });

  it('recommends line chart for ISO date or DuckDB DATE_TRUNC timestamps', () => {
    const spec = inferChartSpec(
      ['月份', '销售额'],
      [
        ['2026-01-01T00:00:00', 248],
        ['2026-02-01T00:00:00', 540],
        ['2026-03-01T00:00:00', 504],
      ],
    );
    expect(spec).not.toBeNull();
    expect(spec?.recommended).toBe('line');
    expect(spec?.categories).toEqual(['2026-01', '2026-02', '2026-03']);
  });

  it('supports high-precision string numbers in charts while preserving exact string display', () => {
    const bigDecimal = '1234567890123456.78';
    const spec = inferChartSpec(
      ['地区', '金额'],
      [
        ['华东', bigDecimal],
        ['华北', '98765.43'],
      ],
    );
    expect(spec).not.toBeNull();
    expect(formatCellValue(bigDecimal)).toBe(bigDecimal);
  });

  it('returns null chartSpec for single-row or empty results and detects KPI', () => {
    expect(inferChartSpec(['销售总额'], [[1432]])).toBeNull();
    expect(inferChartSpec(['商品类别', '销售额'], [])).toBeNull();
    expect(inferKpiSummary(['销售总额'], [[1432]])).toEqual({
      label: '销售总额',
      value: '1,432',
    });
  });

  it('extracts WHERE filter clauses cleanly including BETWEEN', () => {
    const sql = `SELECT SUM("订单金额") FROM "sales" WHERE "订单状态" = '已完成' AND "订单日期" BETWEEN '2026-01-01' AND '2026-03-31' GROUP BY "商品类别"`;
    expect(extractFiltersFromSql(sql)).toEqual([
      `"订单状态" = '已完成'`,
      `"订单日期" BETWEEN '2026-01-01' AND '2026-03-31'`,
    ]);
  });

  it('tokenizes SQL keywords, functions, identifiers, and strings', () => {
    const tokens = tokenizeSqlLine(`SELECT SUM("订单金额") FROM "sales" WHERE "订单状态" = '已完成'`);
    expect(tokens.some((t) => t.type === 'keyword' && t.text === 'SELECT')).toBe(true);
    expect(tokens.some((t) => t.type === 'function' && t.text === 'SUM')).toBe(true);
    expect(tokens.some((t) => t.type === 'string' && t.text === "'已完成'")).toBe(true);
  });

  it('escapes CSV values with UTF-8 BOM', () => {
    const csv = buildCsvContent(['名称', '备注'], [['咖啡豆', '含,逗号"引号"']]);
    expect(csv.startsWith('\uFEFF')).toBe(true);
    expect(csv).toContain('"含,逗号""引号"""');
  });

  it('combines multiple dimensions for agent value-shaped results', () => {
    const spec = inferChartSpec(
      ['duration_date', '应用', 'value'],
      [
        ['2026-01-01', '浏览器', 150],
        ['2026-01-01', '编辑器', 60],
        ['2026-01-02', '浏览器', 30],
      ],
      undefined,
      true,
    );
    expect(spec).not.toBeNull();
    expect(spec?.xAxisName).toBe('duration_date · 应用');
    expect(spec?.categories).toEqual([
      '2026-01-01 · 浏览器',
      '2026-01-01 · 编辑器',
      '2026-01-02 · 浏览器',
    ]);
    expect(spec?.recommended).toBe('bar');
    expect(spec?.series[0].values).toEqual([150, 60, 30]);
  });

  it('recommends a line chart for a single time dimension with value-shaped result', () => {
    const spec = inferChartSpec(
      ['duration_date', 'value'],
      [
        ['2026-01-01', 150],
        ['2026-01-02', 30],
      ],
      undefined,
      true,
    );
    expect(spec?.recommended).toBe('line');
    expect(spec?.categories).toEqual(['2026-01-01', '2026-01-02']);
    expect(spec?.series[0].name).toBe('value');
  });

  it('highlights agent SQL keywords and functions', () => {
    const tokens = tokenizeSqlLine(
      'WITH "filtered" AS (...) SELECT UNNEST(RANGE(0, 3)), EPOCH(x)',
    );
    expect(tokens.some((t) => t.type === 'keyword' && t.text === 'WITH')).toBe(true);
    expect(tokens.some((t) => t.type === 'function' && t.text === 'UNNEST')).toBe(true);
    expect(tokens.some((t) => t.type === 'function' && t.text === 'RANGE')).toBe(true);
    expect(tokens.some((t) => t.type === 'function' && t.text === 'EPOCH')).toBe(true);
  });

  it('recommends horizontal bars for many categories', () => {
    const rows = Array.from({ length: 12 }, (_, index) => [`分类名称-${index}`, index + 1]);
    const spec = inferChartSpec(['商品类别', '销售额'], rows);
    expect(spec?.recommended).toBe('horizontalBar');
    expect(spec?.available[0]).toBe('horizontalBar');
  });

  it('honors an explicit horizontal bar hint for file comparisons', () => {
    const spec = inferChartSpec(
      ['文件', '记录数'],
      [['第1份：first.xlsx', 2], ['第2份：second.xlsx', 2]],
      'horizontalBar',
    );
    expect(spec?.recommended).toBe('horizontalBar');
    expect(spec?.available[0]).toBe('horizontalBar');
  });

  it('keeps at most four numeric series and reports the cap', () => {
    const spec = inferChartSpec(
      ['分类', '一', '二', '三', '四', '五'],
      [['A', 1, 2, 3, 4, 5], ['B', 2, 3, 4, 5, 6]],
    );
    expect(spec?.series).toHaveLength(4);
    expect(spec?.note).toContain('前 4 个数值列');
  });

  it('uses backend comparison semantics for a difference chart', () => {
    const spec = chartSpecFromHint({
      kind: 'difference',
      available: ['difference', 'horizontalBar'],
      x_axis_name: '应用',
      categories: ['A', 'B'],
      series: [
        { name: '第一份（小时）', values: [2, 1] },
        { name: '第二份（小时）', values: [3, 0] },
      ],
      difference: { name: '第二份减第一份（小时）', values: [1, -1] },
      note: '按绝对变化展示前 2 项，完整结果见数据表。',
    });
    expect(spec?.recommended).toBe('difference');
    expect(spec?.available).toEqual(['difference', 'horizontalBar']);
    expect(spec?.difference?.values).toEqual([1, -1]);
    expect(spec?.note).toContain('完整结果见数据表');
  });
});
