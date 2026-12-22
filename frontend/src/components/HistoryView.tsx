import type { HistorySummary } from '../api/history';

interface Props {
  sessions: HistorySummary[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onOpen: (id: string) => void;
}

export function HistoryView({ sessions, loading, error, onRefresh, onOpen }: Props) {
  return <div className="page-container">
    <div className="page-header"><div><h1>历史会话</h1><p className="page-subtitle">打开之前的 Agent 分析，查看结果并继续提问。</p></div>
      <button className="btn btn-secondary" disabled={loading} onClick={onRefresh}>刷新</button>
    </div>
    {error && <div className="banner banner-danger" role="alert">{error}</div>}
    {loading && <p>正在读取历史会话…</p>}
    {!loading && !error && sessions.length === 0 && <div className="card">暂无历史会话。上传 CSV / Excel 后使用 Agent 提问即可保存。</div>}
    {sessions.map(session => <div className="card" key={session.session_id}>
      <h2>{session.title}</h2>
      <p className="small-text">{session.file.filename} · {session.files?.length ?? 1} 个数据表 · {session.message_count} 个问题 · {new Date(session.updated_at).toLocaleString('zh-CN')}</p>
      {session.last_question && <p className="small-text">最近提问：{session.last_question}</p>}
      {!session.file.available && <p className="banner banner-warning">{session.file.message}</p>}
      <button className="btn btn-primary" disabled={loading} onClick={() => onOpen(session.session_id)}>打开会话</button>
    </div>)}
  </div>;
}
