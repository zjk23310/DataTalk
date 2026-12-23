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
    completed: '只统计订单状态为“已完成”的记录',
    all: '保留所有订单状态，包括已取消和待处理的记录',
  },
  input_unit: {
    seconds: '原始数据中的数值按秒解释',
    minutes: '原始数据中的数值按分钟解释',
    hours: '原始数据中的数值按小时解释',
  },
  output_unit: {
    seconds: '结果换算为秒展示',
    minutes: '结果换算为分钟展示',
    hours: '结果换算为小时展示',
  },
  unit: {
    seconds: '计算结果以秒展示',
    minutes: '计算结果以分钟展示',
    hours: '计算结果以小时展示',
  },
  timezone: {
    UTC: '起止时间按 UTC 解释，跨天按 UTC 本地日期划分',
    'Asia/Shanghai': '起止时间按中国标准时间解释，跨天按上海本地日期划分',
  },
  cross_day: {
    split: '跨午夜记录按自然日拆分到各天',
    start_day: '整条记录全部计入开始日期',
  },
  overlap: {
    separate: '每条记录分别累计',
    union: '同一分组内重叠区间合并后只计一次',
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
  const [selectedKey, setSelectedKey] = useState<string>(ruleId === 'comparison_metric' ? '' : entries[0]?.[0] ?? '');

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
              ? `已确认分析口径 · 第 ${stepNumber} 步`
              : expiredOrCancelled
                ? '澄清已失效或取消'
                : `需要确认分析口径 · 第 ${stepNumber} 步`}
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
      {!isLocked && <p className="small-text">选择与你的问题相符的一项，再确认继续。若不确定，可先取消并查看数据概览。</p>}

      {isResolved ? (
        <div className="resolved-choice-summary">
          已选择：<strong>{resolvedChoiceLabel}</strong>
          <code className="mono key-tag">{resolvedChoiceKey}</code>
        </div>
      ) : expiredOrCancelled ? (
        <div className="small-text">本次口径确认已失效或被取消，请重新发起提问。</div>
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
