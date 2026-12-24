import { describe, expect, it } from 'vitest';
import type { Report } from '../api/reports';
import { buildReportHtml } from './reportExport';

const report: Report = {
  report_id: 'r1',
  title: '销售 <报告>',
  item_count: 1,
  created_at: '2026-12-24T04:00:00Z',
  updated_at: '2026-12-24T04:00:00Z',
  items: [{
    question: '按月统计已完成订单销售额',
    source: 'sample_sales.csv',
    summary: '筛选匹配 10 条记录，生成 4 行结果。',
    filters: ['订单状态 eq 已完成'],
    columns: ['订单日期', 'value'],
    rows: [['2026-01-01', 248]],
    chart_type: 'line',
    warnings: ['仅展示前若干项'],
  }],
};

describe('reportExport', () => {
  it('builds a self-contained HTML report with data and chart image', () => {
    const html = buildReportHtml(report, { 0: 'data:image/png;base64,AAAA' });
    expect(html).toContain('<!doctype html>');
    expect(html).toContain('销售 &lt;报告&gt;');
    expect(html).toContain('sample_sales.csv');
    expect(html).toContain('订单状态 eq 已完成');
    expect(html).toContain('2026-01-01');
    expect(html).toContain('data:image/png;base64,AAAA');
    expect(html).toContain('不证明因果');
  });
});
