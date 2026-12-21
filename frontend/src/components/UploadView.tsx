import { useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  Loader2,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react';
import type { ApiErrorResponse, FileInfo } from '../types';

interface UploadViewProps {
  demoMode: boolean;
  currentFile: FileInfo | null;
  uploading: boolean;
  uploadError: ApiErrorResponse | null;
  onUploadFile: (file: File) => Promise<void>;
  onLoadDemoSample: () => Promise<void>;
  onLoadDemoTimeSample: () => Promise<void>;
  onNavigate: (tab: 'overview' | 'chat') => void;
}

const MAX_MB = 10;
const MAX_BYTES = MAX_MB * 1024 * 1024;

const TYPE_LABEL: Record<string, string> = {
  string: '文本',
  number: '数值',
  date: '日期',
};

export function UploadView({
  demoMode,
  currentFile,
  uploading,
  uploadError,
  onUploadFile,
  onLoadDemoSample,
  onLoadDemoTimeSample,
  onNavigate,
}: UploadViewProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [clientWarning, setClientWarning] = useState<string | null>(null);

  const handleSelectedFile = async (file: File | undefined) => {
    if (!file || uploading) {
      return;
    }
    setClientWarning(null);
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
      <div className="page-header">
        <div>
          <h1>上传数据</h1>
          <p className="page-subtitle">
            上传一张单表 CSV（销售订单或时间统计等），系统在本地内存 DuckDB 中解析字段与类型，不向云端发送原始数据行。
          </p>
        </div>
        {demoMode && (
          <div className="header-actions">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={uploading}
              onClick={() => void onLoadDemoSample()}
            >
              <Sparkles size={16} />
              载入销售样例
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={uploading}
              onClick={() => void onLoadDemoTimeSample()}
            >
              <Sparkles size={16} />
              载入时间样例
            </button>
          </div>
        )}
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
            accept=".csv,text/csv"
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
            {uploading ? '正在解析 CSV 并识别字段类型…' : '拖入 CSV 文件，或点击选择'}
          </div>
          <p className="dropzone-desc">
            仅支持单文件 CSV（UTF-8 / GBK，第一行为表头，英文逗号分隔）· 单文件上限 10 MB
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
            <ShieldCheck size={14} /> CSV 保存在后端存储目录，Agent 会话可在重启后恢复
          </span>
          <span>
            <Database size={14} /> 替换新文件会清空上一份查询结果与待确认澄清；上传失败不影响原文件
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
                  列 · 本地视图 <code>sales</code> · ID{' '}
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
      ) : (
        <div className="card empty-guide-card">
          <h3>快速开始指南</h3>
          <ol className="guide-steps">
            <li>
              上传 <code>data/sample_sales.csv</code>（销售订单）或 <code>data/sample_time.csv</code>
              （起止时间），也可以上传你自己的单表 CSV。
            </li>
            <li>在“数据概览”确认系统推断的文本、数值、日期字段类型及任何解析警告。</li>
            <li>
              进入“对话分析”选择 Agent 工具分析或经典 SQL 问答；需要时先确认口径，再查看表格、ECharts
              图表与只读 SQL 依据。
            </li>
          </ol>
        </div>
      )}
    </div>
  );
}
