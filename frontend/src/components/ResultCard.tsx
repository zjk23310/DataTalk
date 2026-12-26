import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowUpDown,
  BarChart3,
  CheckCircle2,
  ChevronRight,
  Code2,
  Download,
  FileText,
  FileSpreadsheet,
  Filter,
  Inbox,
  Layers,
  LineChart,
  Loader2,
  PieChart,
  RotateCcw,
  ShieldCheck,
  Table2,
} from 'lucide-react';
import type {
  AnalysisFilter,
  AnalysisScope,
  ApiErrorResponse,
  CellValue,
  ColumnInfo,
  ConfirmedStep,
  QuerySuccessResponse,
  SqlDrawerPayload,
} from '../types';
import { postSessionDrilldown, type DrilldownRequest } from '../api/analysis';
import type { ReportItemInput } from '../api/reports';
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
  /** 当前关联的历史会话 ID；为空时禁用点击下钻。 */
  sessionId?: string | null;
  /** 当前结果所属数据表的字段列表；结果文件未关联到会话时为空。 */
  fileColumns?: ColumnInfo[] | null;
  /** 切换会话或数据表时变化，用于清空下钻栈。 */
  resetKey?: string;
  /** 将当前结果和图表加入报告草稿。 */
  onAddToReport?: (item: ReportItemInput) => void;
}

type ViewTab = 'table' | ChartKind;

interface DrillView {
  columns: string[];
  rows: CellValue[][];
  sql: string;
  message: string;
  scope: AnalysisScope;
  warnings?: string[];
}

interface DrillLayer {
  request: DrilldownRequest | null;
  view: DrillView;
  label: string | null;
  summary?: string;
}

const CHART_LABELS: Record<ChartKind, string> = {
  bar: '柱状图',
  horizontalBar: '横向柱状图',
  line: '折线图',
  pie: '饼图',
  difference: '差值图',
};

const FILTER_OPERATOR_TEXT: Record<string, string> = {
  eq: '=',
  ne: '≠',
  gt: '>',
  gte: '≥',
  lt: '<',
  lte: '≤',
  month: '属于月份',
};

const OPERATION_LABELS: Record<string, string> = {
  sum: '合计',
  avg: '平均值',
  min: '最小值',
  max: '最大值',
  count: '计数',
};

const IDENTIFIER_NAME_RE = /编号|编码|学号|序号|(?:^|_)id$|(?:^|_)no$|(?:^|_)code$/i;
const DIMENSION_HINT_RE = /类别|分类|品类|类型|地区|区域|渠道|部门|状态|等级|城市|省份|性别|行业/;
const NAME_HINT_RE = /名称|名字|姓名/;

function ChartTabIcon({ kind }: { kind: ChartKind }) {
  if (kind === 'line') {
    return <LineChart size={14} />;
  }
  if (kind === 'pie') {
    return <PieChart size={14} />;
  }
  if (kind === 'difference') {
    return <ArrowUpDown size={14} />;
  }
  return <BarChart3 size={14} />;
}

function formatAnalysisFilter(filter: AnalysisFilter): string {
  if (filter.operator === 'is_null') {
    return `${filter.field} 为空`;
  }
  if (filter.operator === 'not_null') {
    return `${filter.field} 非空`;
  }
  const operator = FILTER_OPERATOR_TEXT[filter.operator] ?? filter.operator;
  const value =
    filter.value === null || filter.value === undefined ? 'NULL' : String(filter.value);
  return `${filter.field} ${operator} ${value}`;
}

function scopeToDrilldownRequest(scope: AnalysisScope | undefined): DrilldownRequest | null {
  if (!scope || !scope.file_id || !scope.operation) {
    return null;
  }
  if (!Array.isArray(scope.group_by) || scope.group_by.length === 0) {
    return null;
  }
  const request: DrilldownRequest = {
    file_id: scope.file_id,
    operation: scope.operation,
    filters: (scope.filters ?? []).map((filter) => ({ ...filter })),
    group_by: [...scope.group_by],
  };
  if (scope.measure != null) {
    request.measure = scope.measure;
  }
  if (scope.month_field) {
    request.month_field = scope.month_field;
  }
  return request;
}

function metricLabel(scope: AnalysisScope): string {
  const operation = OPERATION_LABELS[scope.operation] ?? scope.operation;
  return scope.measure ? `${scope.measure}${operation}` : `记录${operation}`;
}

function buildTopLayer(data: QuerySuccessResponse): DrillLayer {
  const scope: AnalysisScope = data.scope ?? {
    file_id: data.file_id ?? '',
    operation: 'sum',
  };
  return {
    request:
      data.analysis_action === 'drilldown' && data.scope
        ? scopeToDrilldownRequest(data.scope)
        : null,
    view: {
      columns: data.columns,
      rows: data.rows,
      sql: data.sql,
      message: data.message ?? '',
      scope,
      warnings: data.warnings,
    },
    label: null,
    summary: data.summary,
  };
}

function combineMessage(message: string, warnings: string[] | undefined): string {
  return [message, ...(warnings ?? [])].filter(Boolean).join(' ');
}

function dimensionRank(name: string, type: ColumnInfo['type']): number {
  if (IDENTIFIER_NAME_RE.test(name)) {
    return 3;
  }
  if (DIMENSION_HINT_RE.test(name)) {
    return 0;
  }
  if (type === 'date') {
    return 2;
  }
  if (NAME_HINT_RE.test(name)) {
    return 1;
  }
  return 1;
}

export function ResultCard({
  originalQuestion,
  data,
  confirmedSteps,
  onOpenSql,
  sessionId,
  fileColumns,
  resetKey,
  onAddToReport,
}: ResultCardProps) {
  const [layers, setLayers] = useState<DrillLayer[]>(() => [buildTopLayer(data)]);
  const [drillLoading, setDrillLoading] = useState(false);
  const [drillError, setDrillError] = useState<ApiErrorResponse | null>(null);
  const [pendingDimension, setPendingDimension] = useState('');
  const requestSeq = useRef(0);
  const [activeView, setActiveView] = useState<ViewTab>('table');
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [reportedLayers, setReportedLayers] = useState<Set<DrillLayer>>(() => new Set());

  // 切换会话或数据表时清空本地的下钻栈与错误状态。
  useEffect(() => {
    requestSeq.current += 1;
    setLayers([buildTopLayer(data)]);
    setDrillLoading(false);
    setDrillError(null);
    setPendingDimension('');
    setReportedLayers(new Set());
  }, [resetKey, data]);

  const currentLayer = layers[layers.length - 1] ?? buildTopLayer(data);
  const isDrilled = layers.length > 1;

  const activeData = useMemo<QuerySuccessResponse>(() => {
    const view = currentLayer.view;
    return {
      ...data,
      columns: view.columns,
      rows: view.rows,
      sql: view.sql,
      message: view.message,
      summary: currentLayer.summary ?? '',
      filters:
        layers.length > 1
          ? (view.scope.filters ?? []).map(formatAnalysisFilter)
          : data.filters,
      scope: view.scope,
      warnings: view.warnings,
    };
  }, [data, layers.length, currentLayer]);

  const isProduct = activeData.plan?.steps?.some(step => step.tool === 'sum_product');
  const isSummary = isProduct || activeData.plan?.steps?.some(step => step.tool === 'multi_aggregate');
  const chartSpec = useMemo(
    () => (activeData.chart
      ? chartSpecFromHint(activeData.chart)
      : inferChartSpec(activeData.chart_columns ?? activeData.columns, activeData.chart_rows ?? activeData.rows,
        activeData.chart_type, Boolean(activeData.plan) && !isProduct, Boolean(activeData.chart_rows))),
    [activeData, isProduct],
  );
  const kpi = useMemo(() => isSummary ? null : inferKpiSummary(activeData.columns, activeData.rows), [activeData, isSummary]);
  const filters = useMemo(() => {
    if (activeData.filters && (activeData.filters.length || activeData.analysis_action)) {
      return activeData.filters;
    }
    if (activeData.plan) {
      return extractPlanFilters(activeData.plan);
    }
    return extractFiltersFromSql(activeData.sql);
  }, [activeData]);

  const mergedClarifications = useMemo(() => {
    const out: Record<string, string> = {};
    if (activeData.clarifications) {
      for (const [key, value] of Object.entries(activeData.clarifications)) {
        out[key] = clarificationValueLabel(key, value);
      }
    }
    for (const step of confirmedSteps) {
      out[step.id] = step.choiceLabel || clarificationValueLabel(step.id, step.choiceKey);
    }
    return out;
  }, [confirmedSteps, activeData]);
  const resultUnit = useMemo(
    () => resolveResultUnit(activeData, confirmedSteps),
    [confirmedSteps, activeData],
  );
  const planSteps = useMemo(() => formatAgentPlanSteps(activeData.plan), [activeData.plan]);
  const summary = answerSummary(activeData, resultUnit);
  const planHasSelect = Boolean(activeData.plan?.steps?.some((step) => step.tool === 'select'));
  const noFilterLabel = activeData.analysis_action === 'comparison' || activeData.analysis_action === 'contribution'
    ? '按所选月份比较，无其他筛选条件'
    : planHasSelect
    ? '全表明细（无 WHERE 筛选）'
    : activeData.plan
      ? '全表汇总（无 WHERE 筛选）'
      : '全表查询（无 WHERE 筛选）';

  const visibleView: ViewTab =
    activeView !== 'table' && (!chartSpec || !chartSpec.available.includes(activeView))
      ? chartSpec?.recommended ?? 'table'
      : activeView;

  useEffect(() => {
    setActiveView(chartSpec ? chartSpec.recommended : 'table');
  }, [chartSpec]);

  // 下钻上下文：仅当结果来自已关联历史会话、有单表 file_id 和可下钻聚合范围时启用。
  const linkedSessionId = data.session_id ?? sessionId ?? null;
  const topScope = data.scope;
  const topRequest = useMemo(
    () => (data.analysis_action === 'drilldown' ? scopeToDrilldownRequest(topScope) : null),
    [data.analysis_action, topScope],
  );
  const drillContext = Boolean(
    topRequest && linkedSessionId && fileColumns && fileColumns.length > 0,
  );
  const fileTypeByName = useMemo(
    () => new Map((fileColumns ?? []).map((column) => [column.name, column.type])),
    [fileColumns],
  );

  const currentScope = currentLayer.view.scope;
  const currentGroups = currentScope.group_by ?? [];
  const fixedFields = new Set(
    (currentScope.filters ?? [])
      .filter((filter) => filter.operator === 'eq' || filter.operator === 'is_null' || filter.operator === 'month')
      .map((filter) => filter.field),
  );
  const dimensionOptions = useMemo(() => {
    if (!drillContext) {
      return [] as string[];
    }
    const candidates = (fileColumns ?? [])
      .filter((column) => column.type === 'string' || column.type === 'date')
      .filter(
        (column) =>
          !currentGroups.includes(column.name) &&
          !fixedFields.has(column.name) &&
          column.name !== currentScope.measure,
      )
      .map((column, order) => ({
        name: column.name,
        order,
        rank: dimensionRank(column.name, column.type),
      }));
    candidates.sort((a, b) => a.rank - b.rank || a.order - b.order);
    return candidates.map((candidate) => candidate.name);
    // fixedFields 由 currentScope 派生，这里显式依赖当前 scope 避免漏更新。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drillContext, fileColumns, currentScope, currentGroups.join('|'), fixedFields.size]);
  const nextDimension = dimensionOptions.includes(pendingDimension)
    ? pendingDimension
    : dimensionOptions[0] ?? '';

  const handleSelectCategory = useCallback(
    async (_category: string, index: number) => {
      if (!drillContext || !linkedSessionId || !nextDimension || drillLoading) {
        return;
      }
      const view = currentLayer.view;
      const scope = view.scope;
      const groups = scope.group_by ?? [];
      const row = view.rows[index];
      if (groups.length === 0 || !row) {
        return;
      }
      const addedFilters: AnalysisFilter[] = [];
      const labels: string[] = [];
      groups.forEach((field, groupIndex) => {
        const raw = row[groupIndex];
        if (scope.month_field === field) {
          if (raw === null || raw === undefined) {
            addedFilters.push({ field, operator: 'is_null' });
            labels.push(`${field} 为空`);
          } else {
            const month = String(raw).slice(0, 7);
            addedFilters.push({ field, operator: 'month', value: month });
            labels.push(`${field} = ${month}`);
          }
          return;
        }
        if (raw === null || raw === undefined) {
          addedFilters.push({ field, operator: 'is_null' });
          labels.push(`${field} 为空`);
          return;
        }
        let value: string | number = typeof raw === 'number' ? raw : String(raw);
        if (fileTypeByName.get(field) === 'date' && typeof value === 'string') {
          value = value.slice(0, 10);
        }
        addedFilters.push({ field, operator: 'eq', value });
        labels.push(`${field} = ${String(value)}`);
      });

      const existingFilters = scope.filters ?? [];
      if (existingFilters.length + addedFilters.length > 12) {
        setDrillError({
          status: 'error',
          code: 'INVALID_ARGUMENT',
          message: '筛选条件超过 12 条上限，无法继续下钻。',
        });
        return;
      }

      const request: DrilldownRequest = {
        file_id: scope.file_id,
        operation: scope.operation,
        filters: [...existingFilters.map((filter) => ({ ...filter })), ...addedFilters],
        group_by: [nextDimension],
      };
      if (scope.measure != null) {
        request.measure = scope.measure;
      }

      const seq = ++requestSeq.current;
      setDrillLoading(true);
      setDrillError(null);
      const result = await postSessionDrilldown(linkedSessionId, request);
      if (seq !== requestSeq.current) {
        return;
      }
      setDrillLoading(false);
      if (!result.ok) {
        setDrillError(result.error);
        return;
      }
      const response = result.data;
      setLayers((prev) => [
        ...prev,
        {
          request,
          view: {
            columns: response.columns,
            rows: response.rows,
            sql: response.sql,
            message: combineMessage(response.message, response.warnings),
            scope: response.scope,
            warnings: response.warnings,
          },
          label: labels.join('，'),
          summary: `按 ${nextDimension} 分组，统计 ${metricLabel(scope)}；筛选匹配 ${response.row_count} 条记录，生成 ${response.rows.length} 行结果。`,
        },
      ]);
    },
    [
      drillContext,
      linkedSessionId,
      nextDimension,
      drillLoading,
      currentLayer,
      fileTypeByName,
    ],
  );

  const goBack = useCallback(async () => {
    if (layers.length <= 1 || drillLoading) {
      return;
    }
    const target = layers[layers.length - 2];
    const trimmed = layers.slice(0, -1);
    if (!linkedSessionId || !target.request) {
      setDrillError(null);
      setLayers(trimmed);
      return;
    }
    const seq = ++requestSeq.current;
    setDrillLoading(true);
    setDrillError(null);
    setLayers(trimmed);
    // 返回上一级时重发上一层的完整请求，确保展示的是服务端当前计算结果。
    const result = await postSessionDrilldown(linkedSessionId, target.request);
    if (seq !== requestSeq.current) {
      return;
    }
    setDrillLoading(false);
    if (!result.ok) {
      setDrillError(result.error);
      return;
    }
    const response = result.data;
    setLayers((prev) => {
      if (prev.length === 0) {
        return prev;
      }
      const copy = [...prev];
      const last = copy[copy.length - 1];
      copy[copy.length - 1] = {
        ...last,
        view: {
          columns: response.columns,
          rows: response.rows,
          sql: response.sql,
          message: combineMessage(response.message, response.warnings),
          scope: response.scope,
          warnings: response.warnings,
        },
      };
      return copy;
    });
  }, [layers, drillLoading, linkedSessionId]);

  const resetToTop = useCallback(() => {
    if (layers.length <= 1) {
      return;
    }
    requestSeq.current += 1;
    setDrillLoading(false);
    setDrillError(null);
    setLayers((prev) => prev.slice(0, 1));
  }, [layers.length]);

  const sortedRows = useMemo(() => {
    if (sortCol === null) {
      return activeData.rows;
    }
    const copy = [...activeData.rows];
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
  }, [activeData.rows, sortCol, sortDir]);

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
    const csv = buildCsvContent(activeData.columns, activeData.rows);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `datatalk-result-${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const trailLabels = layers.slice(1).map((layer) => layer.label).filter(Boolean) as string[];
  const questionForDrawer = trailLabels.length > 0
    ? `${originalQuestion}（下钻：${trailLabels.join(' → ')}）`
    : originalQuestion;

  const openDrawer = () => {
    onOpenSql({
      question: questionForDrawer,
      sql: activeData.sql,
      source: activeData.source,
      clarifications: mergedClarifications,
      filters,
      rowCount: activeData.rows.length,
      generationAttempts: activeData.generation_attempts,
    });
  };
  const addToReport = () => {
    if (!onAddToReport) {
      return;
    }
    onAddToReport({
      question: originalQuestion,
      source: activeData.source,
      sheet: activeData.sheet ?? null,
      summary: activeData.summary ?? '',
      filters,
      columns: activeData.columns,
      rows: activeData.rows,
      chart_type: chartSpec?.recommended ?? activeData.chart_type ?? null,
      chart: activeData.chart ?? null,
      warnings: activeData.warnings ?? [],
      sql: activeData.sql,
    });
    setReportedLayers((prev) => new Set(prev).add(currentLayer));
  };

  const clarificationEntries = Object.entries(mergedClarifications);
  const isEmpty = activeData.rows.length === 0;

  if (data.context_reset) {
    return <div className="assistant-card" role="status">{data.message}</div>;
  }

  const chartDrillable = drillContext && Boolean(nextDimension) && !drillLoading;

  return (
    <div className="assistant-card result-card">
      <div className="result-header">
        <div className="result-header-left">
          <CheckCircle2 size={18} className="icon-green" />
          <span className="result-title">{activeData.plan ? '分析结果' : '查询结果'}</span>
          <span className="muted-tag">
            {isEmpty ? '0 行结果' : `共 ${activeData.rows.length} 行 · ${activeData.columns.length} 列`}
          </span>
          {activeData.plan ? <span className="muted-tag">Agent 工具分析</span> : null}
          {resultUnit ? <span className="muted-tag">结果单位：{resultUnit}</span> : null}
          {activeData.generation_attempts && activeData.generation_attempts > 1 ? (
            <span className="attempt-pill">口径复核重试第 {activeData.generation_attempts} 次通过</span>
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

          {onAddToReport && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={addToReport}
              title="将当前结果和图表加入报告草稿"
            >
              <FileText size={14} /> {reportedLayers.has(currentLayer) ? '已加入报告' : '加入报告'}
            </button>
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
          {activeData.sql && <button type="button" className="btn btn-outline-blue btn-sm" onClick={openDrawer}>
            <Code2 size={14} /> 查看 SQL
          </button>}
        </div>
      </div>

      {drillContext && (
        <div className="drilldown-bar" aria-label="下钻导航">
          <div className="drilldown-path">
            <span className="drilldown-path-label">
              <Layers size={14} /> 下钻路径
            </span>
            <button
              type="button"
              className="breadcrumb-chip breadcrumb-root"
              disabled={!isDrilled || drillLoading}
              onClick={resetToTop}
            >
              顶层
            </button>
            {trailLabels.map((label, index) => (
              <span key={`${label}-${index}`} className="breadcrumb-step">
                <ChevronRight size={13} className="breadcrumb-sep" />
                <span className="breadcrumb-chip breadcrumb-current">{label}</span>
              </span>
            ))}
          </div>
          <div className="drilldown-controls">
            {dimensionOptions.length > 0 ? (
              <label className="drilldown-dim-picker">
                <span>下钻维度</span>
                <select
                  value={nextDimension}
                  disabled={drillLoading}
                  onChange={(event) => setPendingDimension(event.target.value)}
                >
                  {dimensionOptions.map((name) => (
                    <option key={name} value={name}>{name}</option>
                  ))}
                </select>
              </label>
            ) : (
              <span className="small-text">当前维度下已无可继续下钻的字段</span>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!isDrilled || drillLoading}
              onClick={() => void goBack()}
            >
              <ArrowLeft size={14} /> 返回上一级
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!isDrilled || drillLoading}
              onClick={resetToTop}
            >
              <RotateCcw size={14} /> 重置到顶层
            </button>
            {drillLoading && (
              <span className="drilldown-loading" role="status">
                <Loader2 size={14} className="spin" /> 正在下钻…
              </span>
            )}
          </div>
          {drillError && (
            <div className="banner banner-danger drilldown-error" role="alert">
              <AlertTriangle size={16} />
              <span>
                下钻未成功（<code className="code-pill">{drillError.code}</code>）：{drillError.message}
                {drillError.httpStatus ? ` · HTTP ${drillError.httpStatus}` : ''}
              </span>
            </div>
          )}
        </div>
      )}

      {summary && <p className="result-summary">{summary}</p>}
      {!isEmpty && activeData.message ? (
        <div className="banner banner-warning" style={{ marginBottom: 14 }}>
          <AlertTriangle size={16} />
          <span>{activeData.message}</span>
        </div>
      ) : null}

      <div className="result-body-grid">
        <div className="result-main-col">
          {isEmpty ? (
            <div className="empty-result-box">
              <Inbox size={28} className="icon-muted" />
              <div className="empty-result-title">{activeData.message || '该查询条件下无数据。'}</div>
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
                  <ChartPanel
                    spec={chartSpec}
                    kind={visibleView}
                    onSelectCategory={chartDrillable ? (category, index) => void handleSelectCategory(category, index) : undefined}
                    drillHint={`点击柱子或数据点可下钻到「${nextDimension}」`}
                  />
                  {chartSpec.note && (
                    <p className="small-text" style={{ margin: '8px 2px 0' }}>{chartSpec.note}</p>
                  )}
                </>
              ) : (
                <div className="table-scroll result-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        {activeData.columns.map((col, idx) => (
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
                                {isSummary && typeof cell === 'number' ? String(cell) : formatCellValue(cell)}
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
            <span className="evidence-value">{activeData.source}</span>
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

          {activeData.sql ? <button type="button" className="evidence-sql-link" onClick={openDrawer}>
            <Code2 size={14} /> 展开只读 SQL 抽屉 →
          </button> : <span className="evidence-value">计算方式：本地按所选字段累计 Duration；本次未使用 SQL。</span>}
        </aside>
      </div>
    </div>
  );
}
