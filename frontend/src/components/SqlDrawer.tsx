import { useEffect, useState } from 'react';
import { Check, Code2, Copy, FileSpreadsheet, ShieldCheck, X } from 'lucide-react';
import type { SqlDrawerPayload } from '../types';
import { tokenizeSqlLine } from '../utils/chartUtils';
import { clarificationKeyLabel, clarificationValueLabel } from '../utils/clarification';

interface SqlDrawerProps {
  payload: SqlDrawerPayload | null;
  onClose: () => void;
}

export function SqlDrawer({ payload, onClose }: SqlDrawerProps) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!payload) {
      return;
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [payload, onClose]);

  if (!payload) {
    return null;
  }

  const lines = payload.sql.replace(/\r\n/g, '\n').split('\n');

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(payload.sql);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="sql-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="SQL 审计抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-header">
          <div className="drawer-title">
            <Code2 size={18} className="icon-blue" />
            <span>SQL 执行依据</span>
            <span className="status-pill status-pill-ok">
              <ShieldCheck size={13} /> 只读校验通过
            </span>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="关闭 SQL 抽屉"
          >
            <X size={18} />
          </button>
        </div>

        <div className="drawer-content">
          <div className="drawer-meta-card">
            <div className="drawer-meta-row">
              <span className="drawer-meta-label">对应提问</span>
              <span className="drawer-meta-value">{payload.question}</span>
            </div>
            <div className="drawer-meta-row">
              <span className="drawer-meta-label">数据来源</span>
              <span className="drawer-meta-value">
                <FileSpreadsheet size={14} className="icon-blue" /> {payload.source}（视图{' '}
                <code>sales</code> · 返回 {payload.rowCount} 行）
              </span>
            </div>
            {Object.keys(payload.clarifications).length > 0 && (
              <div className="drawer-meta-row">
                <span className="drawer-meta-label">已确认口径</span>
                <div className="evidence-tags">
                  {Object.entries(payload.clarifications).map(([k, v]) => (
                    <span key={k} className="evidence-pill">
                      {clarificationKeyLabel(k)}：{clarificationValueLabel(k, v)}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {payload.filters.length > 0 && (
              <div className="drawer-meta-row">
                <span className="drawer-meta-label">筛选条件</span>
                <div className="evidence-tags">
                  {payload.filters.map((f, i) => (
                    <code key={i} className="filter-pill mono">
                      {f}
                    </code>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="sql-code-head">
            <span>实际执行的 DuckDB 只读 SQL</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleCopy()}>
              {copied ? <Check size={14} /> : <Copy size={14} />}
              {copied ? '已复制' : '复制 SQL'}
            </button>
          </div>

          <div className="sql-editor" role="region" aria-label="SQL 语句代码">
            <div className="sql-gutter" aria-hidden="true">
              {lines.map((_, idx) => (
                <div key={idx}>{idx + 1}</div>
              ))}
            </div>
            <pre className="sql-code">
              {lines.map((line, idx) => (
                <div key={idx} className="sql-line">
                  {line.length === 0 ? (
                    ' '
                  ) : (
                    tokenizeSqlLine(line).map((tok, tIdx) => (
                      <span key={tIdx} className={`sql-tok-${tok.type}`}>
                        {tok.text}
                      </span>
                    ))
                  )}
                </div>
              ))}
            </pre>
          </div>

          <div className="drawer-footnote">
            说明：该语句经过后端 <code>PolicyWarden</code> 语法树静态校验（单条只读查询，含 WITH … SELECT，无外部访问），并在
            DuckDB 只读事务（128 MB 内存 / 10 秒超时 / 最多 1000 行）中执行后回滚。前端不提供直接提交任意
            SQL 的入口。
          </div>
        </div>
      </aside>
    </div>
  );
}
