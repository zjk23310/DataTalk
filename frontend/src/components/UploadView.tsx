import { useEffect, useMemo, useRef, useState } from 'react';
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
import { fetchExcelSheets } from '../api/client';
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
  onUploadFile: (file: File, sheet?: string) => Promise<boolean>;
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
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [pendingSheet, setPendingSheet] = useState('');
  const [pendingSheets, setPendingSheets] = useState<string[] | null>(null);
  const [sheetsLoading, setSheetsLoading] = useState(false);
  const [sheetsError, setSheetsError] = useState<string | null>(null);
  const [sheetsReload, setSheetsReload] = useState(0);
  const pendingXlsxFile =
    pendingFile && /\.xlsx$/i.test(pendingFile.name) ? pendingFile : null;

  useEffect(() => {
    if (!pendingXlsxFile) {
      setPendingSheets(null);
      setSheetsLoading(false);
      setSheetsError(null);
      return;
    }
    let cancelled = false;
    setPendingSheets([]);
    setPendingSheet('');
    setSheetsLoading(true);
    setSheetsError(null);
    void fetchExcelSheets(pendingXlsxFile).then((result) => {
      if (cancelled) {
        return;
      }
      setSheetsLoading(false);
      if (result.ok) {
        setPendingSheets(result.data.sheets);
      } else {
        setPendingSheets([]);
        setSheetsError(
          `${result.error.code}：${result.error.message}${result.error.httpStatus ? `（HTTP ${result.error.httpStatus}）` : ''}`,
        );
      }
    });
    return () => {
      cancelled = true;
    };
  }, [pendingXlsxFile, sheetsReload]);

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

  const pendingIsXlsx = Boolean(pendingXlsxFile);
  const sheetSelectDisabled =
    uploading || sheetsLoading || Boolean(sheetsError) || !(pendingSheets && pendingSheets.length > 0);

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
    // 选中文件后先停在待上传面板：Excel 从下拉列表选择工作表，CSV 提示不支持并禁用输入。
    setPendingFile(file);
    setPendingSheet('');
  };

  const confirmPendingUpload = async () => {
    if (!pendingFile || uploading) {
      return;
    }
    const isXlsx = /\.xlsx$/i.test(pendingFile.name);
    if (isXlsx && (sheetsLoading || sheetsError)) {
      return;
    }
    const sheet = isXlsx ? pendingSheet.trim() : '';
    const ok = await onUploadFile(pendingFile, sheet || undefined);
    if (ok) {
      setPendingFile(null);
      setPendingSheet('');
    }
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
            <FileSpreadsheet size={14} /> Excel 默认读取第一张可见工作表，选中 .xlsx 后可指定工作表名称
          </span>
        </div>

        {pendingFile && (
          <div
            className="pending-sheet-panel"
            role="group"
            aria-label={pendingIsXlsx ? 'Excel 工作表选择' : 'CSV 上传确认'}
          >
            <div className="pending-sheet-head">
              <FileSpreadsheet size={19} className="icon-blue" />
              <div>
                <strong>
                  已选择 {pendingIsXlsx ? 'Excel' : 'CSV'} 文件：{pendingFile.name}
                </strong>
                {pendingIsXlsx ? (
                  <p className="small-text">
                    已读取工作簿中的可见工作表，请从下拉列表选择；默认读取第一张可见工作表。
                    一个选定工作表计 1 个数据表配额，可对同一工作簿再次上传并选择其他工作表。
                  </p>
                ) : (
                  <p className="small-text sheet-unsupported-hint" role="note">
                    <strong>CSV 不支持选择工作表</strong>（CSV 是单表文本格式），工作表名称输入已置灰；
                    确认后将直接作为一张数据表上传。
                  </p>
                )}
              </div>
            </div>
            <div className="pending-sheet-row">
              <label
                className={
                  pendingIsXlsx ? 'sheet-field' : 'sheet-field sheet-field-disabled'
                }
              >
                <span>{pendingIsXlsx ? '工作表名称（可选）' : '工作表名称（CSV 不可用）'}</span>
                {pendingIsXlsx ? (
                  <select
                    aria-label="工作表名称"
                    value={pendingSheet}
                    disabled={sheetSelectDisabled || uploading}
                    onChange={(event) => setPendingSheet(event.target.value)}
                  >
                    <option value="">
                      {sheetsLoading
                        ? '正在读取工作表列表…'
                        : sheetsError
                          ? '读取工作表列表失败'
                          : pendingSheets && pendingSheets.length > 0
                            ? `默认（首个可见工作表：${pendingSheets[0]}）`
                            : '默认读取首个可见工作表'}
                    </option>
                    {!sheetsLoading &&
                      !sheetsError &&
                      (pendingSheets ?? []).map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    value=""
                    disabled
                    aria-label="工作表名称"
                    aria-disabled="true"
                    placeholder="CSV 不支持选择工作表"
                  />
                )}
              </label>
              <div className="pending-sheet-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={uploading}
                  onClick={() => {
                    setPendingFile(null);
                    setPendingSheet('');
                  }}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={uploading || (pendingIsXlsx && (sheetsLoading || Boolean(sheetsError)))}
                  onClick={() => void confirmPendingUpload()}
                >
                  {uploading ? <Loader2 size={15} className="spin" /> : <Upload size={15} />}
                  {uploading
                    ? '解析中…'
                    : pendingIsXlsx
                      ? pendingSheet.trim()
                        ? '上传所选工作表'
                        : '上传（读取首个可见工作表）'
                      : '上传 CSV 文件'}
                </button>
              </div>
            </div>
            {pendingIsXlsx && sheetsError && (
              <p className="sheet-inspect-error" role="alert">
                {sheetsError}{' '}
                <button
                  type="button"
                  className="link-inline"
                  disabled={uploading}
                  onClick={() => setSheetsReload((count) => count + 1)}
                >
                  重试读取
                </button>
              </p>
            )}
          </div>
        )}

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

          {currentFile.sheet && (
            <div className="loaded-sheet-info">
              <span className="loaded-sheet-current">
                当前导入工作表：<strong>{currentFile.sheet}</strong>
              </span>
              {currentFile.sheets && currentFile.sheets.length > 0 && (
                <span className="small-text">
                  工作簿可见工作表：{currentFile.sheets.join('、')}
                </span>
              )}
            </div>
          )}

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
                      {item.file.columns.length} 列
                      {item.file.sheet ? ` · 工作表 ${item.file.sheet}` : ''} · {formatUpdatedAt(item.updatedAt)}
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
