import {
  AlertCircle,
  AlertTriangle,
  Clock,
  Info,
  RefreshCw,
  ShieldAlert,
  Upload,
} from 'lucide-react';
import type { ApiErrorResponse, ColumnInfo } from '../types';
import { EXAMPLE_QUESTIONS, getErrorBehavior } from '../utils/errorMeta';

interface ErrorCardProps {
  originalQuestion: string;
  error: ApiErrorResponse;
  columns: ColumnInfo[];
  examples?: string[];
  onRetry: (question: string) => void;
  onSelectExample: (question: string) => void;
  onGoUpload: () => void;
  onGoOverview: () => void;
}

export function ErrorCard({
  originalQuestion,
  error,
  columns,
  examples,
  onRetry,
  onSelectExample,
  onGoUpload,
  onGoOverview,
}: ErrorCardProps) {
  const behavior = getErrorBehavior(error.code, error.httpStatus);

  const renderIcon = () => {
    if (behavior.code === 'POLICY_DENIED') {
      return <ShieldAlert size={19} className="icon-red" />;
    }
    if (behavior.code === 'TIMEOUT') {
      return <Clock size={19} className="icon-amber" />;
    }
    if (behavior.isRefuse) {
      return <Info size={19} className="icon-blue" />;
    }
    if (behavior.severity === 'warning') {
      return <AlertTriangle size={19} className="icon-amber" />;
    }
    return <AlertCircle size={19} className="icon-red" />;
  };

  return (
    <div className={`assistant-card error-card error-severity-${behavior.severity}`} role="alert">
      <div className="error-header">
        <div className="error-title-group">
          {renderIcon()}
          <span className="error-title">{behavior.title}</span>
          <span className={`error-badge error-badge-${behavior.severity}`}>{behavior.badge}</span>
        </div>
        <div className="error-code-meta">
          <code className="code-pill">{error.code}</code>
          {error.httpStatus ? <span className="muted-tag">HTTP {error.httpStatus}</span> : null}
        </div>
      </div>

      <p className="error-message">{error.message}</p>
      <p className="error-guidance">{behavior.guidance}</p>

      {behavior.showColumns && columns.length > 0 && (
        <div className="error-extra-block">
          <div className="error-extra-label">当前数据可用字段：</div>
          <div className="field-chip-grid">
            {columns.map((col) => (
              <span key={col.name} className="field-chip field-chip-compact">
                {col.name}
                <span className={`type-badge type-${col.type}`}>{col.type}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {behavior.showExamples && (
        <div className="error-extra-block">
          <div className="error-extra-label">可尝试的示例问题：</div>
          <div className="quick-chip-row">
            {(examples && examples.length > 0 ? examples : EXAMPLE_QUESTIONS).slice(0, 3).map((q) => (
              <button
                key={q}
                type="button"
                className="quick-chip"
                onClick={() => onSelectExample(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="error-actions">
        {behavior.retryable && (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => onRetry(originalQuestion)}
          >
            <RefreshCw size={14} /> 重新尝试
          </button>
        )}
        {behavior.suggestReupload && (
          <button type="button" className="btn btn-primary btn-sm" onClick={onGoUpload}>
            <Upload size={14} /> 前往重新上传 CSV
          </button>
        )}
        {behavior.showColumns && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onGoOverview}>
            查看数据概览
          </button>
        )}
        {!behavior.retryable && !behavior.suggestReupload && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => onSelectExample(originalQuestion)}
          >
            重新编辑此问题
          </button>
        )}
      </div>
    </div>
  );
}
