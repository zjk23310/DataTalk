import { useState } from 'react';
import { AlertCircle, FileSpreadsheet, Loader2, MessageSquare, Trash2 } from 'lucide-react';
import type { HistorySummary } from '../api/history';

interface Props {
  sessions: HistorySummary[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => Promise<void>;
}

export function HistoryView({ sessions, loading, error, onRefresh, onOpen, onDelete }: Props) {
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDelete = async (id: string) => {
    setDeletingId(id);
    try {
      await onDelete(id);
      setConfirmId((current) => (current === id ? null : current));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1>历史会话</h1>
          <p className="page-subtitle">打开之前的 Agent 分析，查看结果并继续提问。</p>
        </div>
        <button type="button" className="btn btn-secondary" disabled={loading} onClick={onRefresh}>
          刷新
        </button>
      </div>
      {error && (
        <div className="banner banner-danger" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}
      {loading && sessions.length === 0 && <p className="small-text">正在读取历史会话…</p>}
      {!loading && !error && sessions.length === 0 && (
        <div className="card empty-state-card">
          <MessageSquare size={36} className="empty-icon" />
          <h2>暂无历史会话</h2>
          <p className="small-text">上传 CSV / Excel 后使用 Agent 提问即可保存。</p>
        </div>
      )}
      <div className="history-list">
        {sessions.map((session) => {
          const confirming = confirmId === session.session_id;
          const deleting = deletingId === session.session_id;
          return (
            <div className="card history-card" key={session.session_id}>
              <div className="history-card-main">
                <h2>{session.title}</h2>
                <p className="small-text">
                  <FileSpreadsheet size={13} /> {session.file.filename}
                  {session.file.sheet ? `（工作表 ${session.file.sheet}）` : ''} ·{' '}
                  {session.files?.length ?? 1} 个数据表 · {session.message_count} 个问题 ·{' '}
                  {new Date(session.updated_at).toLocaleString('zh-CN')}
                </p>
                {session.last_question && (
                  <p className="small-text">最近提问：{session.last_question}</p>
                )}
                {!session.file.available && (
                  <p className="banner banner-warning">{session.file.message}</p>
                )}
              </div>
              <div className="history-actions">
                {confirming ? (
                  <>
                    <span className="history-confirm-text">确认删除该会话？</span>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={deleting}
                      onClick={() => void handleDelete(session.session_id)}
                    >
                      {deleting ? <Loader2 size={14} className="spin" /> : <Trash2 size={14} />}
                      {deleting ? '删除中…' : '确认删除'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={deleting}
                      onClick={() => setConfirmId(null)}
                    >
                      取消
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={loading || deleting}
                      onClick={() => onOpen(session.session_id)}
                    >
                      打开会话
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={loading || deleting}
                      onClick={() => setConfirmId(session.session_id)}
                    >
                      <Trash2 size={14} /> 删除
                    </button>
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
