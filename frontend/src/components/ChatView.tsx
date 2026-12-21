import { useEffect, useRef, useState } from 'react';
import {
  Clock,
  FileSpreadsheet,
  Loader2,
  MessageSquare,
  Send,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import type { ChatItem, FileInfo, QuestionMode, SqlDrawerPayload } from '../types';
import { getAgentExampleQuestions } from '../utils/agent';
import { EXAMPLE_QUESTIONS } from '../utils/errorMeta';
import { ClarificationCard } from './ClarificationCard';
import { ErrorCard } from './ErrorCard';
import { ResultCard } from './ResultCard';

interface ChatViewProps {
  demoMode: boolean;
  currentFile: FileInfo | null;
  items: ChatItem[];
  busy: boolean;
  hasPendingClarification: boolean;
  questionMode: QuestionMode;
  fileUnavailable: string | null;
  classicUnavailable: boolean;
  secondFile: string | null;
  attachError: string | null;
  onAttachFile: (file: File) => Promise<void>;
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
  onLoadDemoSample: () => Promise<void>;
  onLoadDemoTimeSample: () => Promise<void>;
}

const DEMO_EDGE_QUESTIONS = [
  { label: '范围外拒答', text: '预测明年 1 月的销售额是多少？' },
  { label: '缺字段拒答', text: '各商品类别的利润率是多少？' },
  { label: '类型不支持', text: '商品名称的平均值是多少？' },
  { label: '空结果态', text: '2025年华西区已完成订单的销售额是多少？' },
  { label: '安全拦截态', text: 'DROP TABLE sales' },
];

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
  demoMode,
  currentFile,
  items,
  busy,
  hasPendingClarification,
  questionMode,
  fileUnavailable,
  classicUnavailable,
  secondFile,
  attachError,
  onAttachFile,
  onModeChange,
  onSendQuestion,
  onConfirmClarification,
  onCancelClarification,
  onClearChat,
  onOpenSql,
  onNavigate,
  onLoadDemoSample,
  onLoadDemoTimeSample,
}: ChatViewProps) {
  const [input, setInput] = useState('');
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const secondFileRef = useRef<HTMLInputElement | null>(null);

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
          <h2>请先上传 CSV 数据后再提问</h2>
          <p className="small-text">
            对话分析基于你当前上传的单张数据表执行。完成上传后即可用中文提问并获得可核对的结果与
            SQL。
          </p>
          <div className="empty-state-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate('upload')}
            >
              <Upload size={16} /> 前往上传 CSV
            </button>
            {demoMode && (
              <>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void onLoadDemoSample()}
                >
                  <Sparkles size={16} /> 载入销售样例
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void onLoadDemoTimeSample()}
                >
                  <Sparkles size={16} /> 载入时间样例
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    );
  }

  const examples =
    questionMode === 'agent' ? getAgentExampleQuestions(currentFile.columns) : EXAMPLE_QUESTIONS;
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
          <strong>{currentFile.filename}</strong>
          <span className="muted-sep">·</span>
          <span>
            {currentFile.row_count.toLocaleString('zh-CN')} 行 / {currentFile.columns.length} 列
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
          {demoMode && (
            <>
              <button
                type="button"
                className="btn btn-outline-blue btn-sm"
                disabled={busy}
                onClick={() => void onLoadDemoSample()}
              >
                <Sparkles size={14} /> 载入销售样例
              </button>
              <button
                type="button"
                className="btn btn-outline-blue btn-sm"
                disabled={busy}
                onClick={() => void onLoadDemoTimeSample()}
              >
                <Sparkles size={14} /> 载入时间样例
              </button>
            </>
          )}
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
        <div className="card">
          <input ref={secondFileRef} type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void onAttachFile(file); }} />
          {secondFile ? <span>第二份 CSV：{secondFile}</span> : <button type="button" className="btn btn-secondary" disabled={busy || Boolean(fileUnavailable)} onClick={() => secondFileRef.current?.click()}>添加第二份 CSV</button>}
          <p className="small-text">双表可分别统计记录数或同名数值列合计；请确认单位和统计口径一致。</p>
          {attachError && <div className="banner banner-danger" role="alert">{attachError}</div>}
        </div>
        {fileUnavailable && <div className="banner banner-warning" role="alert">{fileUnavailable} 历史结果仍可查看。</div>}
        {questionMode === 'classic' && <p className="small-text">经典 SQL 问答不会保存到历史会话。</p>}
        {items.length === 0 ? (
          <div className="chat-welcome">
            <h2>用中文向 {currentFile.filename} 提问</h2>
            <p className="small-text">
              {questionMode === 'agent'
                ? '支持单表筛选、汇总、排序、数量限制和时间差分析；系统会先生成工具计划，缺少计算口径时先请你确认，再执行并返回结果与 SQL。'
                : '支持汇总、筛选、分组、排序与月度趋势；遇“销量”或订单范围不明确时，系统会先弹出候选口径请你确认。'}
            </p>

            <div className="starter-section">
              <div className="section-label">推荐演示问题（点击直接提问）</div>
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

            {demoMode && questionMode === 'classic' && (
              <div className="starter-section" style={{ marginTop: 22 }}>
                <div className="section-label">异常态与边界演示（演示模式快捷入口）</div>
                <div className="quick-chip-row">
                  {DEMO_EDGE_QUESTIONS.map((item) => (
                    <button
                      key={item.label}
                      type="button"
                      className="quick-chip quick-chip-edge"
                      disabled={busy}
                      onClick={() => onSendQuestion(item.text)}
                    >
                      <strong>{item.label}</strong>：{item.text}
                    </button>
                  ))}
                </div>
              </div>
            )}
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
                  columns={currentFile.columns}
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
        {demoMode && questionMode === 'classic' && items.length > 0 && !hasPendingClarification && (
          <div className="demo-quick-bar">
            <span className="demo-quick-label">边界演示：</span>
            <div className="demo-quick-chips">
              {DEMO_EDGE_QUESTIONS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  className="demo-quick-chip"
                  disabled={busy}
                  onClick={() => onSendQuestion(item.text)}
                  title={item.text}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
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
                : `输入中文问题，例如：${examples[0] ?? '各商品类别的销售额分别是多少？'}（Enter 发送，Shift+Enter 换行）`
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
