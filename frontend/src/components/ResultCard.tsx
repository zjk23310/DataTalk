import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpDown,
  BarChart3,
  CheckCircle2,
  Code2,
  Download,
  FileSpreadsheet,
  Filter,
  Inbox,
  LineChart,
  ShieldCheck,
  Table2,
} from 'lucide-react';
import type { ConfirmedStep, QuerySuccessResponse, SqlDrawerPayload } from '../types';
import { answerSummary, extractPlanFilters, formatAgentPlanSteps } from '../utils/agent';
import {
  buildCsvContent,
  chartSpecFromHint,
  extractFiltersFromSql,
  formatCellValue,
  inferChartSpec,
  inferKpiSummary,
  toNumericValue,
  type ChartKind,
} from '../utils/chartUtils';
import {
  clarificationKeyLabel,
  clarificationValueLabel,
  resolveResultUnit,
} from '../utils/clarification';
import { ChartPanel } from './ChartPanel';

interface ResultCardProps {
  originalQuestion: string;
  data: QuerySuccessResponse;
  confirmedSteps: ConfirmedStep[];
  onOpenSql: (payload: SqlDrawerPayload) => void;
}

type ViewTab = 'table' | ChartKind;

const CHART_LABELS: Record<ChartKind, string> = {
  bar: '柱状图',
  horizontalBar: '横向柱状图',
  line: '折线图',
  difference: '差值图',
};

function ChartTabIcon({ kind }: { kind: ChartKind }) {
  if (kind === 'line') {
    return <LineChart size={14} />;
  }
  if (kind === 'difference') {
    return <ArrowUpDown size={14} />;
  }
  return <BarChart3 size={14} />;
}

export function ResultCard({
  originalQuestion,
  data,
  confirmedSteps,
  onOpenSql,
}: ResultCardProps) {
  const chartSpec = useMemo(
    () => (data.chart
      ? chartSpecFromHint(data.chart)
      : inferChartSpec(data.chart_columns ?? data.columns, data.chart_rows ?? data.rows,
        data.chart_type, Boolean(data.plan), Boolean(data.chart_rows))),
    [data.columns, data.rows, data.chart_columns, data.chart_rows, data.chart_type, data.plan, data.chart],
  );
  const kpi = useMemo(() => inferKpiSummary(data.columns, data.rows), [data.columns, data.rows]);
  const filters = useMemo(() => {
    if (data.filters && (data.filters.length || data.analysis_action)) {
      return data.filters;
    }
    if (data.plan) {
      return extractPlanFilters(data.plan);
    }
    return extractFiltersFromSql(data.sql);
  }, [data.filters, data.plan, data.sql, data.analysis_action]);

  const mergedClarifications = useMemo(() => {
    const out: Record<string, string> = {};
    if (data.clarifications) {
      for (const [key, value] of Object.entries(data.clarifications)) {
        out[key] = clarificationValueLabel(key, value);
      }
    }
    for (const step of confirmedSteps) {
      out[step.id] = step.choiceLabel || clarificationValueLabel(step.id, step.choiceKey);
    }
    return out;
  }, [confirmedSteps, data.clarifications]);
  const resultUnit = useMemo(
    () => resolveResultUnit(data, confirmedSteps),
    [confirmedSteps, data],
  );
  const planSteps = useMemo(() => formatAgentPlanSteps(data.plan), [data.plan]);
  const summary = answerSummary(data, resultUnit);
  const planHasSelect = Boolean(data.plan?.steps?.some((step) => step.tool === 'select'));
  const noFilterLabel = data.analysis_action === 'comparison' || data.analysis_action === 'contribution'
    ? '按所选月份比较，无其他筛选条件'
    : planHasSelect
    ? '全表明细（无 WHERE 筛选）'
    : data.plan
      ? '全表汇总（无 WHERE 筛选）'
      : '全表查询（无 WHERE 筛选）';

  const [activeView, setActiveView] = useState<ViewTab>(() =>
    chartSpec ? chartSpec.recommended : 'table',
  );
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const visibleView: ViewTab =
    activeView !== 'table' && (!chartSpec || !chartSpec.available.includes(activeView))
      ? chartSpec?.recommended ?? 'table'
      : activeView;

  const sortedRows = useMemo(() => {
    if (sortCol === null) {
      return data.rows;
    }
    const copy = [...data.rows];
    copy.sort((a, b) => {
      const va = a[sortCol];
      const vb = b[sortCol];
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      const na = toNumericValue(va);
      const nb = toNumericValue(vb);
      if (na !== null && nb !== null) {
        return sortDir === 'asc' ? na - nb : nb - na;
      }
      const sa = String(va);
      const sb = String(vb);
      return sortDir === 'asc' ? sa.localeCompare(sb, 'zh-CN') : sb.localeCompare(sa, 'zh-CN');
    });
    return copy;
  }, [data.rows, sortCol, sortDir]);

  const toggleSort = (colIdx: number) => {
    if (sortCol === colIdx) {
      if (sortDir === 'desc') {
        setSortDir('asc');
      } else {
        setSortCol(null);
      }
    } else {
      setSortCol(colIdx);
      setSortDir('desc');
    }
  };

  const handleDownloadCsv = () => {
    const csv = buildCsvContent(data.columns, data.rows);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `datatalk-result-${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const openDrawer = () => {
    onOpenSql({
      question: originalQuestion,
      sql: data.sql,
      source: data.source,
      clarifications: mergedClarifications,
      filters,
      rowCount: data.rows.length,
      generationAttempts: data.generation_attempts,
    });
  };

  const clarificationEntries = Object.entries(mergedClarifications);
  const isEmpty = data.rows.length === 0;

  if (data.context_reset) {
    return <div className="assistant-card" role="status">{data.message}</div>;
  }

  return (
    <div className="assistant-card result-card">
      <div className="result-header">
        <div className="result-header-left">
          <CheckCircle2 size={18} className="icon-green" />
          <span className="result-title">{data.plan ? '分析结果' : '查询结果'}</span>
          <span className="muted-tag">
            {isEmpty ? '0 行结果' : `共 ${data.rows.length} 行 · ${data.columns.length} 列`}
          </span>
          {data.plan ? <span className="muted-tag">Agent 工具分析</span> : null}
          {resultUnit ? <span className="muted-tag">结果单位：{resultUnit}</span> : null}
          {data.generation_attempts && data.generation_attempts > 1 ? (
            <span className="attempt-pill">口径复核重试第 {data.generation_attempts} 次通过</span>
          ) : null}
        </div>

        <div className="result-header-actions">
          {chartSpec && !isEmpty && (
            <div className="segmented-control" role="tablist" aria-label="结果展示方式">
              {chartSpec.available.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  role="tab"
                  aria-selected={visibleView === kind}
                  className={visibleView === kind ? 'seg-btn seg-btn-active' : 'seg-btn'}
                  onClick={() => setActiveView(kind)}
                >
                  <ChartTabIcon kind={kind} /> {CHART_LABELS[kind]}
                </button>
              ))}
              <button
                type="button"
                role="tab"
                aria-selected={visibleView === 'table'}
                className={visibleView === 'table' ? 'seg-btn seg-btn-active' : 'seg-btn'}
                onClick={() => setActiveView('table')}
              >
                <Table2 size={14} /> 数据表
              </button>
            </div>
          )}

          {!isEmpty && (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              onClick={handleDownloadCsv}
              title="导出当前查询结果为 CSV"
            >
              <Download size={14} /> 导出 CSV
            </button>
          )}
          {data.sql && <button type="button" className="btn btn-outline-blue btn-sm" onClick={openDrawer}>
            <Code2 size={14} /> 查看 SQL
          </button>}
        </div>
      </div>

      {summary && <p className="result-summary">{summary}</p>}
      {!isEmpty && data.message ? (
        <div className="banner banner-warning" style={{ marginBottom: 14 }}>
          <AlertTriangle size={16} />
          <span>{data.message}</span>
        </div>
      ) : null}

      <div className="result-body-grid">
        <div className="result-main-col">
          {isEmpty ? (
            <div className="empty-result-box">
              <Inbox size={28} className="icon-muted" />
              <div className="empty-result-title">{data.message || '该查询条件下无数据。'}</div>
              <p className="small-text">
                空结果属于正常业务查询结果，请核对右侧筛选条件或查看 SQL 确认时间范围与字段值。
              </p>
            </div>
          ) : (
            <>
              {kpi && !summary && (
                <div className="kpi-callout">
                  {kpi.secondaryLabel && (
                    <div className="kpi-callout-meta">
                      {kpi.secondaryLabel}：<strong>{kpi.secondaryValue}</strong>
                    </div>
                  )}
                  <div className="kpi-callout-label">{kpi.label}</div>
                  <div className="kpi-callout-value">{kpi.value}</div>
                </div>
              )}

              {chartSpec && visibleView !== 'table' ? (
                <>
                  <ChartPanel spec={chartSpec} kind={visibleView} />
                  {chartSpec.note && (
                    <p className="small-text" style={{ margin: '8px 2px 0' }}>{chartSpec.note}</p>
                  )}
                </>
              ) : (
                <div className="table-scroll result-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        {data.columns.map((col, idx) => (
                          <th key={`${col}-${idx}`}>
                            <button
                              type="button"
                              className="th-sort-btn"
                              onClick={() => toggleSort(idx)}
                              title="点击按此列排序"
                            >
                              <span>{col}</span>
                              <ArrowUpDown
                                size={12}
                                className={sortCol === idx ? 'sort-active' : 'sort-idle'}
                              />
                            </button>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {sortedRows.map((row, rIdx) => (
                        <tr key={rIdx}>
                          {row.map((cell, cIdx) => {
                            const isNum = toNumericValue(cell) !== null;
                            const isNull = cell === null || cell === undefined;
                            return (
                              <td
                                key={cIdx}
                                className={`${isNum ? 'num-cell mono' : ''} ${isNull ? 'null-cell' : ''}`}
                              >
                                {formatCellValue(cell)}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>

        <aside className="evidence-panel" aria-label="计算与可信度依据">
          <div className="evidence-title">
            <ShieldCheck size={15} className="icon-blue" />
            计算与可信度
          </div>

          <div className="evidence-item">
            <span className="evidence-label">
              <FileSpreadsheet size={13} /> 数据来源
            </span>
            <span className="evidence-value">{data.source}</span>
          </div>

          {planSteps.length > 0 && (
            <div className="evidence-item">
              <span className="evidence-label">分析步骤</span>
              <div className="evidence-tags">
                {planSteps.map((step, idx) => (
                  <span key={`${step}-${idx}`} className="evidence-pill">
                    {step}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="evidence-item">
            <span className="evidence-label">确认口径</span>
            {clarificationEntries.length > 0 ? (
              <div className="evidence-tags">
                {clarificationEntries.map(([k, v]) => (
                  <span key={k} className="evidence-pill">
                    {clarificationKeyLabel(k)}：{clarificationValueLabel(k, v)}
                  </span>
                ))}
              </div>
            ) : (
              <span className="evidence-value muted-cell">问题已明确或无需额外澄清</span>
            )}
          </div>

          {resultUnit && (
            <div className="evidence-item">
              <span className="evidence-label">结果单位</span>
              <span className="evidence-value">{resultUnit}</span>
            </div>
          )}

          <div className="evidence-item">
            <span className="evidence-label">
              <Filter size={13} /> 筛选条件
            </span>
            {filters.length > 0 ? (
              <div className="evidence-tags">
                {filters.map((cond, idx) => (
                  <code key={idx} className="filter-pill mono">
                    {cond}
                  </code>
                ))}
              </div>
            ) : (
              <span className="evidence-value muted-cell">{noFilterLabel}</span>
            )}
          </div>

          {data.sql ? <button type="button" className="evidence-sql-link" onClick={openDrawer}>
            <Code2 size={14} /> 展开只读 SQL 抽屉 →
          </button> : <span className="evidence-value">计算方式：本地按所选字段累计 Duration；本次未使用 SQL。</span>}
        </aside>
      </div>
    </div>
  );
}
