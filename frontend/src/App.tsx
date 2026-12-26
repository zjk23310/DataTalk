import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Database,
  FileText,
  FileSpreadsheet,
  History as HistoryIcon,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Upload,
} from 'lucide-react';
import { postQuestion, uploadCsvFile } from './api/client';
import { askHistory, attachHistoryFile, createHistory, deleteHistory, getHistory, listHistory, removeHistoryFile, rerunPlan, type HistoryFile, type HistorySession, type HistorySummary } from './api/history';
import type { ReportItemInput } from './api/reports';
import { historyToChat } from './utils/history';
import { HistoryView } from './components/HistoryView';
import { ChatView } from './components/ChatView';
import { OverviewView } from './components/OverviewView';
import { ReportView } from './components/ReportView';
import { SqlDrawer } from './components/SqlDrawer';
import { UploadView } from './components/UploadView';
import { DEFAULT_SESSION_LIMITS, formatFileSize, MAX_DATA_TABLES, MAX_SESSION_BYTES, MAX_UPLOAD_MB, type SessionLimits } from './utils/fileQuota';
import type {
  ActiveTab,
  AgentPlanStep,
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

function asHistoryFile(file: FileInfo): HistoryFile {
  const history = file as Partial<HistoryFile>;
  return { ...file, available: history.available ?? true, message: history.message ?? '' };
}

function limitsFromSession(session: Pick<HistorySession, 'max_files' | 'max_bytes'>): SessionLimits {
  return {
    maxFiles: session.max_files ?? MAX_DATA_TABLES,
    maxBytes: session.max_bytes ?? MAX_SESSION_BYTES,
  };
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
  const [sessionLimits, setSessionLimits] = useState<SessionLimits>(DEFAULT_SESSION_LIMITS);
  const [reportDraft, setReportDraft] = useState<ReportItemInput[]>([]);
  const activeFile = sessionFiles.find(file => file.file_id === selectedFileId) ?? currentFile;

  const handleAddToReport = useCallback((item: ReportItemInput) => {
    setReportDraft((prev) => (prev.length >= 20 ? prev : [...prev, item]));
  }, []);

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
      setSessionLimits(limitsFromSession(session));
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

  const activeChatFileId = selectedFileId ?? currentFile?.file_id ?? null;
  const hasPendingClarification = useMemo(
    () =>
      chatItems.some(
        (item) =>
          item.kind === 'clarification' &&
          !item.resolvedChoiceKey &&
          !item.expiredOrCancelled &&
          (!item.fileId || item.fileId === activeChatFileId),
      ),
    [chatItems, activeChatFileId],
  );

  const handleDeleteSession = useCallback(async (id: string) => {
    const result = await deleteHistory(id);
    if (!result.ok) {
      setHistoryError(result.error.message);
      return;
    }
    // “开始新对话”后可能仍在使用刚被删除的会话文件。
    if (id === agentSessionId || (currentFile && result.data.files_deleted?.includes(currentFile.file_id))) {
      setAgentSessionId(null);
      setChatItems([]);
      setSqlDrawer(null);
      setRestored(false);
      setCurrentFile(null);
      setSessionFiles([]);
      setSelectedFileId(null);
      setSessionLimits(DEFAULT_SESSION_LIMITS);
      setFileUnavailable(null);
      setAttachError(null);
      setUploadError(null);
    }
    setHistoryError(null);
    void refreshHistory();
  }, [agentSessionId, currentFile, refreshHistory]);

  const applyUploadSuccess = useCallback((fileInfo: FileInfo) => {
    // Per api-draft.md: new successful upload immediately invalidates old ID,
    // so clear previous results and clarification state.
    setCurrentFile(fileInfo);
    setSessionFiles([asHistoryFile(fileInfo)]);
    setSessionLimits(DEFAULT_SESSION_LIMITS);
    setSelectedFileId(fileInfo.file_id);
    setUploadError(null);
    setChatItems([]);
    setSqlDrawer(null);
    setAgentSessionId(null);
    setFileUnavailable(null);
    setRestored(false);
    setAttachError(null);
  }, []);

  const handleAttachFiles = async (files: File[], sheet?: string): Promise<boolean> => {
    if (!currentFile || busy || files.length === 0) return false;
    const remainingTables = Math.max(0, sessionLimits.maxFiles - sessionFiles.length);
    if (files.length > remainingTables) {
      setAttachError(`单个会话最多 ${sessionLimits.maxFiles} 个数据表，当前还能添加 ${remainingTables} 个。`);
      return false;
    }
    const selectedBytes = files.reduce((total, file) => total + file.size, 0);
    const existingBytes = sessionFiles.reduce((total, file) => total + (file.size_bytes ?? 0), 0);
    if (existingBytes + selectedBytes > sessionLimits.maxBytes) {
      setAttachError(`所选文件加入后会使会话累计大小超过 ${formatFileSize(sessionLimits.maxBytes)}，请分批添加或精简文件。`);
      return false;
    }
    setBusy(true);
    setAttachError(null);
    let attachedAny = false;
    const trimmedSheet = typeof sheet === 'string' ? sheet.trim() : '';
    try {
      let id = agentSessionId;
      if (!id) {
        const created = await createHistory(currentFile.file_id);
        if (!created.ok) { setAttachError(created.error.message); return false; }
        id = created.data.session_id;
        setAgentSessionId(id);
        setSessionLimits(limitsFromSession(created.data));
        setQuestionMode('agent');
      }
      for (const file of files) {
        if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
          setAttachError(`“${file.name}”超过单次上传 ${MAX_UPLOAD_MB} MB 上限。`);
          break;
        }
        const isXlsx = /\.xlsx$/i.test(file.name);
        const uploaded = await uploadCsvFile(file, {
          sheet: isXlsx && trimmedSheet ? trimmedSheet : undefined,
        });
        if (!uploaded.ok) { setAttachError(uploaded.error.message); break; }
        const attached = await attachHistoryFile(id, uploaded.data.file_id);
        if (!attached.ok) { setAttachError(attached.error.message); break; }
        attachedAny = true;
        const nextFiles = attached.data.files ?? [...sessionFiles, asHistoryFile(uploaded.data)];
        setSessionFiles(nextFiles);
        setSessionLimits(limitsFromSession(attached.data));
        setSelectedFileId((selected) => selected ?? nextFiles[0]?.file_id ?? null);
      }
      if (attachedAny) setRestored(true);
      void refreshHistory();
    } finally { setBusy(false); }
    return attachedAny;
  };

  const handleRemoveFile = async (fileId: string): Promise<boolean> => {
    if (!agentSessionId || busy) return false;
    const target = sessionFiles.find((file) => file.file_id === fileId);
    if (!target) return false;
    if (target.file_id === currentFile?.file_id) {
      setAttachError('第一份主数据表不能单独移除；如需更换主文件，请删除会话后重新创建。');
      return false;
    }
    setBusy(true);
    setAttachError(null);
    try {
      const result = await removeHistoryFile(agentSessionId, fileId);
      if (!result.ok) {
        setAttachError(result.error.message);
        return false;
      }
      const nextFiles = result.data.files ?? sessionFiles.filter((file) => file.file_id !== fileId);
      const nextPrimary = result.data.file ?? currentFile ?? nextFiles[0];
      setSessionFiles(nextFiles);
      setSessionLimits(limitsFromSession(result.data));
      if (nextPrimary) setCurrentFile(asHistoryFile(nextPrimary));
      const fallbackFileId = nextPrimary?.file_id ?? nextFiles[0]?.file_id ?? null;
      setSelectedFileId((selected) =>
        selected === fileId || !nextFiles.some((file) => file.file_id === selected)
          ? fallbackFileId
          : selected,
      );
      const unavailable = nextFiles.find((file) => !file.available);
      setFileUnavailable(unavailable ? unavailable.message : null);
      void refreshHistory();
      return true;
    } finally {
      setBusy(false);
    }
  };

  const handleUploadFile = async (file: File, sheet?: string): Promise<boolean> => {
    setUploading(true);
    setUploadError(null);
    const trimmedSheet = typeof sheet === 'string' ? sheet.trim() : '';
    const isXlsx = /\.xlsx$/i.test(file.name);
    try {
      const result = await uploadCsvFile(file, {
        sheet: isXlsx && trimmedSheet ? trimmedSheet : undefined,
      });
      if (result.ok) {
        applyUploadSuccess(result.data);
        void refreshHistory();
        return true;
      }
      // Per api-draft.md: failed upload preserves previous valid file.
      setUploadError(result.error);
      return false;
    } finally {
      setUploading(false);
    }
  };

  const ensureAgentSession = useCallback(
    async (fileId: string): Promise<string | null> => {
      if (agentSessionId) {
        return agentSessionId;
      }
      const created = await createHistory(fileId);
      if (!created.ok) {
        setAttachError(created.error.message);
        return null;
      }
      setAgentSessionId(created.data.session_id);
      setQuestionMode('agent');
      return created.data.session_id;
    },
    [agentSessionId],
  );

  const appendApiOutcome = (
    loadingId: string | null,
    originalQuestion: string,
    response: QuestionApiResponse,
    confirmedSteps: ConfirmedStep[],
    stepNumber: number,
    mode: QuestionMode,
    fallbackFileId: string,
    userItemId?: string,
  ) => {
    if (response.status !== 'error' && typeof response.session_id === 'string' && response.session_id) {
      setAgentSessionId(response.session_id);
    }
    const outcomeFileId =
      response.status === 'success'
        ? response.file_id ?? response.scope?.file_id ?? response.context?.file_id ?? fallbackFileId
        : fallbackFileId;
    setChatItems((prev) => {
      let withoutLoading = prev.filter((item) => item.id !== loadingId);
      if (response.status === 'success' && userItemId && outcomeFileId !== fallbackFileId) {
        withoutLoading = withoutLoading.map((item) =>
          item.id === userItemId && item.kind === 'user'
            ? { ...item, fileId: outcomeFileId }
            : item,
        );
      }

      if (response.status === 'clarification_required') {
        const card: ChatItem = {
          id: nextId('clarify'),
          kind: 'clarification',
          mode,
          fileId: fallbackFileId,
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
          fileId: outcomeFileId,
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
        fileId: fallbackFileId,
        originalQuestion,
        error: response,
        timestamp: nowTime(),
      };
      return [...withoutLoading, errorCard];
    });
  };

  const handleRerun = async (messageId: string, steps: AgentPlanStep[]) => {
    if (!agentSessionId || !currentFile || busy || fileUnavailable) {
      return '当前无法调整，请检查原会话和数据表。';
    }
    const fileId = selectedFileId ?? currentFile.file_id;
    setBusy(true);
    try {
      const response = await rerunPlan(agentSessionId, messageId, fileId, steps);
      if (response.status === 'error') return response.message;
      const question = '调整分析条件并重新计算';
      const id = nextId('user');
      setChatItems(prev => [...prev, { id, kind: 'user', fileId, text: question, timestamp: nowTime() }]);
      appendApiOutcome(null, question, response, [], 1, 'agent', fileId, id);
    } finally {
      setBusy(false);
    }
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
    const targetFileId = selectedFileId ?? currentFile.file_id;
    const userItem: ChatItem = {
      id: nextId('user'),
      kind: 'user',
      fileId: targetFileId,
      text: trimmed,
      timestamp: nowTime(),
    };
    const loadingId = nextId('loading');
    const loadingItem: ChatItem = {
      id: loadingId,
      kind: 'loading',
      mode,
      fileId: targetFileId,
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
            appendApiOutcome(loadingId, trimmed, created.error, [], 1, mode, targetFileId);
            return;
          }
          sessionId = created.data.session_id;
          setAgentSessionId(sessionId);
        }
        response = await askHistory(sessionId, { question: trimmed, file_id: targetFileId });
      } else {
        response = await postQuestion({ file_id: currentFile.file_id, question: trimmed });
      }
      appendApiOutcome(loadingId, trimmed, response, [], 1, mode, targetFileId, userItem.id);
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

    const targetFileId = target.fileId ?? selectedFileId ?? currentFile.file_id;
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
        fileId: targetFileId,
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
        targetFileId,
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
          {activeFile && (
            <button
              type="button"
              className="header-file-pill"
              onClick={() => setActiveTab('overview')}
              title="查看当前数据概览"
            >
              <FileSpreadsheet size={14} />
              <span>{activeFile.filename}</span>
              <span className="header-file-meta">
                {activeFile.row_count} 行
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
                  {activeFile && <span className="nav-count">{activeFile.columns.length}</span>}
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
                  className={activeTab === 'report' ? 'nav-item nav-item-active' : 'nav-item'}
                  title={sidebarCollapsed ? '分析报告' : undefined}
                  disabled={busy || uploading || historyLoading}
                  onClick={() => setActiveTab('report')}
                >
                  <FileText size={17} />
                  <span className="nav-label">分析报告</span>
                  {reportDraft.length > 0 && <span className="nav-count">{reportDraft.length}</span>}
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
          <div className="tab-panel" hidden={activeTab !== 'history'}>
            <HistoryView sessions={historySessions} loading={historyLoading} error={historyError} onRefresh={() => void refreshHistory()} onOpen={(id) => void openHistory(id)} onDelete={handleDeleteSession} />
          </div>
          <div className="tab-panel" hidden={activeTab !== 'upload'}>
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
          </div>
          <div className="tab-panel" hidden={activeTab !== 'overview'}>
            <OverviewView key={activeFile?.file_id} currentFile={activeFile} sessionId={agentSessionId}
              onNavigate={setActiveTab} />
          </div>
          <div className="tab-panel tab-panel-chat" hidden={activeTab !== 'chat'}>
            <ChatView
              key={currentFile?.file_id}
              currentFile={currentFile}
              items={chatItems}
              busy={busy}
              hasPendingClarification={hasPendingClarification}
              questionMode={questionMode}
              fileUnavailable={fileUnavailable}
              classicUnavailable={restored || Boolean(agentSessionId) || sessionFiles.length > 1}
              files={sessionFiles}
              selectedFileId={selectedFileId ?? currentFile?.file_id ?? ''}
              sessionId={agentSessionId}
              onSelectFile={setSelectedFileId}
              onRemoveFile={handleRemoveFile}
              maxFiles={sessionLimits.maxFiles}
              maxBytes={sessionLimits.maxBytes}
              attachError={attachError}
              onAttachFile={handleAttachFiles}
              onModeChange={setQuestionMode}
              onSendQuestion={(q) => void handleSendQuestion(q)}
              onRerun={handleRerun}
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
                setSessionLimits(DEFAULT_SESSION_LIMITS);
                setSelectedFileId(currentFile.file_id);
                setFileUnavailable(null);
              }}
              onOpenSql={setSqlDrawer}
              onAddToReport={handleAddToReport}
              onNavigate={(tab) => { if (!busy) setActiveTab(tab); }}
              ensureSessionId={ensureAgentSession}
            />
          </div>
          <div className="tab-panel" hidden={activeTab !== 'report'}>
            <ReportView
              draftItems={reportDraft}
              onClearDraft={() => setReportDraft([])}
              onRemoveDraftItem={(index) => setReportDraft((prev) => prev.filter((_, i) => i !== index))}
            />
          </div>
        </main>
      </div>

      <nav className="mobile-tabbar" aria-label="手机端主导航">
        <button
          type="button"
          className={activeTab === 'upload' ? 'mobile-tab mobile-tab-active' : 'mobile-tab'}
          disabled={busy || historyLoading || uploading}
          onClick={() => setActiveTab('upload')}
        >
          <Upload size={19} />
          <span>上传数据</span>
        </button>
        <button
          type="button"
          className={activeTab === 'overview' ? 'mobile-tab mobile-tab-active' : 'mobile-tab'}
          disabled={busy || historyLoading || uploading}
          onClick={() => setActiveTab('overview')}
        >
          <Database size={19} />
          <span>数据概览</span>
        </button>
        <button
          type="button"
          className={activeTab === 'chat' ? 'mobile-tab mobile-tab-active' : 'mobile-tab'}
          disabled={busy || historyLoading || uploading}
          onClick={() => setActiveTab('chat')}
        >
          <MessageSquare size={19} />
          <span>对话分析</span>
        </button>
        <button
          type="button"
          className={activeTab === 'report' ? 'mobile-tab mobile-tab-active' : 'mobile-tab'}
          disabled={busy || historyLoading || uploading}
          onClick={() => setActiveTab('report')}
        >
          <FileText size={19} />
          <span>报告</span>
        </button>
        <button
          type="button"
          className={activeTab === 'history' ? 'mobile-tab mobile-tab-active' : 'mobile-tab'}
          disabled={busy || uploading || historyLoading}
          onClick={() => { setActiveTab('history'); void refreshHistory(); }}
        >
          <HistoryIcon size={19} />
          <span>历史会话</span>
        </button>
      </nav>

      <SqlDrawer payload={sqlDrawer} onClose={() => setSqlDrawer(null)} />
    </div>
  );
}

export default App;
