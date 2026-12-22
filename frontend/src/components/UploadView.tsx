import { useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  Loader2,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import type { HistorySummary } from '../api/history';
import type { ApiErrorResponse, FileInfo } from '../types';

interface UploadViewProps {
  currentFile: FileInfo | null;
  uploading: boolean;
  uploadError: ApiErrorResponse | null;
  historySessions: HistorySummary[];
  historyLoading: boolean;
  historyError: string | null;
  onRefreshHistory: () => void;
  onOpenHistory: (id: string) => void;
  onUploadFile: (file: File) => Promise<void>;
  onNavigate: (tab: 'overview' | 'chat') => void;
}

const MAX_MB = 100;
const MAX_BYTES = MAX_MB * 1024 * 1024;
const MAX_DATA_TABLES = 20;

const TYPE_LABEL: Record<string, string> = {
  string: '文本',
  number: '数值',
  date: '日期',
};

interface UploadHistoryItem {
  file: FileInfo & { available: boolean; message: string };
  sessionId: string;
  updatedAt: string;
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function UploadView({
  currentFile,
  uploading,
  uploadError,
  historySessions,
  historyLoading,
  historyError,
  onRefreshHistory,
  onOpenHistory,
  onUploadFile,
  onNavigate,
}: UploadViewProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [clientWarning, setClientWarning] = useState<string | null>(null);

  const uploadHistory = useMemo(() => {
    const records = new Map<string, UploadHistoryItem>();
    for (const session of historySessions) {
      for (const file of session.files ?? [session.file]) {
        const previous = records.get(file.file_id);
        if (!previous || Date.parse(session.updated_at) > Date.parse(previous.updatedAt)) {
          records.set(file.file_id, {
            file,
            sessionId: session.session_id,
            updatedAt: session.updated_at,
          });
        }
      }
    }
    return [...records.values()].sort(
      (a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt),
    );
  }, [historySessions]);

  const handleSelectedFile = async (file: File | undefined) => {
    if (!file || uploading) {
      return;
    }
    setClientWarning(null);
    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      setClientWarning('仅支持 .csv 或 .xlsx 文件，请重新选择。');
      return;
    }
    if (file.size > MAX_BYTES) {
      setClientWarning(
        `所选文件大小约 ${(file.size / 1024 / 1024).toFixed(2)} MB，超过 ${MAX_MB} MB 上限；仍可尝试提交以验证服务端拦截，或拆分后重新上传。`,
      );
    }
    await onUploadFile(file);
  };

  const onDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files?.[0];
    void handleSelectedFile(file);
  };

  return (
    <div className="page-container">
      <div className="page-header upload-header">
        <div>
          <h1>上传数据</h1>
          <p className="page-subtitle">
            上传 CSV 或 Excel (.xlsx) 文件，系统在本地解析字段与类型。单次上传上限 {MAX_MB} MB，
            单个会话累计不超过 {MAX_MB} MB 且最多 {MAX_DATA_TABLES} 个数据表。
          </p>
        </div>
        <div className="upload-header-actions">
          <details className="help-popover">
            <summary className="help-toggle" aria-label="快速开始指南" title="快速开始指南">
              ?
            </summary>
            <div className="help-panel">
              <h3>快速开始指南</h3>
              <ol className="guide-steps">
                <li>
                  上传 <code>data/sample_sales.csv</code>（销售订单）或 <code>data/sample_time.csv</code>
                  （起止时间），也可以上传你自己的 CSV / Excel (.xlsx) 文件。
                </li>
                <li>在“数据概览”确认系统推断的文本、数值、日期字段类型及任何解析警告。</li>
                <li>
                  进入“对话分析”选择 Agent 工具分析或经典 SQL 问答；需要时先确认口径，再查看表格、ECharts
                  图表与只读 SQL 依据。
                </li>
                <li>
                  单个会话可添加多个数据表，累计不超过 {MAX_MB} MB 且最多 {MAX_DATA_TABLES} 个数据表。
                </li>
              </ol>
            </div>
          </details>
        </div>
      </div>

      <div className="card">
        <div
          className={`dropzone ${dragging ? 'dropzone-active' : ''} ${uploading ? 'dropzone-busy' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          onClick={() => {
            if (!uploading) {
              inputRef.current?.click();
            }
          }}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if ((e.key === 'Enter' || e.key === ' ') && !uploading) {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = '';
              void handleSelectedFile(file);
            }}
          />
          <div className="dropzone-icon">
            {uploading ? <Loader2 size={28} className="spin" /> : <Upload size={28} />}
          </div>
          <div className="dropzone-title">
            {uploading ? '正在解析 CSV / Excel 并识别字段类型…' : '拖入 CSV / Excel 文件，或点击选择'}
          </div>
          <p className="dropzone-desc">
            支持 CSV 与 Excel (.xlsx)，第一行为表头 · 单次上传上限 {MAX_MB} MB · 单会话累计{' '}
            {MAX_MB} MB / 最多 {MAX_DATA_TABLES} 个数据表
          </p>
          <button
            type="button"
            className="btn btn-primary"
            disabled={uploading}
            onClick={(e) => {
              e.stopPropagation();
              inputRef.current?.click();
            }}
          >
            {uploading ? '解析中…' : currentFile ? '上传新文件替换' : '选择文件'}
          </button>
        </div>

        <div className="upload-rules">
          <span>
            <ShieldCheck size={14} /> 文件保存在后端存储目录，Agent 会话可在重启后恢复
          </span>
          <span>
            <Database size={14} /> 替换新文件会清空上一份查询结果与待确认澄清；上传失败不影响原文件
          </span>
          <span>
            <FileSpreadsheet size={14} /> Excel 默认读取第一张可见工作表
          </span>
        </div>

        {clientWarning && (
          <div className="banner banner-warning" style={{ marginTop: 14 }}>
            <AlertTriangle size={16} />
            <span>{clientWarning}</span>
          </div>
        )}

        {uploadError && (
          <div className="banner banner-danger" role="alert" style={{ marginTop: 14 }}>
            <AlertCircle size={18} />
            <div className="banner-body">
              <div className="banner-title">
                上传未成功
                <span className="code-pill">{uploadError.code}</span>
                {uploadError.httpStatus ? (
                  <span className="muted-tag">HTTP {uploadError.httpStatus}</span>
                ) : null}
              </div>
              <p>{uploadError.message}</p>
              {currentFile && (
                <p className="banner-note">
                  原有数据 <strong>{currentFile.filename}</strong> 仍保持有效，可继续用于分析。
                </p>
              )}
            </div>
          </div>
        )}
      </div>

      {currentFile ? (
        <div className="card file-summary-card">
          <div className="file-summary-head">
            <div className="file-summary-title">
              <FileSpreadsheet size={20} className="icon-blue" />
              <div>
                <h2>已载入文件：{currentFile.filename}</h2>
                <p className="small-text">
                  {currentFile.row_count.toLocaleString('zh-CN')} 行 · {currentFile.columns.length}{' '}
                  列
                  {currentFile.format ? ` · ${currentFile.format === 'xlsx' ? 'Excel' : 'CSV'}` : ''}
                  {currentFile.sheet ? ` · 工作表 ${currentFile.sheet}` : ''} · 本地视图{' '}
                  <code>sales</code> · ID{' '}
                  <code className="mono">{currentFile.file_id.slice(0, 12)}…</code>
                </p>
              </div>
            </div>
            <span className="status-pill status-pill-ok">
              <CheckCircle2 size={14} /> 已就绪
            </span>
          </div>

          {currentFile.warnings.length > 0 && (
            <div className="banner banner-warning" style={{ marginTop: 14 }}>
              <AlertTriangle size={18} />
              <div className="banner-body">
                <div className="banner-title">解析提示（文件已成功载入）</div>
                <ul className="warning-list">
                  {currentFile.warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          <div className="schema-preview">
            <div className="section-label">字段预览（按表头顺序）</div>
            <div className="field-chip-grid">
              {currentFile.columns.map((col) => (
                <div key={col.name} className="field-chip">
                  <span className="field-chip-name">{col.name}</span>
                  <span className={`type-badge type-${col.type}`}>
                    {TYPE_LABEL[col.type] ?? col.type}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="card-footer-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onNavigate('overview')}
            >
              查看完整数据概览
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate('chat')}
            >
              开始对话分析
              <ArrowRight size={16} />
            </button>
          </div>
        </div>
      ) : null}

      <section className="card upload-history">
        <div className="card-head-row upload-history-head">
          <div>
            <h2>历史上传的数据</h2>
            <p className="small-text">来自历史会话的关联文件，点击可直接打开对应会话继续分析。</p>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={historyLoading}
            onClick={onRefreshHistory}
          >
            {historyLoading ? '读取中…' : '刷新'}
          </button>
        </div>

        {historyError && (
          <div className="banner banner-danger" role="alert">
            <AlertCircle size={16} />
            <span>{historyError}</span>
          </div>
        )}

        {historyLoading && uploadHistory.length === 0 && (
          <p className="small-text">正在读取历史上传的数据…</p>
        )}

        {!historyLoading && !historyError && uploadHistory.length === 0 && (
          <div className="upload-history-empty">
            暂无历史上传的数据。上传文件并关联到会话后，会显示在这里。
          </div>
        )}

        {uploadHistory.length > 0 && (
          <ul className="upload-history-list">
            {uploadHistory.map((item) => (
              <li key={item.file.file_id}>
                <button
                  type="button"
                  className="upload-history-item"
                  disabled={historyLoading}
                  onClick={() => onOpenHistory(item.sessionId)}
                >
                  <span className="upload-history-icon">
                    <FileSpreadsheet size={18} />
                  </span>
                  <span className="upload-history-main">
                    <strong>{item.file.filename}</strong>
                    <span className="small-text">
                      {item.file.row_count.toLocaleString('zh-CN')} 行 ·{' '}
                      {item.file.columns.length} 列 · {formatUpdatedAt(item.updatedAt)}
                    </span>
                    {!item.file.available && (
                      <span className="upload-history-unavailable">
                        {item.file.message || '文件当前不可用'}
                      </span>
                    )}
                  </span>
                  <span className="upload-history-action">
                    打开会话 <ArrowRight size={14} />
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
