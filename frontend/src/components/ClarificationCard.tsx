import { useState } from 'react';
import { CheckCircle2, Clock, HelpCircle, Loader2, XCircle } from 'lucide-react';
import type { ConfirmedStep } from '../types';

interface ClarificationCardProps {
  originalQuestion: string;
  ruleId: string;
  prompt: string;
  options: Record<string, string>;
  stepNumber: number;
  previousSteps: ConfirmedStep[];
  resolvedChoiceKey?: string;
  resolvedChoiceLabel?: string;
  submitting?: boolean;
  expiredOrCancelled?: boolean;
  disabled?: boolean;
  onConfirm: (choiceKey: string, choiceLabel: string) => void;
  onCancel: () => void;
}

const RULE_HINTS: Record<string, Record<string, string>> = {
  metric: {
    quantity: '按“销售数量”字段聚合，适合比较件数与出货量',
    amount: '按“订单金额”字段聚合，适合比较营收贡献',
  },
  order_status: {
    completed: '推荐：排除已取消订单，反映真实成交业绩',
    all: '包含已完成与已取消订单，反映全量下单规模',
  },
};

export function ClarificationCard({
  originalQuestion,
  ruleId,
  prompt,
  options,
  stepNumber,
  previousSteps,
  resolvedChoiceKey,
  resolvedChoiceLabel,
  submitting,
  expiredOrCancelled,
  disabled,
  onConfirm,
  onCancel,
}: ClarificationCardProps) {
  const entries = Object.entries(options);
  const [selectedKey, setSelectedKey] = useState<string>(entries[0]?.[0] ?? '');

  const isResolved = Boolean(resolvedChoiceKey);
  const isLocked = isResolved || Boolean(expiredOrCancelled) || Boolean(submitting);

  const handleSubmit = () => {
    if (!selectedKey || isLocked || disabled) {
      return;
    }
    const label = options[selectedKey] ?? selectedKey;
    onConfirm(selectedKey, label);
  };

  return (
    <div className={`assistant-card clarification-card ${isResolved ? 'clarification-resolved' : ''}`}>
      <div className="clarification-header">
        <div className="clarification-title-wrap">
          {isResolved ? (
            <CheckCircle2 size={18} className="icon-green" />
          ) : expiredOrCancelled ? (
            <XCircle size={18} className="icon-muted" />
          ) : (
            <HelpCircle size={18} className="icon-blue" />
          )}
          <span className="clarification-badge">
            {isResolved
              ? `已确认口径 · 第 ${stepNumber} 步`
              : expiredOrCancelled
                ? '已取消澄清'
                : `需要确认计算口径 · 第 ${stepNumber} 步`}
          </span>
        </div>
        {!isResolved && !expiredOrCancelled && (
          <span className="clarification-ttl">
            <Clock size={13} /> 15 分钟内单次有效
          </span>
        )}
      </div>

      <div className="clarification-context">
        <span className="context-label">针对提问：</span>
        <span className="context-question">{originalQuestion}</span>
      </div>

      {previousSteps.length > 0 && (
        <div className="confirmed-pills-row">
          <span className="small-text">已确认：</span>
          {previousSteps.map((step) => (
            <span key={`${step.id}-${step.choiceKey}`} className="evidence-pill">
              {step.choiceLabel}
            </span>
          ))}
        </div>
      )}

      <div className="clarification-prompt">{prompt}</div>

      {isResolved ? (
        <div className="resolved-choice-summary">
          已选择：<strong>{resolvedChoiceLabel}</strong>
          <code className="mono key-tag">{resolvedChoiceKey}</code>
        </div>
      ) : expiredOrCancelled ? (
        <div className="small-text">你已取消本次口径确认，可直接重新输入问题。</div>
      ) : (
        <>
          <div className="clarification-options" role="radiogroup" aria-label={prompt}>
            {entries.map(([key, label]) => {
              const checked = selectedKey === key;
              const hint = RULE_HINTS[ruleId]?.[key];
              return (
                <label
                  key={key}
                  className={`clarification-option ${checked ? 'clarification-option-selected' : ''}`}
                >
                  <input
                    type="radio"
                    name={`clarify-${ruleId}-${stepNumber}`}
                    value={key}
                    checked={checked}
                    disabled={isLocked || disabled}
                    onChange={() => setSelectedKey(key)}
                  />
                  <div className="clarification-option-text">
                    <span className="option-label">{label}</span>
                    {hint && <span className="option-hint">{hint}</span>}
                  </div>
                  <code className="mono option-key">{key}</code>
                </label>
              );
            })}
          </div>

          <div className="clarification-actions">
            <button
              type="button"
              className="btn btn-ghost"
              disabled={isLocked || disabled}
              onClick={onCancel}
            >
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!selectedKey || isLocked || disabled}
              onClick={handleSubmit}
            >
              {submitting ? (
                <>
                  <Loader2 size={15} className="spin" /> 提交中…
                </>
              ) : (
                '确认并继续分析'
              )}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
