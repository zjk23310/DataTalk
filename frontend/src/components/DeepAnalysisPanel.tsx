import { useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  BarChart3,
  ChevronDown,
  ChevronUp,
  TrendingUp,
} from 'lucide-react';
import {
  postSessionComparison,
  postSessionContribution,
} from '../api/analysis';
import type {
  AnalysisOperation,
  ApiErrorResponse,
  CellValue,
  ColumnInfo,
  ComparisonResponse,
  ContributionResponse,
  FileInfo,
} from '../types';
import { formatCellValue, toNumericValue, type ChartSpec } from '../utils/chartUtils';
import { ChartPanel } from './ChartPanel';

interface DeepAnalysisPanelProps {
  file: FileInfo | null;
  sessionId: string | null;
  ensureSessionId: (fileId: string) => Promise<string | null>;
}

const OPERATION_OPTIONS: { value: AnalysisOperation; label: string }[] = [
  { value: 'sum', label: '合计（SUM）' },
  { value: 'avg', label: '平均值（AVG）' },
  { value: 'min', label: '最小值（MIN）' },
  { value: 'max', label: '最大值（MAX）' },
  { value: 'count', label: '计数（COUNT）' },
];

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;
const CONTRIBUTION_OPERATIONS: AnalysisOperation[] = ['sum', 'count'];
const IDENTIFIER_NAME_RE = /编号|编码|学号|序号|(?:^|_)id$|(?:^|_)no$|(?:^|_)code$/i;
const DIMENSION_HINT_RE = /类别|分类|品类|类型|地区|区域|渠道|部门|状态|等级|城市|省份|性别|行业/;
const NAME_HINT_RE = /名称|名字|姓名/;

function dimensionRank(name: string): number {
  if (IDENTIFIER_NAME_RE.test(name)) {
    return 3;
  }
  if (DIMENSION_HINT_RE.test(name)) {
    return 0;
  }
  if (NAME_HINT_RE.test(name)) {
    return 1;
  }
  return 1;
}

function formatMetricValue(value: CellValue | undefined): string {
  if (value === null || value === undefined) {
    return '—';
  }
  return formatCellValue(value);
}

function formatRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined || !Number.isFinite(rate)) {
    return '—';
  }
  return `${(rate * 100).toFixed(2)}%`;
}

function formatDimensionValue(value: CellValue | undefined): string {
  if (value === null || value === undefined) {
    return '（空值）';
  }
  return String(value);
}

function PeriodCard({
  label,
  start,
  end,
  value,
  rowCount,
  missingCount,
}: {
  label: string;
  start: string;
  end: string;
  value: CellValue | undefined;
  rowCount: number;
  missingCount: number;
}) {
  const empty = value === null || value === undefined;
  return (
    <div className="period-card">
      <div className="period-label">
        {label} · {start.slice(0, 7)}
        <span className="period-range">{start} ~ {end}</span>
      </div>
      <div className={empty ? 'period-value period-value-empty' : 'period-value'}>
        {formatMetricValue(value)}
      </div>
      <div className="small-text">
        {rowCount} 行记录
        {missingCount > 0 ? ` · ${missingCount} 个空指标已排除` : ''}
        {empty ? ' · 无有效指标值' : ''}
      </div>
    </div>
  );
}

function ComparisonSummary({ result }: { result: ComparisonResponse }) {
  const { baseline, current, change, change_rate: changeRate, warnings } = result;
  return (
    <div className="comparison-result">
      <div className="comparison-grid">
        <PeriodCard
          label="基期"
          start={baseline.start}
          end={baseline.end}
          value={baseline.value}
          rowCount={baseline.row_count}
          missingCount={baseline.missing_count}
        />
        <PeriodCard
          label="本期"
          start={current.start}
          end={current.end}
          value={current.value}
          rowCount={current.row_count}
          missingCount={current.missing_count}
        />
        <div className="period-card">
          <div className="period-label">变化量（本期 − 基期）</div>
          <div className={change === null ? 'period-value period-value-empty' : 'period-value'}>
            {formatMetricValue(change)}
          </div>
          <div className="small-text">
            {change === null ? '任一期无记录时无法计算变化量' : '本期值减基期值'}
          </div>
        </div>
        <div className="period-card">
          <div className="period-label">变化率</div>
          <div className={changeRate === null ? 'period-value period-value-empty' : 'period-value'}>
            {formatRate(changeRate)}
          </div>
          <div className="small-text">
            {changeRate === null
              ? '基期为 0、为空或任一期无记录时不伪造百分比（显示 —）'
              : '变化量 ÷ 基期值'}
          </div>
        </div>
      </div>
      {warnings.length > 0 && (
        <div className="banner banner-warning" role="note">
          <AlertTriangle size={16} />
          <div className="banner-body">
            <div className="banner-title">分析提示</div>
            <ul className="warning-list">
              {warnings.map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}

function SqlDetails({ statements }: { statements: string[] }) {
  const sql = statements.join(';\n');
  if (!sql) {
    return null;
  }
  return (
    <details className="deep-analysis-sql">
      <summary>查看本次分析 SQL（只读校验）</summary>
      <pre>{sql}</pre>
    </details>
  );
}

export function DeepAnalysisPanel({ file, sessionId, ensureSessionId }: DeepAnalysisPanelProps) {
  const [open, setOpen] = useState(false);
  const [dateFieldChoice, setDateFieldChoice] = useState('');
  const [month, setMonth] = useState('');
  const [comparison, setComparison] = useState<'mom' | 'yoy'>('mom');
  const [operationChoice, setOperationChoice] = useState<AnalysisOperation>('sum');
  const [measureChoice, setMeasureChoice] = useState('');
  const [dimensionChoice, setDimensionChoice] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiErrorResponse | null>(null);
  const [comparisonResult, setComparisonResult] = useState<ComparisonResponse | null>(null);
  const [contributionResult, setContributionResult] = useState<ContributionResponse | null>(null);

  const columns: ColumnInfo[] = file?.columns ?? [];
  const dateColumns = useMemo(
    () => columns.filter((column) => column.type === 'date').map((column) => column.name),
    [columns],
  );
  const numberColumns = useMemo(
    () => columns.filter((column) => column.type === 'number').map((column) => column.name),
    [columns],
  );
  const dimensionColumns = useMemo(
    () =>
      columns
        .map((column, index) => ({ column, index }))
        .filter(({ column }) => column.type === 'string')
        .sort((a, b) => dimensionRank(a.column.name) - dimensionRank(b.column.name) || a.index - b.index)
        .map(({ column }) => column.name),
    [columns],
  );

  const dateField = dateColumns.includes(dateFieldChoice)
    ? dateFieldChoice
    : dateColumns[0] ?? '';
  const dimension = dimensionColumns.includes(dimensionChoice) ? dimensionChoice : '';
  const operationOptions = dimension
    ? OPERATION_OPTIONS.filter((option) => CONTRIBUTION_OPERATIONS.includes(option.value))
    : OPERATION_OPTIONS;
  const operation = operationOptions.some((option) => option.value === operationChoice)
    ? operationChoice
    : operationOptions[0]?.value ?? 'sum';
  const measureOptions =
    operation === 'count' ? ['', ...columns.map((column) => column.name)] : numberColumns;
  const measure = measureOptions.includes(measureChoice)
    ? measureChoice
    : measureOptions[0] ?? '';

  const resetResults = () => {
    setError(null);
    setComparisonResult(null);
    setContributionResult(null);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!file || loading) {
      return;
    }
    resetResults();
    if (!dateField) {
      setError({
        status: 'error',
        code: 'INVALID_ARGUMENT',
        message: '当前数据表没有已识别的日期字段，无法进行环比/同比分析。',
      });
      return;
    }
    const trimmedMonth = month.trim();
    if (!MONTH_RE.test(trimmedMonth)) {
      setError({
        status: 'error',
        code: 'INVALID_ARGUMENT',
        message: '请输入本期月份，格式为 YYYY-MM（例如 2026-02）。',
      });
      return;
    }
    if (operation !== 'count' && !measure) {
      setError({
        status: 'error',
        code: 'INVALID_ARGUMENT',
        message: '当前数据表没有可用的数值字段，请改用“计数（COUNT）”。',
      });
      return;
    }

    setLoading(true);
    try {
      let sid = sessionId;
      if (!sid) {
        sid = await ensureSessionId(file.file_id);
      }
      if (!sid) {
        setError({
          status: 'error',
          code: 'DEPENDENCY_UNAVAILABLE',
          message: '无法创建或读取历史会话，请稍后重试。',
        });
        return;
      }
      const baseRequest = {
        file_id: file.file_id,
        operation,
        ...(measure ? { measure } : {}),
        date_field: dateField,
        month: trimmedMonth,
        comparison,
      };
      if (dimension) {
        const result = await postSessionContribution(sid, {
          ...baseRequest,
          operation: operation as 'sum' | 'count',
          dimension,
        });
        if (!result.ok) {
          setError(result.error);
          return;
        }
        setContributionResult(result.data);
      } else {
        const result = await postSessionComparison(sid, baseRequest);
        if (!result.ok) {
          setError(result.error);
          return;
        }
        setComparisonResult(result.data);
      }
    } finally {
      setLoading(false);
    }
  };

  const contributionChartSpec = useMemo<ChartSpec | null>(() => {
    if (!contributionResult || contributionResult.rows.length === 0) {
      return null;
    }
    const categories = contributionResult.rows.map((row) => formatDimensionValue(row[0]));
    const values = contributionResult.rows.map((row) => toNumericValue(row[3]));
    return {
      recommended: 'difference',
      available: ['difference', 'horizontalBar'],
      xAxisName: contributionResult.scope.dimension ?? '维度',
      categories,
      series: [{ name: '变化量', values }],
      difference: { name: '变化量', values },
    };
  }, [contributionResult]);

  if (!file) {
    return null;
  }

  return (
    <section className="card deep-analysis-card" aria-label="深度分析面板">
      <div className="deep-analysis-head">
        <div className="deep-analysis-title">
          <TrendingUp size={18} className="icon-blue" />
          <div>
            <h2>深度分析：环比 / 同比 / 变化贡献</h2>
            <p className="small-text">
              基于当前数据表本机只读计算，不写入聊天历史；先选日期列与本期月份，再决定是否按维度拆分变化。
            </p>
          </div>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
        >
          {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          {open ? '收起' : '展开面板'}
        </button>
      </div>

      {open && (
        <div className="deep-analysis-body">
          <form className="deep-analysis-form" onSubmit={(event) => void handleSubmit(event)}>
            <div className="deep-form-grid">
              <label className="deep-field">
                <span>日期列（自然月）</span>
                <select
                  aria-label="日期列"
                  value={dateField}
                  disabled={loading}
                  onChange={(event) => setDateFieldChoice(event.target.value)}
                >
                  {dateColumns.length === 0 && <option value="">（无日期字段）</option>}
                  {dateColumns.map((name) => (
                    <option key={name} value={name}>{name}</option>
                  ))}
                </select>
              </label>
              <label className="deep-field">
                <span>本期月份（YYYY-MM）</span>
                <input
                  type="text"
                  inputMode="numeric"
                  aria-label="本期月份"
                  placeholder="例如 2026-02"
                  value={month}
                  disabled={loading}
                  onChange={(event) => setMonth(event.target.value)}
                />
              </label>
              <label className="deep-field">
                <span>对比方式</span>
                <select
                  aria-label="对比方式"
                  value={comparison}
                  disabled={loading}
                  onChange={(event) => setComparison(event.target.value as 'mom' | 'yoy')}
                >
                  <option value="mom">环比（上一个自然月）</option>
                  <option value="yoy">同比（上年同月）</option>
                </select>
              </label>
              <label className="deep-field">
                <span>聚合方式</span>
                <select
                  aria-label="聚合方式"
                  value={operation}
                  disabled={loading}
                  onChange={(event) => setOperationChoice(event.target.value as AnalysisOperation)}
                >
                  {operationOptions.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </label>
              <label className="deep-field">
                <span>数值指标</span>
                <select
                  aria-label="数值指标"
                  value={measure}
                  disabled={loading}
                  onChange={(event) => setMeasureChoice(event.target.value)}
                >
                  {operation === 'count' ? (
                    <>
                      <option value="">（统计全部行数）</option>
                      {columns
                        .filter((column) => column.name !== '')
                        .map((column) => (
                          <option key={column.name} value={column.name}>
                            {column.name}（非空值数）
                          </option>
                        ))}
                    </>
                  ) : (
                    numberColumns.map((name) => (
                      <option key={name} value={name}>{name}</option>
                    ))
                  )}
                </select>
              </label>
              <label className="deep-field">
                <span>变化贡献拆分维度（可选）</span>
                <select
                  aria-label="变化贡献拆分维度"
                  value={dimension}
                  disabled={loading}
                  onChange={(event) => setDimensionChoice(event.target.value)}
                >
                  <option value="">不拆分（仅整体环比 / 同比）</option>
                  {dimensionColumns.map((name) => (
                    <option key={name} value={name}>{name}</option>
                  ))}
                </select>
              </label>
            </div>
            {dimension && (
              <p className="small-text deep-form-hint">
                选择拆分维度后调用“变化贡献”，仅支持合计（SUM）与计数（COUNT）；结果说明各项如何组成净变化，不证明因果原因。
              </p>
            )}
            <div className="deep-analysis-actions">
              <button type="submit" className="btn btn-primary" disabled={loading || !dateField}>
                <BarChart3 size={15} />
                {loading
                  ? '正在计算…'
                  : dimension
                    ? '计算变化贡献'
                    : comparison === 'mom'
                      ? '计算环比'
                      : '计算同比'}
              </button>
            </div>
          </form>

          {error && (
            <div className="banner banner-danger" role="alert">
              <AlertCircle size={17} />
              <div className="banner-body">
                <div className="banner-title">
                  深度分析未成功
                  <span className="code-pill">{error.code}</span>
                  {error.httpStatus ? <span className="muted-tag">HTTP {error.httpStatus}</span> : null}
                </div>
                <p>{error.message}</p>
              </div>
            </div>
          )}

          {comparisonResult && (
            <div className="deep-analysis-result">
              <div className="deep-result-source small-text">
                来源：{comparisonResult.source}
                {comparisonResult.sheet ? ` · 工作表 ${comparisonResult.sheet}` : ''}
                {' · '}
                {comparisonResult.scope.month} 对比 {comparisonResult.baseline.start.slice(0, 7)}
                （{comparisonResult.scope.comparison === 'yoy' ? '同比' : '环比'}）
              </div>
              <ComparisonSummary result={comparisonResult} />
              <SqlDetails statements={comparisonResult.sql_statements} />
            </div>
          )}

          {contributionResult && (
            <div className="deep-analysis-result">
              <div className="deep-result-source small-text">
                来源：{contributionResult.source}
                {contributionResult.sheet ? ` · 工作表 ${contributionResult.sheet}` : ''}
                {' · '}
                按 {contributionResult.scope.dimension} 拆解{' '}
                {contributionResult.scope.month} 对比{' '}
                {contributionResult.baseline.start.slice(0, 7)}（
                {contributionResult.scope.comparison === 'yoy' ? '同比' : '环比'}）
              </div>
              <ComparisonSummary result={contributionResult} />
              <p className="deep-analysis-note">
                以下结果仅说明各项如何组成净变化，不证明因果原因。
              </p>
              {contributionResult.rows.length === 0 ? (
                <p className="small-text">当前条件下没有可拆分的分组明细。</p>
              ) : (
                <>
                  {contributionChartSpec && (
                    <div className="deep-contribution-chart">
                      <div className="section-label">各维度变化量（差值图）</div>
                      <ChartPanel spec={contributionChartSpec} kind="difference" />
                    </div>
                  )}
                  <div className="table-scroll deep-contribution-table">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>{contributionResult.scope.dimension}</th>
                          <th>基期</th>
                          <th>本期</th>
                          <th>变化量</th>
                          <th>贡献率</th>
                        </tr>
                      </thead>
                      <tbody>
                        {contributionResult.rows.map((row, rowIndex) => (
                          <tr key={rowIndex}>
                            <td>{formatDimensionValue(row[0])}</td>
                            <td className={row[1] === null ? 'null-cell' : ''}>{formatMetricValue(row[1])}</td>
                            <td className={row[2] === null ? 'null-cell' : ''}>{formatMetricValue(row[2])}</td>
                            <td className={row[3] === null ? 'null-cell' : 'num-cell mono'}>
                              {formatMetricValue(row[3])}
                            </td>
                            <td className={row[4] === null ? 'null-cell' : 'num-cell mono'}>
                              {row[4] === null ? '—' : formatRate(typeof row[4] === 'number' ? row[4] : Number(row[4]))}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              <SqlDetails statements={contributionResult.sql_statements} />
            </div>
          )}
        </div>
      )}
    </section>
  );
}
