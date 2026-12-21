import { describe, expect, it } from 'vitest';
import {
  clarificationKeyLabel,
  clarificationValueLabel,
  resolveResultUnit,
} from './clarification';

describe('clarification labels', () => {
  it('distinguishes existing duration input/output units from calculated duration output unit', () => {
    expect(clarificationKeyLabel('input_unit')).toBe('原始单位');
    expect(clarificationKeyLabel('output_unit')).toBe('输出单位');
    expect(clarificationKeyLabel('unit')).toBe('输出单位');
    expect(clarificationKeyLabel('timezone')).toBe('时区');
    expect(clarificationKeyLabel('cross_day')).toBe('跨天规则');
    expect(clarificationKeyLabel('overlap')).toBe('重叠规则');
  });

  it('translates option keys but keeps already readable labels', () => {
    expect(clarificationValueLabel('unit', 'minutes')).toBe('分钟');
    expect(clarificationValueLabel('timezone', 'Asia/Shanghai')).toBe('中国标准时间（上海）');
    expect(clarificationValueLabel('cross_day', 'split')).toBe('按自然日拆分');
    expect(clarificationValueLabel('overlap', 'union')).toBe('合并重叠时间后统计');
    expect(clarificationValueLabel('metric', '销售金额')).toBe('销售金额');
    expect(clarificationValueLabel('unknown', 'x')).toBe('x');
  });

  it('resolves result unit from existing duration confirmations or calculated duration unit', () => {
    expect(
      resolveResultUnit(
        { unit: 'hours', clarifications: { input_unit: 'minutes', output_unit: 'hours' } },
        [{ id: 'output_unit', question: 'q', choiceKey: 'hours', choiceLabel: '小时' }],
      ),
    ).toBe('小时');
    expect(
      resolveResultUnit(
        { clarifications: { timezone: 'Asia/Shanghai', unit: 'minutes' } },
        [{ id: 'unit', question: 'q', choiceKey: 'minutes', choiceLabel: '分钟' }],
      ),
    ).toBe('分钟');
    expect(resolveResultUnit({ unit: 'seconds' }, [])).toBe('秒');
    expect(resolveResultUnit({ clarifications: { timezone: 'UTC' } }, [])).toBeNull();
  });
});
