import type { ConfirmedStep, QuerySuccessResponse } from '../types';

export const CLARIFICATION_KEY_LABEL: Record<string, string> = {
  derive: '临时字段',
  sum_product: '乘积合计',
  multi_aggregate: '多指标汇总',
  metric: '指标口径',
  order_status: '订单范围',
  input_unit: '原始单位',
  output_unit: '输出单位',
  unit: '输出单位',
  timezone: '时区',
  cross_day: '跨天规则',
  overlap: '重叠规则',
  application_duration_scope: '分组与时长口径',
};

export const CLARIFICATION_OPTION_LABEL: Record<string, Record<string, string>> = {
  derive: { confirm: '已确认计算口径', cancel: '已取消' },
  sum_product: { confirm: '已确认公式和范围', cancel: '已取消' },
  multi_aggregate: { confirm: '已确认各项指标和范围', cancel: '已取消' },
  metric: { quantity: '销售数量', amount: '销售金额' },
  order_status: { completed: '仅已完成订单', all: '全部订单（含已取消订单）' },
  unit: { seconds: '秒', minutes: '分钟', hours: '小时' },
  input_unit: { seconds: '秒', minutes: '分钟', hours: '小时' },
  output_unit: { seconds: '秒', minutes: '分钟', hours: '小时' },
  timezone: { UTC: 'UTC', 'Asia/Shanghai': '中国标准时间（上海）' },
  cross_day: { split: '按自然日拆分', start_day: '全部计入开始日期' },
  overlap: { separate: '分别累计每条记录', union: '合并重叠时间后统计' },
  application_duration_scope: { process: '按 Process 分组，逐条累计时长', name: '按 Name 分组，逐条累计时长' },
};

export function clarificationKeyLabel(key: string): string {
  return CLARIFICATION_KEY_LABEL[key] ?? key;
}

export function clarificationValueLabel(key: string, value: string): string {
  return CLARIFICATION_OPTION_LABEL[key]?.[value] ?? value;
}

export function resolveResultUnit(
  data: Pick<QuerySuccessResponse, 'unit' | 'clarifications'>,
  confirmedSteps: ConfirmedStep[],
): string | null {
  const step = confirmedSteps.find((item) => item.id === 'unit' || item.id === 'output_unit');
  if (step) {
    return step.choiceLabel || clarificationValueLabel(step.id, step.choiceKey);
  }
  const unitKey = data.unit ?? data.clarifications?.unit ?? data.clarifications?.output_unit;
  if (!unitKey) {
    return null;
  }
  const key = data.clarifications?.output_unit ? 'output_unit' : 'unit';
  return clarificationValueLabel(key, unitKey);
}
