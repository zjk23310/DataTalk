import { useEffect, useRef, useState } from 'react';
import {
  Clock,
  FileSpreadsheet,
  Loader2,
  MessageSquare,
  Send,
  Trash2,
  Upload,
} from 'lucide-react';
import type { HistoryFile } from '../api/history';
import type { ReportItemInput } from '../api/reports';
import { fetchExcelSheets } from '../api/client';
import type { AgentPlanStep, ChatItem, FileInfo, QuestionMode, SqlDrawerPayload } from '../types';
import { PlanEditor } from './PlanEditor';
import { getAgentExampleQuestions } from '../utils/agent';
import { formatFileSize } from '../utils/fileQuota';
import { useMediaQuery } from '../utils/useMediaQuery';
import { ClarificationCard } from './ClarificationCard';
import { DeepAnalysisPanel } from './DeepAnalysisPanel';
import { ErrorCard } from './ErrorCard';
import { ResultCard } from './ResultCard';

interface ChatViewProps {
  currentFile: FileInfo | null;
  items: ChatItem[];
  busy: boolean;
  hasPendingClarification: boolean;
  questionMode: QuestionMode;
  fileUnavailable: string | null;
  classicUnavailable: boolean;
  files: HistoryFile[];
  selectedFileId: string;
  sessionId: string | null;
  onSelectFile: (fileId: string) => void;
  onRemoveFile: (fileId: string) => Promise<boolean>;
  maxFiles: number;
  maxBytes: number;
  attachError: string | null;
  onAttachFile: (files: File[], sheet?: string) => Promise<boolean>;
  onModeChange: (mode: QuestionMode) => void;
  onSendQuestion: (question: string) => void;
  onRerun: (messageId: string, steps: AgentPlanStep[]) => Promise<string | undefined>;
  onConfirmClarification: (
    itemId: string,
    clarificationId: string,
    choiceKey: string,
    choiceLabel: string,
  ) => void;
  onCancelClarification: (itemId: string) => void;
  onClearChat: () => void;
  onOpenSql: (payload: SqlDrawerPayload) => void;
  onAddToReport?: (item: ReportItemInput) => void;
  onNavigate: (tab: 'upload' | 'overview') => void;
  ensureSessionId: (fileId: string) => Promise<string | null>;
}

function fileOptionLabel(file: { filename: string; sheet?: string }): string {
  return file.sheet ? `${file.filename}（${file.sheet}）` : file.filename;
}

function LoadingCard({
  question,
  startedAt,
  stepLabel,
  mode,
}: {
  question: string;
  startedAt: number;
  stepLabel: string;
  mode: QuestionMode;
}) {
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    const id = setInterval(() => {
      setElapsedSec((Date.now() - startedAt) / 1000);
    }, 200);
    return () => clearInterval(id);
  }, [startedAt]);

  return (
    <div className="assistant-card loading-card" aria-live="polite">
      <div className="loading-top">
        <Loader2 size={18} className="spin icon-blue" />
        <span className="loading-step">{stepLabel}</span>
        <span className="loading-timer mono">
          <Clock size={13} /> {elapsedSec.toFixed(1)}s
        </span>
      </div>
      <p className="small-text">
        {mode === 'agent'
          ? `正在处理“${question}”——生成工具计划、确认必要口径，并通过受控执行器运行查询。`
          : `正在处理“${question}”——检查口径规则、生成只读 SQL 并通过 DuckDB 执行校验。`}
      </p>
      {elapsedSec >= 10 && (
        <div className="banner banner-warning" style={{ marginTop: 10 }}>
          <Clock size={15} />
          <span>响应时间较长，可能正在等待云端模型或执行分析步骤；若超时系统将给出重试入口。</span>
        </div>
      )}
    </div>
  );
}

export function ChatView({
  currentFile,
  items,
  busy,
  hasPendingClarification,
  questionMode,
  fileUnavailable,
  classicUnavailable,
  files,
  selectedFileId,
  sessionId,
  onSelectFile,
  onRemoveFile,
  maxFiles,
  maxBytes,
  attachError,
  onAttachFile,
  onModeChange,
  onSendQuestion,
  onRerun,
  onConfirmClarification,
  onCancelClarification,
  onClearChat,
  onOpenSql,
  onAddToReport,
  onNavigate,
  ensureSessionId,
}: ChatViewProps) {
  const [input, setInput] = useState('');
  const mobileInput = useMediaQuery('(max-width: 768px), (pointer: coarse)');
  const [attachSheet, setAttachSheet] = useState('');
  const [pendingAttachFiles, setPendingAttachFiles] = useState<File[] | null>(null);
  const [attachSheets, setAttachSheets] = useState<string[] | null>(null);
  const [attachSheetsLoading, setAttachSheetsLoading] = useState(false);
  const [attachSheetsError, setAttachSheetsError] = useState<string | null>(null);
  const [attachSheetsReload, setAttachSheetsReload] = useState(0);
  const [removingFileId, setRemovingFileId] = useState<string | null>(null);
  const pendingAttachXlsx =
    pendingAttachFiles?.find((file) => /\.xlsx$/i.test(file.name)) ?? null;
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const attachInputRef = useRef<HTMLInputElement | null>(null);

  const activeFileIdForTimeline =
    files.find((file) => file.file_id === selectedFileId)?.file_id ??
    currentFile?.file_id ??
    null;
  const visibleItemCount = items.filter(
    (item) => !item.fileId || item.fileId === activeFileIdForTimeline,
  ).length;

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' });
  }, [visibleItemCount, activeFileIdForTimeline]);

  useEffect(() => {
    if (!pendingAttachXlsx) {
      setAttachSheets(null);
      setAttachSheetsLoading(false);
      setAttachSheetsError(null);
      return;
    }
    let cancelled = false;
    setAttachSheets([]);
    setAttachSheet('');
    setAttachSheetsLoading(true);
    setAttachSheetsError(null);
    void fetchExcelSheets(pendingAttachXlsx).then((result) => {
      if (cancelled) {
        return;
      }
      setAttachSheetsLoading(false);
      if (result.ok) {
        setAttachSheets(result.data.sheets);
      } else {
        setAttachSheets([]);
        setAttachSheetsError(
          `${result.error.code}：${result.error.message}${result.error.httpStatus ? `（HTTP ${result.error.httpStatus}）` : ''}`,
        );
      }
    });
    return () => {
      cancelled = true;
    };
  }, [pendingAttachXlsx, attachSheetsReload]);

  if (!currentFile) {
    return (
      <div className="page-container">
        <div className="page-header">
          <h1>对话分析</h1>
        </div>
        <div className="card empty-state-card">
          <MessageSquare size={40} className="empty-icon" />
          <h2>请先上传 CSV / Excel 数据后再提问</h2>
          <p className="small-text">
            对话分析基于你当前上传的数据表执行。完成上传后即可用中文提问并获得可核对的结果与 SQL。
          </p>
          <div className="empty-state-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate('upload')}
            >
              <Upload size={16} /> 前往上传数据
            </button>
          </div>
        </div>
      </div>
    );
  }

  const activeFile = files.find((file) => file.file_id === selectedFileId) ?? currentFile;
  const datasetOptions: HistoryFile[] = files.some((file) => file.file_id === activeFile.file_id)
    ? files
    : [{ ...activeFile, available: true, message: '' }];
  const visibleItems = items.filter(
    (item) => !item.fileId || item.fileId === activeFile.file_id,
  );
  const suggestions = activeFile.suggested_questions?.length
    ? activeFile.suggested_questions : getAgentExampleQuestions(activeFile.columns);
  const examples = questionMode === 'agent' ? [...suggestions, '查看数据概览和缺失值'] : suggestions;
  const modeLocked = busy || hasPendingClarification;
  const pendingAttachIsXlsx = Boolean(pendingAttachXlsx);
  const pendingAttachAllCsv = Boolean(
    pendingAttachFiles?.length &&
      pendingAttachFiles.every((file) => /\.csv$/i.test(file.name)),
  );
  const attachSheetDisabled = Boolean(pendingAttachFiles?.length) && !pendingAttachIsXlsx;
  const attachSelectDisabled =
    busy ||
    attachSheetsLoading ||
    Boolean(attachSheetsError) ||
    !(attachSheets && attachSheets.length > 0);

  const usedBytes = files.reduce((total, file) => total + (file.size_bytes ?? 0), 0);
  const remainingBytes = Math.max(0, maxBytes - usedBytes);
  const remainingTables = Math.max(0, maxFiles - files.length);
  const countAtLimit = files.length >= maxFiles;
  const sizeAtLimit = usedBytes >= maxBytes;
  const usagePercent = maxBytes > 0
    ? Math.min(100, Math.round((usedBytes / maxBytes) * 1000) / 10)
    : 0;

  const removeFile = async (fileId: string) => {
    if (busy || removingFileId) return;
    setRemovingFileId(fileId);
    try {
      await onRemoveFile(fileId);
    } finally {
      setRemovingFileId(null);
    }
  };

  const confirmAttachFiles = async () => {
    if (!pendingAttachFiles?.length || busy) {
      return;
    }
    if (pendingAttachIsXlsx && (attachSheetsLoading || attachSheetsError)) {
      return;
    }
    const sheet = pendingAttachIsXlsx ? attachSheet.trim() || undefined : undefined;
    const ok = await onAttachFile(pendingAttachFiles, sheet);
    if (ok) {
      setPendingAttachFiles(null);
      setAttachSheet('');
    }
  };

  const cancelPendingAttach = () => {
    setPendingAttachFiles(null);
    setAttachSheet('');
  };

  const handleSubmit = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy || hasPendingClarification || fileUnavailable) {
      return;
    }
    setInput('');
    onSendQuestion(trimmed);
  };

  const handleFillExample = (q: string) => {
    setInput(q);
    textareaRef.current?.focus();
  };

  return (
    <div className="chat-layout">
      <div className="chat-topbar">
        <div className="chat-dataset-pill">
          <FileSpreadsheet size={16} className="icon-blue" />
          <select
            className="dataset-pill-select"
            aria-label="切换当前数据表"
            title="切换当前分析的数据表"
            value={activeFile.file_id}
            disabled={busy}
            onChange={(event) => onSelectFile(event.target.value)}
          >
            {datasetOptions.map((file) => (
              <option key={file.file_id} value={file.file_id} disabled={!file.available}>
                {fileOptionLabel(file)}
                {file.available ? '' : '（不可用）'}
              </option>
            ))}
          </select>
          <span className="muted-sep">·</span>
          <span>
            {activeFile.row_count.toLocaleString('zh-CN')} 行 / {activeFile.columns.length} 列
          </span>
          <button
            type="button"
            className="link-inline"
            onClick={() => onNavigate('overview')}
          >
            查看字段
          </button>
        </div>

        <div className="chat-topbar-actions">
          <div className="segmented-control mode-switch" role="tablist" aria-label="分析模式">
            <button
              type="button"
              role="tab"
              aria-selected={questionMode === 'agent'}
              className={questionMode === 'agent' ? 'seg-btn seg-btn-active' : 'seg-btn'}
              disabled={modeLocked}
              title="Agent 工具分析：计划器、连续澄清和受控工具执行"
              onClick={() => onModeChange('agent')}
            >
              Agent 工具分析
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={questionMode === 'classic'}
              className={questionMode === 'classic' ? 'seg-btn seg-btn-active' : 'seg-btn'}
              disabled={modeLocked || classicUnavailable}
              title={classicUnavailable ? '历史会话仅支持 Agent；重新上传文件可使用经典模式' : '经典 SQL 问答不会保存到历史会话'}
              onClick={() => onModeChange('classic')}
            >
              经典 SQL 问答
            </button>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onNavigate('upload')}
          >
            更换文件
          </button>
          {visibleItems.length > 0 && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={onClearChat}
            >
              <Trash2 size={14} /> 开始新对话
            </button>
          )}
        </div>
      </div>

      <div className="chat-scroll">
        <div className="card dataset-attach-card">
          <input
            ref={attachInputRef}
            type="file"
            multiple
            accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="sr-only"
            onChange={(e) => {
              const picked = e.target.files ? Array.from(e.target.files) : [];
              e.target.value = '';
              if (picked.length) {
                // 先停在待添加状态：可核对工作表选择（CSV 会提示不支持并置灰输入），确认后再上传。
                setPendingAttachFiles(picked);
              }
            }}
          />
          <div className="dataset-attach-head">
            <span className="section-label">当前会话数据表（{files.length} / {maxFiles}）</span>
            <div className="dataset-attach-actions">
              {files.length > 1 && (
                <button
                  type="button"
                  className="btn btn-outline-blue btn-sm"
                  disabled={busy || hasPendingClarification || Boolean(fileUnavailable)}
                  onClick={() => onSendQuestion('比较所有数据表')}
                >
                  比较全部数据表
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy || Boolean(fileUnavailable) || countAtLimit || sizeAtLimit}
                onClick={() => attachInputRef.current?.click()}
              >
                <Upload size={14} /> 添加数据表
              </button>
            </div>
          </div>
          <div className="dataset-quota" role="group" aria-label="会话容量与数据表数提示">
            <div className="dataset-quota-copy">
              <span>
                会话容量 <strong>{formatFileSize(usedBytes)} / {formatFileSize(maxBytes)}</strong>
              </span>
              <span>剩余 {formatFileSize(remainingBytes)}</span>
              <span>
                数据表数 <strong>{files.length} / {maxFiles}</strong>
              </span>
              <span>还可添加 {remainingTables} 个</span>
            </div>
            <div
              className="dataset-quota-track"
              role="progressbar"
              aria-label="会话容量占用比例"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={usagePercent}
            >
              <span style={{ width: `${usagePercent}%` }} />
            </div>
            {(countAtLimit || sizeAtLimit) && (
              <p className="dataset-quota-warning" role="status">
                {countAtLimit && sizeAtLimit
                  ? `已达到会话上限：最多 ${maxFiles} 个数据表，容量上限 ${formatFileSize(maxBytes)}。请先移除其他数据表。`
                  : countAtLimit
                    ? `已达到 ${maxFiles} 个数据表上限，请先移除其他数据表后再添加。`
                    : `会话容量已满（${formatFileSize(maxBytes)}），请先移除其他数据表释放容量后再添加。`}
              </p>
            )}
          </div>
          <div className="dataset-file-list" aria-label="多文件列表">
            {files.map((file) => {
              const isPrimary = file.file_id === currentFile.file_id;
              const isSelected = file.file_id === selectedFileId;
              const isRemoving = removingFileId === file.file_id;
              const label = fileOptionLabel(file);
              return (
                <div className="dataset-file-item" key={file.file_id}>
                  <button
                    type="button"
                    className={
                      isSelected
                        ? 'dataset-file-chip dataset-file-chip-active'
                        : 'dataset-file-chip'
                    }
                    title={`选择 ${label} 作为分析对象`}
                    disabled={busy || !file.available}
                    onClick={() => onSelectFile(file.file_id)}
                  >
                    <FileSpreadsheet
                      size={14}
                      className={isSelected ? 'icon-blue' : 'icon-muted'}
                    />
                    <span title={file.sheet ? `${file.filename} · 工作表 ${file.sheet}` : file.filename}>
                      {file.filename}
                      {file.sheet ? `（${file.sheet}）` : ''}
                    </span>
                    {isPrimary && <span className="muted-tag">主数据表</span>}
                    {isSelected && <span className="muted-tag">当前分析</span>}
                    {!file.available && <span className="muted-tag">不可用</span>}
                  </button>
                  {!isPrimary && (
                    <button
                      type="button"
                      className="dataset-file-remove"
                      aria-label={`移除 ${label}`}
                      title={`从当前会话移除 ${label}`}
                      disabled={busy || Boolean(removingFileId)}
                      onClick={() => void removeFile(file.file_id)}
                    >
                      {isRemoving
                        ? <Loader2 size={13} className="spin" />
                        : <Trash2 size={13} />}
                      <span>{isRemoving ? '移除中…' : '移除'}</span>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
          {pendingAttachFiles && pendingAttachFiles.length > 0 && (
            <div className="dataset-attach-extra">
              <label
                className={
                  attachSheetDisabled ? 'sheet-field sheet-field-disabled' : 'sheet-field'
                }
              >
                <span>
                  {attachSheetDisabled ? '工作表名称（CSV 不可用）' : 'Excel 工作表名称（可选）'}
                </span>
                {attachSheetDisabled ? (
                  <input
                    type="text"
                    value=""
                    disabled
                    aria-label="工作表名称"
                    aria-disabled="true"
                    placeholder="CSV 不支持选择工作表"
                  />
                ) : (
                  <select
                    aria-label="工作表名称"
                    value={attachSheet}
                    disabled={attachSelectDisabled}
                    onChange={(event) => setAttachSheet(event.target.value)}
                  >
                    <option value="">
                      {attachSheetsLoading
                        ? '正在读取工作表列表…'
                        : attachSheetsError
                          ? '读取工作表列表失败'
                          : attachSheets && attachSheets.length > 0
                            ? `默认（首个可见工作表：${attachSheets[0]}）`
                            : '默认读取首个可见工作表'}
                    </option>
                    {!attachSheetsLoading &&
                      !attachSheetsError &&
                      (attachSheets ?? []).map((name) => (
                        <option key={name} value={name}>
                          {name}
                        </option>
                      ))}
                  </select>
                )}
              </label>
              <span className="small-text">
                {attachSheetDisabled
                  ? '已选 CSV 文件，CSV 不支持选择工作表，工作表名称输入已置灰；确认后将直接作为一张数据表加入会话。'
                  : '已读取所选 Excel 的可见工作表列表，不选择则默认读取首个可见工作表。一个选定工作表计 1 个数据表配额。'}
              </span>
            </div>
          )}
          {pendingAttachIsXlsx && attachSheetsError && (
            <p className="sheet-inspect-error" role="alert">
              {attachSheetsError}{' '}
              <button
                type="button"
                className="link-inline"
                disabled={busy}
                onClick={() => setAttachSheetsReload((count) => count + 1)}
              >
                重试读取
              </button>
            </p>
          )}
          {pendingAttachFiles && pendingAttachFiles.length > 0 && (
            <div className="pending-attach-row" role="group" aria-label="待添加的数据表">
              <span className="small-text pending-attach-summary">
                已选择：{pendingAttachFiles.map((file) => file.name).join('、')}
                {pendingAttachAllCsv ? '（CSV 不支持选择工作表）' : ''}
              </span>
              <div className="pending-attach-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy}
                  onClick={cancelPendingAttach}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={
                    busy ||
                    (pendingAttachIsXlsx && (attachSheetsLoading || Boolean(attachSheetsError)))
                  }
                  onClick={() => void confirmAttachFiles()}
                >
                  {busy ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                  {busy ? '处理中…' : pendingAttachAllCsv ? '添加 CSV 数据表' : '确认添加'}
                </button>
              </div>
            </div>
          )}
          <p className="small-text">
            点击文件名切换分析对象。第一份主数据表不能单独移除；移除其他数据表后会释放对应的数据表数和容量配额。
            {files.length > 1 && ' 比较多表前，请确认指标含义和单位一致。'}
          </p>
          {attachError && <div className="banner banner-danger" role="alert">{attachError}</div>}
        </div>
        {fileUnavailable && <div className="banner banner-warning" role="alert">{fileUnavailable} 历史结果仍可查看。</div>}
        {questionMode === 'classic' && <p className="small-text">经典 SQL 问答不会保存到历史会话。</p>}
        <DeepAnalysisPanel
          key={activeFile.file_id}
          file={activeFile}
          sessionId={sessionId}
          ensureSessionId={ensureSessionId}
        />
        {visibleItems.length === 0 ? (
          <div className="chat-welcome">
            <h2>用中文向 {activeFile.filename} 提问</h2>
            <p className="small-text">
              先说想看哪个字段、怎么算，再补充筛选范围或分组方式。遇到需要确认的口径，请选中符合数据含义的选项并提交。
              {questionMode === 'agent' && ' 得到结果后，可以继续追问或输入“重置上下文”开始新的分析。'}
            </p>

            <div className="starter-section">
              <div className="section-label">推荐问题（点击直接提问）</div>
              <div className="starter-grid">
                {examples.map((q) => (
                  <button
                    key={q}
                    type="button"
                    className="starter-card"
                    disabled={busy || Boolean(fileUnavailable)}
                    onClick={() => onSendQuestion(q)}
                  >
                    <span>{q}</span>
                  </button>
                ))}
              </div>
            </div>

          </div>
        ) : (
          <div className="chat-timeline">
            {visibleItems.map((item) => {
              if (item.kind === 'user') {
                return (
                  <div key={item.id} className="user-row">
                    <div className="user-bubble">
                      <div className="user-text">{item.text}</div>
                      <div className="user-time">{item.timestamp}</div>
                    </div>
                  </div>
                );
              }
              if (item.kind === 'loading') {
                return (
                  <LoadingCard
                    key={item.id}
                    question={item.question}
                    startedAt={item.startedAt}
                    stepLabel={item.stepLabel}
                    mode={item.mode}
                  />
                );
              }
              if (item.kind === 'clarification') {
                return (
                  <ClarificationCard
                    key={item.id}
                    originalQuestion={item.originalQuestion}
                    ruleId={item.ruleId}
                    prompt={item.prompt}
                    options={item.options}
                    stepNumber={item.stepNumber}
                    previousSteps={item.previousSteps}
                    resolvedChoiceKey={item.resolvedChoiceKey}
                    resolvedChoiceLabel={item.resolvedChoiceLabel}
                    submitting={item.submitting}
                    expiredOrCancelled={item.expiredOrCancelled}
                    disabled={busy || Boolean(fileUnavailable)}
                    onConfirm={(key, label) =>
                      onConfirmClarification(item.id, item.clarificationId, key, label)
                    }
                    onCancel={() => onCancelClarification(item.id)}
                  />
                );
              }
              if (item.kind === 'result') {
                const resultFileId = item.data.scope?.file_id ?? item.data.file_id ?? item.data.context?.file_id;
                const messageId = item.data.message_id;
                const resultFile = resultFileId
                  ? files.find((file) => file.file_id === resultFileId)
                  : undefined;
                return (
                  <div key={item.id}>
                    <ResultCard
                      originalQuestion={item.originalQuestion}
                      data={item.data}
                      confirmedSteps={item.confirmedSteps}
                      onOpenSql={onOpenSql}
                      onAddToReport={onAddToReport}
                      sessionId={sessionId}
                      fileColumns={resultFile?.available ? resultFile.columns : null}
                      resetKey={`${sessionId ?? ''}:${selectedFileId}`}
                    />
                    {sessionId && messageId && item.data.plan && resultFileId === activeFile.file_id && (
                      <PlanEditor plan={item.data.plan} columns={activeFile.columns}
                        disabled={busy || hasPendingClarification || Boolean(fileUnavailable)}
                        onRun={steps => onRerun(messageId, steps)} />
                    )}
                  </div>
                );
              }
              return (
                <ErrorCard
                  key={item.id}
                  originalQuestion={item.originalQuestion}
                  error={item.error}
                  columns={activeFile.columns}
                  examples={examples}
                  onRetry={(q) => onSendQuestion(q)}
                  onSelectExample={handleFillExample}
                  onGoUpload={() => onNavigate('upload')}
                  onGoOverview={() => onNavigate('overview')}
                />
              );
            })}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        {visibleItems.length > 0 && !busy && !hasPendingClarification && !fileUnavailable && (
          <details className="question-picker" key={activeFile.file_id}>
            <summary>查看当前表的推荐问题</summary>
            <div className="quick-chip-row">
              {examples.map(q => (
                <button key={q} type="button" className="quick-chip" onClick={event => {
                  event.currentTarget.closest('details')?.removeAttribute('open');
                  handleFillExample(q);
                }}>{q}</button>
              ))}
            </div>
          </details>
        )}
        {hasPendingClarification && (
          <div className="composer-lock-hint">
            请先在上方澄清卡片中选择分析口径（或点击取消），再发起新提问。
          </div>
        )}
        <div className="composer-row">
          <textarea
            ref={textareaRef}
            className="composer-input"
            aria-label="输入数据分析问题"
            rows={2}
            value={input}
            disabled={busy || hasPendingClarification || Boolean(fileUnavailable)}
            placeholder={
              hasPendingClarification
                ? '等待确认上方口径选项…'
                : mobileInput
                  ? '输入你想了解的问题…'
                  : `试着问“${examples[0]}”（Enter 发送，Shift+Enter 换行）`
            }
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (!e.nativeEvent.isComposing && e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
          />
          <button
            type="submit"
            className="btn btn-primary composer-send"
            disabled={!input.trim() || busy || hasPendingClarification || Boolean(fileUnavailable)}
          >
            {busy ? <Loader2 size={16} className="spin" /> : <Send size={16} />}
            发送
          </button>
        </div>
      </form>
    </div>
  );
}
