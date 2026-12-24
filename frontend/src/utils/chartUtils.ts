import type { CellValue, ChartKind, ChartResultHint, ChartSeriesData } from '../types';

export type { ChartKind } from '../types';

export type ChartSeries = ChartSeriesData;

export interface ChartSpec {
  recommended: ChartKind;
  available: ChartKind[];
  xAxisName: string;
  categories: string[];
  series: ChartSeries[];
  difference?: ChartSeries;
  note?: string;
}

export interface KpiSummary {
  label: string;
  value: string;
  secondaryLabel?: string;
  secondaryValue?: string;
}

const NUMERIC_STR_RE = /^-?\d+(?:\.\d+)?$/;
const DATE_VALUE_RE =
  /^(?:\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?(?:[T ]\d{2}:\d{2}(?::\d{2})?)?|\d{4}年\d{1,2}月(?:\d{1,2}日)?|\d{1,2}月|\d{4}[- ]?Q[1-4])$/;
const TIME_COL_HINT_RE = /(?:日期|月份|年月|时间|周|季度|年|date|month|time|day|week|quarter|year)/i;

export function toNumericValue(value: CellValue): number | null {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed || !NUMERIC_STR_RE.test(trimmed)) {
      return null;
    }
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function isNumericColumn(rows: CellValue[][], colIndex: number): boolean {
  let nonNullCount = 0;
  for (const row of rows) {
    const val = row[colIndex];
    if (val === null || val === undefined || val === '') {
      continue;
    }
    nonNullCount += 1;
    if (toNumericValue(val) === null) {
      return false;
    }
  }
  return nonNullCount > 0;
}

export function formatTimeCategory(raw: CellValue): string {
  if (raw === null || raw === undefined) {
    return '空值';
  }
  const str = String(raw).trim();
  // DuckDB DATE_TRUNC('month', ...) returns ISO timestamps like 2026-01-01T00:00:00
  const monthMidnight = str.match(/^(\d{4}-\d{2})-01[T ]00:00:00(?:\.0+)?$/);
  if (monthMidnight) {
    return monthMidnight[1];
  }
  const dayMidnight = str.match(/^(\d{4}-\d{2}-\d{2})[T ]00:00:00(?:\.0+)?$/);
  if (dayMidnight) {
    return dayMidnight[1];
  }
  return str;
}

function looksLikeTimeDimension(colName: string, values: CellValue[]): boolean {
  const nonEmpty = values
    .filter((v) => v !== null && v !== undefined && String(v).trim() !== '')
    .map((v) => String(v).trim());
  if (nonEmpty.length === 0) {
    return false;
  }
  const matchCount = nonEmpty.filter((v) => DATE_VALUE_RE.test(v)).length;
  if (matchCount / nonEmpty.length >= 0.8) {
    return true;
  }
  return TIME_COL_HINT_RE.test(colName) && matchCount / nonEmpty.length >= 0.5;
}

export function inferChartSpec(
  columns: string[],
  rows: CellValue[][],
  hintChartType?: ChartKind | 'table' | null,
  valueShape = false,
  allowSingle = false,
): ChartSpec | null {
  if (hintChartType === 'table' || hintChartType === 'difference') {
    return null;
  }
  if (columns.length < 2 || rows.length < (allowSingle ? 1 : 2) || rows.length > 50) {
    return null;
  }

  if (valueShape) {
    const valueIdx = columns.length - 1;
    if (columns[valueIdx].toLowerCase() !== 'value' || !isNumericColumn(rows, valueIdx)) {
      return null;
    }
    const dimensionMeta = columns
      .slice(0, valueIdx)
      .map((_, idx) => ({
        idx,
        isTime: looksLikeTimeDimension(columns[idx], rows.map((row) => row[idx])),
      }));
    const categories = rows.map((row) =>
      dimensionMeta
        .map(({ idx, isTime }) => {
          const raw = row[idx];
          if (isTime) {
            return formatTimeCategory(raw);
          }
          return raw === null || raw === undefined ? '空值' : String(raw);
        })
        .join(' · '),
    );
    const singleTime = dimensionMeta.length === 1 && dimensionMeta[0].isTime;
    const values = rows.map((row) => toNumericValue(row[valueIdx]));
    const canPie = hintChartType === 'pie' && !singleTime && categories.length <= 12
      && values.every((value) => value !== null && value >= 0);
    const baseAvailable: ChartKind[] = canPie
      ? ['pie', 'bar', 'horizontalBar']
      : singleTime ? ['line', 'bar'] : ['bar', 'horizontalBar'];
    const baseRecommended: ChartKind = canPie
      ? 'pie'
      : singleTime
        ? 'line'
        : categories.length > 8 || categories.some((label) => label.length > 20)
          ? 'horizontalBar'
          : 'bar';
    const recommended = hintChartType && baseAvailable.includes(hintChartType)
      ? hintChartType
      : baseRecommended;
    const available = [recommended, ...baseAvailable.filter((kind) => kind !== recommended)];
    return {
      recommended,
      available,
      xAxisName: columns.slice(0, valueIdx).join(' · '),
      categories,
      series: [
        {
          name: columns[valueIdx],
          values,
        },
      ],
    };
  }

  // First column is the candidate dimension (categorical or time)
  const numericIndices: number[] = [];
  for (let i = 1; i < columns.length; i += 1) {
    if (isNumericColumn(rows, i)) {
      numericIndices.push(i);
    }
  }

  if (numericIndices.length === 0) {
    return null;
  }

  // Cap series to 4 to keep charts legible, but tell the user about the cap.
  const chosenMetrics = numericIndices.slice(0, 4);
  const rawXValues = rows.map((row) => row[0]);
  const isTime = looksLikeTimeDimension(columns[0], rawXValues);
  const categories = rows.map((row) =>
    isTime ? formatTimeCategory(row[0]) : row[0] === null ? '空值' : String(row[0]),
  );

  const series: ChartSeries[] = chosenMetrics.map((idx) => ({
    name: columns[idx],
    values: rows.map((row) => toNumericValue(row[idx])),
  }));

  const canPie = hintChartType === 'pie' && !isTime && series.length === 1
    && categories.length <= 12
    && series[0].values.every((value) => value !== null && value >= 0);
  const baseAvailable: ChartKind[] = canPie
    ? ['pie', 'bar', 'horizontalBar']
    : isTime ? ['line', 'bar'] : ['bar', 'horizontalBar'];
  const baseRecommended: ChartKind = canPie
    ? 'pie'
    : isTime
      ? 'line'
      : categories.length > 8 || categories.some((label) => label.length > 20)
        ? 'horizontalBar'
        : 'bar';
  const recommended = hintChartType && baseAvailable.includes(hintChartType)
    ? hintChartType
    : baseRecommended;
  const available = [recommended, ...baseAvailable.filter((kind) => kind !== recommended)];
  const note = numericIndices.length > 4
    ? '图表仅展示前 4 个数值列，完整结果见数据表。'
    : undefined;

  return {
    recommended,
    available,
    xAxisName: columns[0],
    categories,
    series,
    ...(note ? { note } : {}),
  };
}

export function chartSpecFromHint(hint?: ChartResultHint | null): ChartSpec | null {
  if (!hint || !Array.isArray(hint.categories) || hint.categories.length === 0) {
    return null;
  }
  if (!Array.isArray(hint.series) || hint.series.length === 0) {
    return null;
  }
  if (hint.kind === 'difference' && !hint.difference) {
    return null;
  }
  const available: ChartKind[] = hint.available?.length ? [...hint.available] : [hint.kind];
  if (available.length === 0) {
    available.push(hint.kind);
  }
  const recommended = available.includes(hint.kind) ? hint.kind : available[0];
  const normalized = [recommended, ...available.filter((kind) => kind !== recommended)];
  const values = (series: ChartSeriesData) => series.values.map((value) =>
    typeof value === 'number' && Number.isFinite(value) ? value : null,
  );
  return {
    recommended,
    available: normalized,
    xAxisName: hint.x_axis_name ?? '',
    categories: hint.categories.map((category) => String(category)),
    series: hint.series.map((series) => ({ name: series.name, values: values(series) })),
    difference: hint.difference
      ? { name: hint.difference.name, values: values(hint.difference) }
      : undefined,
    note: hint.note,
  };
}

export function formatCellValue(value: CellValue): string {
  if (value === null || value === undefined) {
    return '—';
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      return String(value);
    }
    return Number.isInteger(value)
      ? value.toLocaleString('zh-CN')
      : value.toLocaleString('zh-CN', { maximumFractionDigits: 4 });
  }
  if (typeof value === 'boolean') {
    return value ? '是' : '否';
  }
  // Keep high-precision numeric strings verbatim so we never silently round them
  return formatTimeCategory(value);
}

export function inferKpiSummary(columns: string[], rows: CellValue[][]): KpiSummary | null {
  if (rows.length !== 1) {
    return null;
  }
  if (columns.length === 1) {
    return {
      label: columns[0],
      value: formatCellValue(rows[0][0]),
    };
  }
  if (columns.length === 2 && toNumericValue(rows[0][1]) !== null) {
    return {
      label: columns[1],
      value: formatCellValue(rows[0][1]),
      secondaryLabel: columns[0],
      secondaryValue: formatCellValue(rows[0][0]),
    };
  }
  return null;
}

export function extractFiltersFromSql(sql: string): string[] {
  if (!sql) {
    return [];
  }
  const normalized = sql.replace(/\s+/g, ' ').trim();
  const whereMatch = normalized.match(
    /\bWHERE\s+(.+?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bHAVING\b|\bLIMIT\b|;|$)/i,
  );
  if (!whereMatch) {
    return [];
  }
  const clause = whereMatch[1].trim();
  if (!clause) {
    return [];
  }
  // Split top-level AND conditions for readability while keeping BETWEEN intact
  const parts: string[] = [];
  let buffer = '';
  let depth = 0;
  let inSingleQuote = false;
  const tokens = clause.split(/(\bAND\b|\bBETWEEN\b|[()'])/i);
  let betweenGuard = false;
  for (const tok of tokens) {
    if (tok === "'") {
      inSingleQuote = !inSingleQuote;
      buffer += tok;
      continue;
    }
    if (!inSingleQuote) {
      if (tok === '(') {
        depth += 1;
      } else if (tok === ')') {
        depth = Math.max(0, depth - 1);
      } else if (/^BETWEEN$/i.test(tok) && depth === 0) {
        betweenGuard = true;
      } else if (/^AND$/i.test(tok) && depth === 0) {
        if (betweenGuard) {
          betweenGuard = false;
        } else {
          if (buffer.trim()) {
            parts.push(buffer.trim());
          }
          buffer = '';
          continue;
        }
      }
    }
    buffer += tok;
  }
  if (buffer.trim()) {
    parts.push(buffer.trim());
  }
  return parts;
}

export interface SqlToken {
  type: 'keyword' | 'function' | 'string' | 'number' | 'identifier' | 'plain';
  text: string;
}

const SQL_KEYWORDS = new Set([
  'SELECT',
  'FROM',
  'WHERE',
  'GROUP',
  'BY',
  'ORDER',
  'ASC',
  'DESC',
  'LIMIT',
  'OFFSET',
  'AS',
  'AND',
  'OR',
  'NOT',
  'IN',
  'IS',
  'NULL',
  'WITH',
  'HAVING',
  'DISTINCT',
  'CASE',
  'WHEN',
  'THEN',
  'ELSE',
  'END',
  'BETWEEN',
  'LIKE',
  'CAST',
  'OVER',
  'PARTITION',
  'ROWS',
  'UNBOUNDED',
  'PRECEDING',
  'CURRENT',
  'ROW',
  'FOLLOWING',
  'FILTER',
  'AT',
  'TIME',
  'ZONE',
  'DATE',
  'TIMESTAMP',
]);

const SQL_FUNCTIONS = new Set([
  'SUM',
  'COUNT',
  'AVG',
  'MIN',
  'MAX',
  'ROUND',
  'COALESCE',
  'DATE_TRUNC',
  'STRFTIME',
  'EXTRACT',
  'NULLIF',
  'LOWER',
  'UPPER',
  'TRY_CAST',
  'UNNEST',
  'RANGE',
  'DATE_DIFF',
  'EPOCH',
  'TIMEZONE',
  'REGEXP_MATCHES',
  'GREATEST',
  'LEAST',
]);

export function tokenizeSqlLine(line: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  const pattern = /('(?:''|[^'])*'|"(?:""|[^"])*"|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(line)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ type: 'plain', text: line.slice(lastIndex, match.index) });
    }
    const word = match[0];
    if (word.startsWith("'")) {
      tokens.push({ type: 'string', text: word });
    } else if (word.startsWith('"')) {
      tokens.push({ type: 'identifier', text: word });
    } else if (/^\d/.test(word)) {
      tokens.push({ type: 'number', text: word });
    } else {
      const upper = word.toUpperCase();
      if (SQL_KEYWORDS.has(upper)) {
        tokens.push({ type: 'keyword', text: word });
      } else if (SQL_FUNCTIONS.has(upper)) {
        tokens.push({ type: 'function', text: word });
      } else {
        tokens.push({ type: 'plain', text: word });
      }
    }
    lastIndex = match.index + word.length;
  }

  if (lastIndex < line.length) {
    tokens.push({ type: 'plain', text: line.slice(lastIndex) });
  }
  return tokens;
}

export function buildCsvContent(columns: string[], rows: CellValue[][]): string {
  const escapeCell = (val: CellValue): string => {
    if (val === null || val === undefined) {
      return '';
    }
    const text = String(val);
    if (/[",\r\n]/.test(text)) {
      return `"${text.replace(/"/g, '""')}"`;
    }
    return text;
  };
  const header = columns.map(escapeCell).join(',');
  const body = rows.map((row) => row.map(escapeCell).join(',')).join('\r\n');
  return `\uFEFF${header}\r\n${body}`;
}
