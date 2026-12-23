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
import type { ChatItem, FileInfo, QuestionMode, SqlDrawerPayload } from '../types';
import { getAgentExampleQuestions } from '../utils/agent';
import { ClarificationCard } from './ClarificationCard';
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
  onSelectFile: (fileId: string) => void;
  attachError: string | null;
  onAttachFile: (files: File[]) => Promise<void>;
  onModeChange: (mode: QuestionMode) => void;
  onSendQuestion: (question: string) => void;
  onConfirmClarification: (
    itemId: string,
    clarificationId: string,
    choiceKey: string,
    choiceLabel: string,
  ) => void;
  onCancelClarification: (itemId: string) => void;
  onClearChat: () => void;
  onOpenSql: (payload: SqlDrawerPayload) => void;
  onNavigate: (tab: 'upload' | 'overview') => void;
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
  onSelectFile,
  attachError,
  onAttachFile,
  onModeChange,
  onSendQuestion,
  onConfirmClarification,
  onCancelClarification,
  onClearChat,
  onOpenSql,
  onNavigate,
}: ChatViewProps) {
  const [input, setInput] = useState('');
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const attachInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [items.length]);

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
  const suggestions = activeFile.suggested_questions?.length
    ? activeFile.suggested_questions : getAgentExampleQuestions(activeFile.columns);
  const examples = questionMode === 'agent' ? [...suggestions, '查看数据概览和缺失值'] : suggestions;
  const modeLocked = busy || hasPendingClarification;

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
          <strong>{activeFile.filename}</strong>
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
          {items.length > 0 && (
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
              const files = e.target.files ? Array.from(e.target.files) : [];
              e.target.value = '';
              if (files.length) void onAttachFile(files);
            }}
          />
          <div className="dataset-attach-head">
            <span className="section-label">当前会话数据表（{files.length} / 20）</span>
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
                disabled={busy || Boolean(fileUnavailable) || files.length >= 20}
                onClick={() => attachInputRef.current?.click()}
              >
                <Upload size={14} /> 添加数据表
              </button>
            </div>
          </div>
          <div className="dataset-file-list">
            {files.map((file) => (
              <button
                type="button"
                key={file.file_id}
                className={
                  file.file_id === selectedFileId
                    ? 'dataset-file-chip dataset-file-chip-active'
                    : 'dataset-file-chip'
                }
                title={`选择 ${file.filename} 作为分析对象`}
                disabled={busy || !file.available}
                onClick={() => onSelectFile(file.file_id)}
              >
                <FileSpreadsheet
                  size={14}
                  className={file.file_id === selectedFileId ? 'icon-blue' : 'icon-muted'}
                />
                <span>{file.filename}</span>
                {file.file_id === selectedFileId && <span className="muted-tag">当前分析</span>}
                {!file.available && <span className="muted-tag">不可用</span>}
              </button>
            ))}
          </div>
          <p className="small-text">
            点击文件名切换分析对象。每个会话最多 20 张表，合计不超过 100 MB。
            {files.length > 1 && ' 比较多表前，请确认指标含义和单位一致。'}
          </p>
          {attachError && <div className="banner banner-danger" role="alert">{attachError}</div>}
        </div>
        {fileUnavailable && <div className="banner banner-warning" role="alert">{fileUnavailable} 历史结果仍可查看。</div>}
        {questionMode === 'classic' && <p className="small-text">经典 SQL 问答不会保存到历史会话。</p>}
        {items.length === 0 ? (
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
            {items.map((item) => {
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
                return (
                  <ResultCard
                    key={item.id}
                    originalQuestion={item.originalQuestion}
                    data={item.data}
                    confirmedSteps={item.confirmedSteps}
                    onOpenSql={onOpenSql}
                  />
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
        {items.length > 0 && !busy && !hasPendingClarification && !fileUnavailable && (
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
            rows={2}
            value={input}
            disabled={busy || hasPendingClarification || Boolean(fileUnavailable)}
            placeholder={
              hasPendingClarification
                ? '等待确认上方口径选项…'
                : `试着问“${examples[0]}”（Enter 发送，Shift+Enter 换行）`
            }
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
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
