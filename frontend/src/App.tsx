import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Database,
  FileSpreadsheet,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  TrendingUp,
  Upload,
} from 'lucide-react';
import { postQuestion, uploadCsvFile } from './api/client';
import { askHistory, attachHistoryFile, createHistory, getHistory, listHistory, type HistoryFile, type HistorySummary } from './api/history';
import { historyToChat } from './utils/history';
import { HistoryView } from './components/HistoryView';
import { ForecastView } from './components/ForecastView';
import { ChatView } from './components/ChatView';
import { OverviewView } from './components/OverviewView';
import { SqlDrawer } from './components/SqlDrawer';
import { UploadView } from './components/UploadView';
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

const MAX_UPLOAD_MB = 100;
const MAX_DATA_TABLES = 20;

function asHistoryFile(file: FileInfo): HistoryFile {
  const history = file as Partial<HistoryFile>;
  return { ...file, available: history.available ?? true, message: history.message ?? '' };
}

export function App() {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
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
  const [sessionFiles, setSessionFiles] = useState<HistoryFile[]>([]);
  const [selectedFileId, setSelectedFileId] = useState<string | null>(null);
  const [attachError, setAttachError] = useState<string | null>(null);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    const result = await listHistory();
    if (result.ok) { setHistorySessions(result.data.sessions); setHistoryError(null); }
    else setHistoryError(result.error.message);
    setHistoryLoading(false);
  }, []);

  useEffect(() => {
    if (activeTab === 'upload') {
      void refreshHistory();
    }
  }, [activeTab, refreshHistory]);

  const openHistory = async (id: string) => {
    setHistoryLoading(true);
    const result = await getHistory(id);
    if (result.ok) {
      const session = result.data;
      const files = session.files ?? [session.file];
      setCurrentFile(session.file);
      setSessionFiles(files);
      setSelectedFileId(session.file.file_id);
      const unavailable = files.find((f) => !f.available);
      setFileUnavailable(unavailable ? unavailable.message : null);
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
    setSessionFiles([asHistoryFile(fileInfo)]);
    setSelectedFileId(fileInfo.file_id);
    setUploadError(null);
    setChatItems([]);
    setSqlDrawer(null);
    setAgentSessionId(null);
    setFileUnavailable(null);
    setRestored(false);
    setAttachError(null);
  }, []);

  const handleAttachFiles = async (files: File[]) => {
    if (!currentFile || busy || files.length === 0) return;
    if (sessionFiles.length + files.length > MAX_DATA_TABLES) {
      setAttachError(`单个会话最多 ${MAX_DATA_TABLES} 个数据表，当前还能添加 ${Math.max(0, MAX_DATA_TABLES - sessionFiles.length)} 个。`);
      return;
    }
    const selectedBytes = files.reduce((total, file) => total + file.size, 0);
    const existingBytes = sessionFiles.reduce((total, file) => total + (file.size_bytes ?? 0), 0);
    if (existingBytes + selectedBytes > MAX_UPLOAD_MB * 1024 * 1024) {
      setAttachError('所选文件加入后会使会话累计大小超过 100 MB，请分批添加或精简文件。');
      return;
    }
    setBusy(true);
    setAttachError(null);
    let attachedAny = false;
    try {
      let id = agentSessionId;
      if (!id) {
        const created = await createHistory(currentFile.file_id);
        if (!created.ok) { setAttachError(created.error.message); return; }
        id = created.data.session_id;
        setAgentSessionId(id);
        setQuestionMode('agent');
      }
      for (const file of files) {
        if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
          setAttachError(`“${file.name}”超过单次上传 ${MAX_UPLOAD_MB} MB 上限。`);
          break;
        }
        const uploaded = await uploadCsvFile(file);
        if (!uploaded.ok) { setAttachError(uploaded.error.message); break; }
        const attached = await attachHistoryFile(id, uploaded.data.file_id);
        if (!attached.ok) { setAttachError(attached.error.message); break; }
        attachedAny = true;
        const nextFiles = attached.data.files ?? [...sessionFiles, asHistoryFile(uploaded.data)];
        setSessionFiles(nextFiles);
        setSelectedFileId((selected) => selected ?? nextFiles[0]?.file_id ?? null);
      }
      if (attachedAny) setRestored(true);
      void refreshHistory();
    } finally { setBusy(false); }
  };

  const handleUploadFile = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const result = await uploadCsvFile(file);
      if (result.ok) {
        applyUploadSuccess(result.data);
        void refreshHistory();
      } else {
        // Per api-draft.md: failed upload preserves previous valid file.
        setUploadError(result.error);
      }
    } finally {
      setUploading(false);
    }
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
        response = await askHistory(sessionId, {
          question: trimmed,
          file_id: selectedFileId ?? currentFile.file_id,
        });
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
              <span className="header-file-meta">
                {currentFile.row_count} 行
                {sessionFiles.length > 1 ? ` · ${sessionFiles.length} 个数据表` : ''}
              </span>
            </button>
          )}
        </div>
      </header>

      <div className="app-body">
        <aside className={sidebarCollapsed ? 'app-sidebar app-sidebar-collapsed' : 'app-sidebar'}>
          <div className="sidebar-top">
            {!sidebarCollapsed && <div className="sidebar-heading">工作区</div>}
            <button
              type="button"
              className="sidebar-toggle"
              aria-expanded={!sidebarCollapsed}
              aria-label={sidebarCollapsed ? '展开工作区' : '折叠工作区'}
              title={sidebarCollapsed ? '展开工作区' : '折叠工作区'}
              onClick={() => setSidebarCollapsed((prev) => !prev)}
            >
              {sidebarCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
            </button>
          </div>
          <nav aria-label="主导航">
            <ul className="sidebar-nav">
              <li>
                <button
                  type="button"
                  className={activeTab === 'upload' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '上传数据' : undefined}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('upload')}
                >
                  <Upload size={17} />
                  <span className="nav-label">上传数据</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'overview' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '数据概览' : undefined}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('overview')}
                >
                  <Database size={17} />
                  <span className="nav-label">数据概览</span>
                  {currentFile && <span className="nav-count">{currentFile.columns.length}</span>}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'chat' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '对话分析' : undefined}
                  disabled={busy || historyLoading || uploading}
                  onClick={() => setActiveTab('chat')}
                >
                  <MessageSquare size={17} />
                  <span className="nav-label">对话分析</span>
                  {chatItems.length > 0 && (
                    <span className="nav-count">
                      {chatItems.filter((i) => i.kind === 'user').length}
                    </span>
                  )}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'history' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '历史会话' : undefined}
                  disabled={busy || uploading || historyLoading}
                  onClick={() => { setActiveTab('history'); void refreshHistory(); }}
                >
                  <MessageSquare size={17} />
                  <span className="nav-label">历史会话</span>
                </button>
              </li>
              <li>
                <button
                  type="button"
                  className={activeTab === 'forecast' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '月度预测' : undefined}
                  disabled={busy || uploading || historyLoading}
                  onClick={() => setActiveTab('forecast')}
                >
                  <TrendingUp size={17} />
                  <span className="nav-label">月度预测</span>
                </button>
              </li>
            </ul>
          </nav>

          {!sidebarCollapsed && (
            <div className="sidebar-footer">
              <div className="sidebar-status-title">运行状态</div>
              <div className="sidebar-status-desc">
                本地 FastAPI 与 DuckDB 只读引擎，会话和文件保存在本机。
              </div>
            </div>
          )}
        </aside>

        <main className="app-main">
          {activeTab === 'forecast' && <ForecastView key={currentFile?.file_id ?? 'none'} currentFile={currentFile} requiresUpload={restored || sessionFiles.length > 1 || Boolean(fileUnavailable)} onUpload={() => setActiveTab('upload')} />}
          {activeTab === 'history' && <HistoryView sessions={historySessions} loading={historyLoading} error={historyError} onRefresh={() => void refreshHistory()} onOpen={(id) => void openHistory(id)} />}
          {activeTab === 'upload' && (
            <UploadView
              currentFile={currentFile}
              uploading={uploading}
              uploadError={uploadError}
              historySessions={historySessions}
              historyLoading={historyLoading}
              historyError={historyError}
              onRefreshHistory={() => void refreshHistory()}
              onOpenHistory={(id) => void openHistory(id)}
              onUploadFile={handleUploadFile}
              onNavigate={(tab) => { if (!busy) setActiveTab(tab); }}
            />
          )}
          {activeTab === 'overview' && (
            <OverviewView currentFile={currentFile} onNavigate={setActiveTab} />
          )}
          {activeTab === 'chat' && (
            <ChatView
              currentFile={currentFile}
              items={chatItems}
              busy={busy}
              hasPendingClarification={hasPendingClarification}
              questionMode={questionMode}
              fileUnavailable={fileUnavailable}
              classicUnavailable={restored || Boolean(agentSessionId) || sessionFiles.length > 1}
              files={sessionFiles}
              selectedFileId={selectedFileId ?? currentFile?.file_id ?? ''}
              onSelectFile={setSelectedFileId}
              attachError={attachError}
              onAttachFile={handleAttachFiles}
              onModeChange={setQuestionMode}
              onSendQuestion={(q) => void handleSendQuestion(q)}
              onConfirmClarification={(itemId, cId, key, label) =>
                void handleConfirmClarification(itemId, cId, key, label)
              }
              onCancelClarification={handleCancelClarification}
              onClearChat={() => {
                if (!currentFile) return;
                setChatItems([]);
                setSqlDrawer(null);
                setAgentSessionId(null);
                setSessionFiles([asHistoryFile(currentFile)]);
                setSelectedFileId(currentFile.file_id);
                setFileUnavailable(null);
              }}
              onOpenSql={setSqlDrawer}
              onNavigate={(tab) => { if (!busy) setActiveTab(tab); }}
            />
          )}
        </main>
      </div>

      <SqlDrawer payload={sqlDrawer} onClose={() => setSqlDrawer(null)} />
    </div>
  );
}

export default App;
