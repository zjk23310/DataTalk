import { useState } from 'react';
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
import type { ColumnType, FileInfo } from '../types';

interface OverviewViewProps {
  currentFile: FileInfo | null;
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

export function OverviewView({ currentFile, onNavigate }: OverviewViewProps) {
  const [copied, setCopied] = useState(false);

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
            请先上传一份 CSV 或 Excel (.xlsx) 销售订单表，系统将自动解析表头、字段类型与数据行数。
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
            按原始列顺序展示字段结构。向云端模型仅发送表名、字段名与类型，不发送明细数据行。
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
          <div className="kpi-sub">已入本地内存 DuckDB 视图 sales</div>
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
          <span className="muted-tag">表名：sales</span>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th style={{ width: 64 }}>序号</th>
                <th>字段名</th>
                <th style={{ width: 150 }}>推断类型</th>
                <th>支持的分析操作</th>
              </tr>
            </thead>
            <tbody>
              {currentFile.columns.map((col, idx) => {
                const info = TYPE_INFO[col.type] ?? {
                  label: col.type,
                  capabilities: '基础筛选与展示',
                };
                return (
                  <tr key={col.name}>
                    <td className="mono muted-cell">{idx + 1}</td>
                    <td>
                      <strong>{col.name}</strong>
                    </td>
                    <td>
                      <span className={`type-badge type-${col.type}`}>{info.label}</span>
                    </td>
                    <td className="small-text">{info.capabilities}</td>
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
