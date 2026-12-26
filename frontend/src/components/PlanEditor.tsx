import { useState } from 'react';
import type { AgentPlan, AgentPlanStep, ColumnInfo } from '../types';

interface Props {
  plan: AgentPlan;
  columns: ColumnInfo[];
  disabled: boolean;
  onRun: (steps: AgentPlanStep[]) => Promise<string | undefined>;
}

const operations = { sum: '求和', avg: '平均值', min: '最小值', max: '最大值', count: '非空计数', distinct_count: '非空去重数' };
const comparisons = { eq: '等于', ne: '不等于', gt: '大于', gte: '大于等于', lt: '小于', lte: '小于等于' };
const arithmetic = { add: '加', subtract: '减', multiply: '乘', divide: '除' };
const dates = { year: '年份', month: '年月', weekday: '星期', weekday_type: '周一至周五 / 周末', hour: '小时' };
const names = (fields: string[]): Record<string, string> => Object.fromEntries(fields.map(f => [f, f]));

function pick(label: string, value: unknown, options: Record<string, string>, change: (v: string) => void) {
  return <label>{label}
    <select value={String(value)} onChange={e => change(e.target.value)}>
      {Object.entries(options).map(([k, text]) => <option key={k} value={k}>{text}</option>)}
    </select>
  </label>;
}

export function PlanEditor(props: Props) {
  const [open, setOpen] = useState(false);
  return <div className="plan-editor">
    <button type="button" className="btn btn-outline-blue btn-sm" aria-expanded={open}
      disabled={props.disabled} onClick={() => setOpen(!open)}>{open ? '收起调整' : '调整分析条件'}</button>
    {open && <EditForm {...props} onClose={() => setOpen(false)} />}
  </div>;
}

function EditForm({ plan, columns, disabled, onRun, onClose }: Props & { onClose: () => void }) {
  const [steps, setSteps] = useState(plan.steps);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);
  const find = (tool: string) => steps.find(s => s.tool === tool)?.arguments;
  const duration = find('calculate_duration');
  const derive = find('derive');
  const aggregate = find('aggregate');
  const selection = find('select');
  const raw = columns.map(c => c.name);
  const numeric = names(columns.filter(c => c.type === 'number').map(c => c.name));
  const calendar = names(columns.filter(c => c.type !== 'number').map(c => c.name));
  const fields = [...raw, ...(derive ? [String(derive.name)] : [])];
  const groupOptions = [...fields, ...(duration ? ['duration_date'] : [])];
  const sortable = aggregate ? ['value', ...aggregate.group_by as string[]] : (selection?.fields ?? []) as string[];
  const full = steps.length >= 5;
  const remove = (index: number) => setSteps(steps.filter((_, i) => i !== index));
  const add = (tool: string, args: AgentPlanStep['arguments']) => {
    const next = steps.slice();
    const index = tool === 'filter' ? 0 : tool === 'sort' && find('limit') ? steps.length - 1 : steps.length;
    next.splice(index, 0, { tool, arguments: args });
    setSteps(next);
  };
  const render = ({ tool, arguments: args }: AgentPlanStep, index: number) => {
    const update = (patch: AgentPlanStep['arguments']) => {
      const next = steps.map((s, i) => i === index ? { tool, arguments: { ...args, ...patch } } : s);
      const sort = next.find(s => s.tool === 'sort');
      const kept = (patch.fields ?? patch.group_by) as string[] | undefined;
      if (sort && kept && !kept.includes(String(sort.arguments.field)) && !(aggregate && sort.arguments.field === 'value')) {
        setSteps(next.filter(s => s !== sort));
      } else setSteps(next);
    };
    const field = (key: string, label: string, options: Record<string, string>) =>
      pick(label, args[key], options, v => update({ [key]: v }));
    const drop = <button type="button" className="btn btn-secondary btn-sm" onClick={() => remove(index)}>移除</button>;
    const group = (max: number) => {
      const groups = args.group_by as string[];
      return Array.from({ length: Math.min(groups.length + 1, max) }, (_, i) =>
        <div key={i}>{pick(`分组字段 ${i + 1}`, groups[i] ?? '',
          { '': i < groups.length ? '移除此分组' : i ? '添加分组' : '不分组',
            ...names(groupOptions.filter(c => c !== 'value' && (!groups.includes(c) || c === groups[i]))) },
          v => { const next = groups.slice(); next[i] = v; update({ group_by: next.filter(Boolean) }); })}</div>);
    };
    switch (tool) {
      case 'filter':
        return <>{field('field', '筛选字段', names(raw))}{field('operator', '条件', comparisons)}
          <label>筛选值<input required maxLength={256} value={String(args.value)}
            onChange={e => update({ value: e.target.value })} /></label>{drop}</>;
      case 'calculate_duration':
        return <>{field('start', '开始时间', calendar)}{field('end', '结束时间', calendar)}</>;
      case 'derive':
        return 'field' in args
          ? <>{field('field', '日期来源', duration ? { duration_date: '时长归属日期' } : calendar)}
            {field('operator', `提取为「${args.name}」`, dates)}</>
          : <>{field('left', '左侧字段', numeric)}{field('operator', `运算得到「${args.name}」`, arithmetic)}
            {field('right', '右侧字段', numeric)}</>;
      case 'aggregate':
        return <>{duration ? <span>统计时长</span> : pick('指标字段', args.measure, names(fields),
          v => update({ measure: v, measure_kind: 'other' }))}
          {field('operation', '统计方式', operations)}{group(3)}</>;
      case 'sum_product':
        return <>{field('left', '相乘字段一', numeric)}{field('right', '相乘字段二', numeric)}{group(1)}</>;
      case 'multi_aggregate': {
        const metrics = args.metrics as {measure: string; operation: string}[];
        return metrics.map((m, i) => {
          const edit = (patch: Partial<typeof m>) =>
            update({ metrics: metrics.map((entry, j) => i === j ? { ...entry, ...patch } : entry) });
          return <div key={i}>{pick(`指标 ${i + 1}`, m.measure, names(raw), v => edit({ measure: v }))}
            {pick(`统计方式 ${i + 1}`, m.operation, operations, v => edit({ operation: v }))}</div>;
        });
      }
      case 'select': {
        const selected = args.fields as string[];
        return selected.map((name, i) => <div key={i}>{pick(`明细列 ${i + 1}`, name,
          names(fields.filter(c => !selected.includes(c) || c === name)),
          v => update({ fields: selected.map((f, j) => i === j ? v : f) }))}</div>);
      }
      case 'sort':
        return <>{field('field', '排序字段', aggregate ? { ...names(sortable), value: '统计结果' } : names(sortable))}
          {field('direction', '顺序', { asc: '升序', desc: '降序' })}{drop}</>;
      case 'limit':
        return <><label>返回行数<input type="number" min={1} max={100} required value={String(args.count || '')}
          onChange={e => update({ count: Number(e.target.value) })} /></label>{drop}</>;
    }
  };
  return <form onSubmit={async e => {
    e.preventDefault();
    setRunning(true);
    setError('');
    const message = await onRun(steps);
    setRunning(false);
    if (message) setError(message);
    else onClose();
  }}>
    <fieldset disabled={disabled || running}>
      <legend>调整后将生成一条新结果，保留原分析</legend>
      {steps.map((step, i) => <div key={i} className="plan-fields">{render(step, i)}</div>)}
      <div className="plan-actions">
        <button type="button" className="btn btn-secondary btn-sm" disabled={full}
          onClick={() => add('filter', { field: raw[0], operator: 'eq', value: '' })}>添加筛选</button>
        {sortable.length > 0 && !find('sort') && <button type="button" className="btn btn-secondary btn-sm"
          disabled={full} onClick={() => add('sort', { field: sortable[0], direction: 'desc' })}>添加排序</button>}
        {sortable.length > 0 && !find('limit') && <button type="button" className="btn btn-secondary btn-sm"
          disabled={full} onClick={() => add('limit', { count: 10 })}>限制行数</button>}
        {full && <span className="small-text">已达到 5 步上限</span>}
        <button type="button" className="btn btn-subtle btn-sm" onClick={() => { setSteps(plan.steps); setError(''); }}>恢复原条件</button>
        <button className="btn btn-primary btn-sm" type="submit">{running ? '正在计算…' : '重新计算'}</button>
      </div>
      {error && <p role="alert">{error}</p>}
    </fieldset>
  </form>;
}
