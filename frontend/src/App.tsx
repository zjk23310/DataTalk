import { useCallback, useMemo, useState } from 'react';
import {
  Database,
  FileSpreadsheet,
  FlaskConical,
  MessageSquare,
  ShieldCheck,
  TrendingUp,
  Upload,
} from 'lucide-react';
import { postQuestion, uploadCsvFile } from './api/client';
import { askHistory, attachHistoryFile, createHistory, getHistory, listHistory, type HistorySummary } from './api/history';
import { historyToChat } from './utils/history';
import { HistoryView } from './components/HistoryView';
import { ForecastView } from './components/ForecastView';
import { ChatView } from './components/ChatView';
import { OverviewView } from './components/OverviewView';
import { SqlDrawer } from './components/SqlDrawer';
import { UploadView } from './components/UploadView';
import { createSampleSalesFile } from './data/sampleSales';
import { createSampleTimeFile } from './data/sampleTime';
import type {
  ActiveTab,
  ApiErrorResponse,
  ChatItem,
  ConfirmedStep,
  FileInfo,
  QuestionApiResponse,
  QuestionMode,
  SqlDrawerPayload,
} from './types';

function nowTime(): string {
  return new Date().toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

let seq = 1;
function nextId(prefix: string): string {
  return `${prefix}-${Date.now()}-${seq++}`;
}

export function App() {
  const [demoMode, setDemoMode] = useState(false);
  const [activeTab, setActiveTab] = useState<ActiveTab>('upload');
  const [currentFile, setCurrentFile] = useState<FileInfo | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<ApiErrorResponse | null>(null);
  const [chatItems, setChatItems] = useState<ChatItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [sqlDrawer, setSqlDrawer] = useState<SqlDrawerPayload | null>(null);
  const [questionMode, setQuestionMode] = useState<QuestionMode>('agent');
  const [agentSessionId, setAgentSessionId] = useState<string | null>(null);
  const [historySessions, setHistorySessions] = useState<HistorySummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [fileUnavailable, setFileUnavailable] = useState<string | null>(null);
  const [restored, setRestored] = useState(false);
  const [secondFile, setSecondFile] = useState<string | null>(null);
  const [attachError, setAttachError] = useState<string | null>(null);

  const refreshHistory = async () => {
    setHistoryLoading(true);
    const result = await listHistory();
    if (result.ok) { setHistorySessions(result.data.sessions); setHistoryError(null); }
    else setHistoryError(result.error.message);
    setHistoryLoading(false);
  };

  const openHistory = async (id: string) => {
    setHistoryLoading(true);
    const result = await getHistory(id);
    if (result.ok) {
      const session = result.data;
      setCurrentFile(session.file);
      const unavailable = session.files?.find((f) => !f.available);
      setFileUnavailable(unavailable ? unavailable.message : session.file.available ? null : session.file.message);
      setSecondFile(session.files?.[1]?.filename ?? null);
      setAttachError(null);
      setChatItems(historyToChat(session));
      setAgentSessionId(session.session_id);
      setQuestionMode('agent');
      setRestored(true);
      setSqlDrawer(null);
      setHistoryError(null);
      setActiveTab('chat');
    } else setHistoryError(result.error.message);
    setHistoryLoading(false);
  };

  const hasPendingClarification = useMemo(
    () =>
      chatItems.some(
        (item) =>
          item.kind === 'clarification' &&
          !item.resolvedChoiceKey &&
          !item.expiredOrCancelled,
      ),
    [chatItems],
  );

  const applyUploadSuccess = useCallback((fileInfo: FileInfo) => {
    // Per api-draft.md: new successful upload immediately invalidates old ID,
    // so clear previous results and clarification state.
    setCurrentFile(fileInfo);
    setUploadError(null);
    setChatItems([]);
    setSqlDrawer(null);
    setAgentSessionId(null);
    setFileUnavailable(null);
    setRestored(false);
    setSecondFile(null);
    setAttachError(null);
  }, []);

  const handleAttachFile = async (file: File) => {
    if (!currentFile || busy || secondFile) return;
    setBusy(true);
    setAttachError(null);
    try {
      let id = agentSessionId;
      if (!id) {
        const created = await createHistory(currentFile.file_id);
        if (!created.ok) { setAttachError(created.error.message); return; }
        id = created.data.session_id;
        setAgentSessionId(id);
        setQuestionMode('agent');
      }
      const uploaded = await uploadCsvFile(file);
      if (!uploaded.ok) { setAttachError(uploaded.error.message); return; }
      const attached = await attachHistoryFile(id, uploaded.data.file_id);
      if (!attached.ok) { setAttachError(attached.error.message); return; }
      setSecondFile(attached.data.files?.[1]?.filename ?? uploaded.data.filename);
      setRestored(true);
    } finally { setBusy(false); }
  };

  const handleUploadFile = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const result = await uploadCsvFile(file);
      if (result.ok) {
        applyUploadSuccess(result.data);
      } else {
        // Per api-draft.md: failed upload preserves previous valid file.
        setUploadError(result.error);
      }
    } finally {
      setUploading(false);
    }
  };

  const handleLoadDemoSample = async () => {
    await handleUploadFile(createSampleSalesFile());
  };

  const handleLoadDemoTimeSample = async () => {
    await handleUploadFile(createSampleTimeFile());
  };

  const appendApiOutcome = (
    loadingId: string,
    originalQuestion: string,
    response: QuestionApiResponse,
    confirmedSteps: ConfirmedStep[],
    stepNumber: number,
    mode: QuestionMode,
  ) => {
    if (response.status !== 'error' && typeof response.session_id === 'string' && response.session_id) {
      setAgentSessionId(response.session_id);
    }
    setChatItems((prev) => {
      const withoutLoading = prev.filter((item) => item.id !== loadingId);

      if (response.status === 'clarification_required') {
        const card: ChatItem = {
          id: nextId('clarify'),
          kind: 'clarification',
          mode,
          originalQuestion,
          clarificationId: response.clarification_id,
          sessionId: response.session_id,
          ruleId: response.id,
          prompt: response.question,
          options: response.options,
          stepNumber,
          previousSteps: confirmedSteps,
          timestamp: nowTime(),
        };
        return [...withoutLoading, card];
      }

      if (response.status === 'success') {
        const resultCard: ChatItem = {
          id: nextId('result'),
          kind: 'result',
          originalQuestion,
          data: response,
          confirmedSteps,
          timestamp: nowTime(),
        };
        return [...withoutLoading, resultCard];
      }

      const errorCard: ChatItem = {
        id: nextId('error'),
        kind: 'error',
        originalQuestion,
        error: response,
        timestamp: nowTime(),
      };
      return [...withoutLoading, errorCard];
    });
  };

  const handleSendQuestion = async (question: string) => {
    if (!currentFile || busy || fileUnavailable) {
      return;
    }
    const trimmed = question.trim();
    if (!trimmed) {
      return;
    }

    const mode = questionMode;
    const userItem: ChatItem = {
      id: nextId('user'),
      kind: 'user',
      text: trimmed,
      timestamp: nowTime(),
    };
    const loadingId = nextId('loading');
    const loadingItem: ChatItem = {
      id: loadingId,
      kind: 'loading',
      mode,
      question: trimmed,
      startedAt: Date.now(),
      stepLabel: mode === 'agent' ? '正在生成分析计划并检查口径…' : '正在解析问题并检查口径…',
    };

    setChatItems((prev) => [...prev, userItem, loadingItem]);
    setBusy(true);

    try {
      let response: QuestionApiResponse;
      if (mode === 'agent') {
        let sessionId = agentSessionId;
        if (!sessionId) {
          const created = await createHistory(currentFile.file_id);
          if (!created.ok) {
            appendApiOutcome(loadingId, trimmed, created.error, [], 1, mode);
            return;
          }
          sessionId = created.data.session_id;
          setAgentSessionId(sessionId);
        }
        response = await askHistory(sessionId, { question: trimmed });
      } else {
        response = await postQuestion({ file_id: currentFile.file_id, question: trimmed });
      }
      appendApiOutcome(loadingId, trimmed, response, [], 1, mode);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmClarification = async (
    itemId: string,
    clarificationId: string,
    choiceKey: string,
    choiceLabel: string,
  ) => {
    if (!currentFile || busy || fileUnavailable) {
      return;
    }

    const target = chatItems.find(
      (item): item is Extract<ChatItem, { kind: 'clarification' }> =>
        item.id === itemId && item.kind === 'clarification',
    );
    if (!target) {
      return;
    }

    const updatedSteps: ConfirmedStep[] = [
      ...target.previousSteps,
      {
        id: target.ruleId,
        question: target.prompt,
        choiceKey,
        choiceLabel,
      },
    ];

    const loadingId = nextId('loading');
    setChatItems((prev) => [
      ...prev.map((item) =>
        item.id === itemId && item.kind === 'clarification'
          ? { ...item, submitting: true }
          : item,
      ),
      {
        id: loadingId,
        kind: 'loading',
        mode: target.mode,
        question: target.originalQuestion,
        startedAt: Date.now(),
        stepLabel:
          target.mode === 'agent'
            ? '已提交确认口径，正在继续生成计划或执行分析…'
            : '已提交确认口径，正在继续分析与执行查询…',
      },
    ]);
    setBusy(true);

    try {
      // Per api-draft.md & team-handoff-a.md: submit option KEY (`choice`), not display label.
      let response: QuestionApiResponse;
      if (target.mode === 'agent') {
        response = await askHistory(target.sessionId ?? agentSessionId ?? '', {
          clarification_id: clarificationId,
          choice: choiceKey,
          question: target.originalQuestion,
        });
      } else {
        response = await postQuestion({
          file_id: currentFile.file_id,
          clarification_id: clarificationId,
          choice: choiceKey,
        });
      }

      // Update the clarification card state based on outcome:
      // Per api-draft.md: valid choice consumes token; invalid choice does not.
      setChatItems((prev) =>
        prev.map((item) => {
          if (item.id !== itemId || item.kind !== 'clarification') {
            return item;
          }
          if (response.status === 'error' && response.code === 'INVALID_ARGUMENT') {
            return { ...item, submitting: false, expiredOrCancelled: true };
          }
          return {
            ...item,
            submitting: false,
            resolvedChoiceKey: choiceKey,
            resolvedChoiceLabel: choiceLabel,
          };
        }),
      );

      appendApiOutcome(
        loadingId,
        target.originalQuestion,
        response,
        updatedSteps,
        target.stepNumber + 1,
        target.mode,
      );
    } finally {
      setBusy(false);
    }
  };

  const handleCancelClarification = (itemId: string) => {
    setChatItems((prev) =>
      prev.map((item) =>
        item.id === itemId && item.kind === 'clarification'
          ? { ...item, expiredOrCancelled: true }
          : item,
      ),
    );
  };

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-group">
          <span className="brand-title">DataTalk</span>
          <span className="brand-tag">对话式数据分析原型</span>
        </div>

        <div className="header-right">
          {currentFile && (
            <button
              type="button"
              className="header-file-pill"
              onClick={() => setActiveTab('overview')}
              title="查看当前数据概览"
            >
              <FileSpreadsheet size={14} />
              <span>{currentFile.filename}</span>
              <span className="header-file-meta">{currentFile.row_count} 行</span>
            </button>
          )}

          <button
            type="button"
            aria-pressed={demoMode}
            className={demoMode ? 'demo-toggle-btn demo-toggle-active' : 'demo-toggle-btn'}
            onClick={() => setDemoMode((prev) => !prev)}
            title="切换是否显示演示辅助入口（一键载入测试数据集、异常态与边界演示）"
          >
            <FlaskConical size={13} />
            <span>{demoMode ? '演示模式：开' : '演示模式'}</span>
          </button>

          <span className="header-privacy">
            <ShieldCheck size={14} /> 原始数据行不发送给模型
          </span>
        </div>
      </header>

      <div className="app-body">
        <aside className="app-sidebar">
          <div className="sidebar-heading">工作区</div>
          <nav aria-label="主导航">
            <ul className="sidebar-nav">
              <li>
                <button
                  type="button"
                  className={activeTab === 'upload' ? 'nav-item nav-item-active' : 'nav-item'}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('upload')}
                >
                  <Upload size={17} />
                  <span>上传数据</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'overview' ? 'nav-item nav-item-active' : 'nav-item'}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('overview')}
                >
                  <Database size={17} />
                  <span>数据概览</span>
                  {currentFile && <span className="nav-count">{currentFile.columns.length}</span>}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'chat' ? 'nav-item nav-item-active' : 'nav-item'}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('chat')}
                >
                  <MessageSquare size={17} />
                  <span>对话分析</span>
                  {chatItems.length > 0 && (
                    <span className="nav-count">
                      {chatItems.filter((i) => i.kind === 'user').length}
                    </span>
                  )}
                </button>
              </li>
              <li><button type="button" disabled={busy || uploading || historyLoading} className={activeTab === 'history' ? 'nav-item nav-item-active' : 'nav-item'} onClick={() => { setActiveTab('history'); void refreshHistory(); }}><MessageSquare size={17} /><span>历史会话</span></button></li>
              <li><button type="button" disabled={busy || uploading || historyLoading} className={activeTab === 'forecast' ? 'nav-item nav-item-active' : 'nav-item'} onClick={() => setActiveTab('forecast')}><TrendingUp size={17} /><span>月度预测</span></button></li>
            </ul>
          </nav>

          <div className="sidebar-footer">
            <div className="sidebar-status-title">运行状态</div>
            <div className="sidebar-status-desc">
              直连本地 FastAPI 与 DuckDB 只读引擎。
              {demoMode ? ' 已开启演示辅助入口（测试集载入与边界演示）。' : ''}
            </div>
          </div>
        </aside>

        <main className="app-main">
          {activeTab === 'forecast' && <ForecastView key={currentFile?.file_id ?? 'none'} currentFile={currentFile} requiresUpload={restored || Boolean(secondFile) || Boolean(fileUnavailable)} onUpload={() => setActiveTab('upload')} />}
          {activeTab === 'history' && <HistoryView sessions={historySessions} loading={historyLoading} error={historyError} onRefresh={() => void refreshHistory()} onOpen={(id) => void openHistory(id)} />}
          {activeTab === 'upload' && (
            <UploadView
              demoMode={demoMode}
              currentFile={currentFile}
              uploading={uploading}
              uploadError={uploadError}
              onUploadFile={handleUploadFile}
              onLoadDemoSample={handleLoadDemoSample}
              onLoadDemoTimeSample={handleLoadDemoTimeSample}
              onNavigate={(tab) => { if (!busy) setActiveTab(tab); }}
            />
          )}
          {activeTab === 'overview' && (
            <OverviewView currentFile={currentFile} onNavigate={setActiveTab} />
          )}
          {activeTab === 'chat' && (
            <ChatView
              demoMode={demoMode}
              currentFile={currentFile}
              items={chatItems}
              busy={busy}
              hasPendingClarification={hasPendingClarification}
              questionMode={questionMode}
              fileUnavailable={fileUnavailable}
              classicUnavailable={restored || Boolean(agentSessionId)}
              secondFile={secondFile}
              attachError={attachError}
              onAttachFile={handleAttachFile}
              onModeChange={setQuestionMode}
              onSendQuestion={(q) => void handleSendQuestion(q)}
              onConfirmClarification={(itemId, cId, key, label) =>
                void handleConfirmClarification(itemId, cId, key, label)
              }
              onCancelClarification={handleCancelClarification}
              onClearChat={() => {
                setChatItems([]);
                setSqlDrawer(null);
                setAgentSessionId(null);
                setSecondFile(null);
              }}
              onOpenSql={setSqlDrawer}
              onNavigate={(tab) => { if (!busy) setActiveTab(tab); }}
              onLoadDemoSample={handleLoadDemoSample}
              onLoadDemoTimeSample={handleLoadDemoTimeSample}
            />
          )}
        </main>
      </div>

      <SqlDrawer payload={sqlDrawer} onClose={() => setSqlDrawer(null)} />
    </div>
  );
}

export default App;
