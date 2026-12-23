import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  Copy,
  Database,
  FileSpreadsheet,
  Lock,
  Upload,
} from 'lucide-react';
import { getOverview } from '../api/history';
import type { ColumnType, FileInfo, Overview } from '../types';
import { formatCellValue } from '../utils/chartUtils';

interface OverviewViewProps {
  currentFile: FileInfo | null;
  sessionId: string | null;
  onNavigate: (tab: 'upload' | 'chat') => void;
}

const TYPE_INFO: Record<ColumnType, { label: string; capabilities: string }> = {
  string: {
    label: '文本 (string)',
    capabilities: '支持筛选、分组（GROUP BY）、去重计数',
  },
  number: {
    label: '数值 (number)',
    capabilities: '支持求和（SUM）、均值（AVG）、最值、排序与图表指标',
  },
  date: {
    label: '日期 (date)',
    capabilities: '支持时间范围筛选、按月/日聚合与折线趋势图',
  },
};

function fieldStats(field: Overview['fields'][number]) {
  if (field.distinct_count === 0) return '全列为空';
  if (field.role === 'date') return `${field.min} 至 ${field.max}`;
  if (field.role === 'measure' && field.mean != null) {
    return `${field.min} ~ ${field.max} · 均值 ${formatCellValue(field.mean)}`;
  }
  return `${field.distinct_count.toLocaleString('zh-CN')} 个不同值`;
}

export function OverviewView({ currentFile, sessionId, onNavigate }: OverviewViewProps) {
  const [copied, setCopied] = useState(false);
  const [profile, setProfile] = useState<Overview | null>(null);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const fileId = currentFile?.file_id;
  useEffect(() => {
    if (!fileId) return;
    let ignore = false;
    setProfile(null);
    setError('');
    void getOverview(sessionId, fileId).then(result => {
      if (ignore) return;
      if (!result.ok) setError(result.error.message);
      else if (result.data.file_id === fileId && Array.isArray(result.data.fields)) setProfile(result.data);
      else setError('概览与当前文件不匹配，请重试。');
    });
    return () => { ignore = true; };
  }, [sessionId, fileId, retry]);

  if (!currentFile) {
    return (
      <div className="page-container">
        <div className="page-header">
          <h1>数据概览</h1>
        </div>
        <div className="card empty-state-card">
          <Database size={40} className="empty-icon" />
          <h2>尚未上传数据文件</h2>
          <p className="small-text">
            请先上传 CSV 或 Excel (.xlsx) 文件，查看字段含义、分布和数据质量。
          </p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate('upload')}
          >
            <Upload size={16} />
            前往上传数据
          </button>
        </div>
      </div>
    );
  }

  const copyId = async () => {
    try {
      await navigator.clipboard.writeText(currentFile.file_id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors in restricted environments
    }
  };

  const countByType = currentFile.columns.reduce(
    (acc, col) => {
      acc[col.type] = (acc[col.type] || 0) + 1;
      return acc;
    },
    {} as Record<string, number>,
  );

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1>数据概览</h1>
          <p className="page-subtitle">
            中文释义根据列名和类型推断。提问时使用原列名，便于核对结果。
          </p>
        </div>
        <div className="header-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => onNavigate('upload')}
          >
            更换文件
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onNavigate('chat')}
          >
            去提问分析
            <ArrowRight size={16} />
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">当前文件</div>
          <div className="kpi-value kpi-value-sm" title={currentFile.filename}>
            <FileSpreadsheet size={18} className="icon-blue" />
            <span>{currentFile.filename}</span>
          </div>
          <div className="kpi-sub">
            file_id: <code className="mono">{currentFile.file_id.slice(0, 14)}…</code>
            <button
              type="button"
              className="icon-btn-inline"
              onClick={() => void copyId()}
              title="复制完整 file_id"
            >
              {copied ? <Check size={13} /> : <Copy size={13} />}
            </button>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">数据行数</div>
          <div className="kpi-value">{currentFile.row_count.toLocaleString('zh-CN')}</div>
          <div className="kpi-sub">{profile ? `整行重复 ${profile.duplicate_count} 行` : '原表记录数'}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">字段总数</div>
          <div className="kpi-value">{currentFile.columns.length}</div>
          <div className="kpi-sub">
            文本 {countByType.string || 0} · 数值 {countByType.number || 0} · 日期{' '}
            {countByType.date || 0}
          </div>
        </div>
      </div>

      <section className="card overview-summary" aria-live="polite">
        <h2>这张表记录了什么</h2>
        {error ? (
          <div role="alert" className="small-text">
            {error} 仍可查看原始字段。{' '}
            <button type="button" className="link-inline" onClick={() => setRetry(n => n + 1)}>重新分析</button>
          </div>
        ) : <p>{profile?.summary ?? '正在统计字段分布、缺失值和重复记录…'}</p>}
      </section>

      {currentFile.warnings.length > 0 && (
        <div className="banner banner-warning" style={{ marginBottom: 20 }}>
          <AlertTriangle size={18} />
          <div className="banner-body">
            <div className="banner-title">数据解析提醒</div>
            <ul className="warning-list">
              {currentFile.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="card">
        <div className="card-head-row">
          <h2>字段清单（{currentFile.columns.length} 列）</h2>
          <span className="muted-tag">统计时排除空值</span>
        </div>
        <div className="table-scroll">
          <table className="data-table profile-table">
            <thead>
              <tr>
                <th>原列名与中文释义</th>
                <th>类型</th>
                <th>字段说明</th>
                {profile && <><th>取值概况</th><th>数值分布</th><th>缺失</th></>}
              </tr>
            </thead>
            <tbody>
              {currentFile.columns.map((col, idx) => {
                const field = profile?.fields[idx];
                const info = TYPE_INFO[col.type] ?? {
                  label: col.type,
                  capabilities: '基础筛选与展示',
                };
                const histogram = field?.histogram ?? [];
                const histogramMax = Math.max(0, ...histogram.map((bin) => bin.count));
                return (
                  <tr key={col.name}>
                    <td>
                      <strong>{col.name}</strong>
                      {field?.label_zh && field.label_zh !== col.name && (
                        <div className="small-text">{field.label_zh}</div>
                      )}
                    </td>
                    <td>
                      <span className={`type-badge type-${col.type}`}>{info.label}</span>
                    </td>
                    <td className="small-text">{field?.description ?? info.capabilities}</td>
                    {field && <>
                      <td>{fieldStats(field)}</td>
                      <td>
                        {histogram.length > 0 && histogramMax > 0 ? (
                          <div
                            className="mini-histogram"
                            aria-label={`${col.name} 数值分布直方图`}
                          >
                            {histogram.map((bin, binIndex) => (
                              <span
                                key={binIndex}
                                className="mini-histogram-bar"
                                style={{
                                  height: `${Math.max(6, Math.round((bin.count / histogramMax) * 100))}%`,
                                }}
                                title={`${bin.lower} ~ ${bin.upper}：${bin.count} 行`}
                              />
                            ))}
                          </div>
                        ) : (
                          <span className="muted-cell">—</span>
                        )}
                      </td>
                      <td className={field.missing_count ? 'missing-count' : 'muted-cell'}>
                        {field.missing_count ? `${field.missing_count}（${(field.missing_rate * 100).toFixed(1)}%）` : '0'}
                      </td>
                    </>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card privacy-card">
        <Lock size={18} className="icon-blue" />
        <div>
          <h3>本地优先与最小出站边界</h3>
          <p className="small-text">
            数据明细与 DuckDB 查询执行均在你的本机完成。使用云端 LLM 生成分析计划或 SQL
            时，系统仅发送用户提问、表名（<code>sales</code>
            ）、上方字段名与类型以及已确认口径，<strong>不发送原始数据行或查询结果</strong>
            。字段名与问题本身仍可能含敏感业务词，演示建议使用脱敏或模拟数据。
          </p>
        </div>
      </div>
    </div>
  );
}
