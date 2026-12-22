import { useState } from 'react';
import { postMonthlyForecast, type ForecastResult } from '../api/client';
import type { ApiErrorResponse, FileInfo } from '../types';
import { forecastChartSpec, forecastFormError, FORECAST_METHOD_NAMES, type ForecastForm } from '../utils/forecast';
import { formatCellValue } from '../utils/chartUtils';
import { ChartPanel } from './ChartPanel';

interface Props {
  currentFile: FileInfo | null;
  requiresUpload: boolean;
  onUpload: () => void;
}

const INITIAL: ForecastForm = {
  dateField: '', valueField: '', aggregation: '', method: '', periods: 3,
  completeMonths: false, consistentUnits: false, allRows: false,
};

export function ForecastView({ currentFile, requiresUpload, onUpload }: Props) {
  const [form, setForm] = useState<ForecastForm>(INITIAL);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiErrorResponse | null>(null);
  const [result, setResult] = useState<ForecastResult | null>(null);

  const update = (change: Partial<ForecastForm>) => {
    setForm((old) => ({ ...old, ...change }));
    setError(null);
    setResult(null);
  };

  if (!currentFile || requiresUpload) {
    return <div className="page-container"><div className="page-header"><div><h1>月度预测</h1>
      <p className="page-subtitle">请先上传一份需要预测的 CSV 或 Excel 数据表。历史会话或多表分析后，需要重新上传要预测的文件。</p></div></div>
      <div className="card"><button type="button" className="btn btn-primary" onClick={onUpload}>前往上传数据</button></div></div>;
  }

  const dates = currentFile.columns.filter((column) => column.type === 'date');
  const numbers = currentFile.columns.filter((column) => column.type === 'number');
  const problem = forecastFormError(form);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (problem || busy || !form.aggregation || !form.method) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await postMonthlyForecast({
        file_id: currentFile.file_id, date_field: form.dateField, value_field: form.valueField,
        aggregation: form.aggregation, periods: form.periods, method: form.method,
        confirmed: { complete_months: true, consistent_units: true, all_rows: true },
      });
      if (response.status === 'error') setError(response);
      else setResult(response);
    } finally { setBusy(false); }
  };

  const chart = result ? forecastChartSpec(result) : null;
  return <div className="page-container forecast-page">
    <div className="page-header"><div><h1>月度预测</h1>
      <p className="page-subtitle">对 {currentFile.filename} 的单个数值指标按月统计并预测，至少需要 8 个连续完整月份。</p></div></div>
    <form className="card forecast-form" onSubmit={(e) => void submit(e)}>
      <h2>选择数据与方法</h2>
      <p className="small-text">始终统计当前数据表的全部记录，不自动筛选、去重或补齐缺失月份。</p>
      {(!dates.length || !numbers.length) && <div role="alert" className="banner banner-warning">文件需要可识别的日期列（YYYY-MM-DD）和数值列，请检查或重新上传。</div>}
      <div className="forecast-grid">
        <label>日期列<select aria-label="日期列" value={form.dateField} disabled={busy} onChange={(e) => update({ dateField: e.target.value })}>
          <option value="">请选择日期列</option>{dates.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
        </select></label>
        <label>数值列<select aria-label="数值列" value={form.valueField} disabled={busy} onChange={(e) => update({ valueField: e.target.value })}>
          <option value="">请选择数值列</option>{numbers.map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
        </select></label>
        <label>统计口径<select aria-label="统计口径" value={form.aggregation} disabled={busy} onChange={(e) => update({ aggregation: e.target.value as ForecastForm['aggregation'] })}>
          <option value="">请选择统计口径</option><option value="sum">每月求和</option><option value="avg">每月平均值</option>
        </select></label>
        <label>预测方法<select aria-label="预测方法" value={form.method} disabled={busy} onChange={(e) => update({ method: e.target.value as ForecastForm['method'] })}>
          <option value="">请选择预测方法</option><option value="auto">自动选择（依据回测 MAE）</option><option value="naive">朴素法</option><option value="moving_average">移动平均法（3 期）</option>
        </select></label>
        <label>预测月数<select aria-label="预测月数" value={form.periods} disabled={busy} onChange={(e) => update({ periods: Number(e.target.value) })}>
          {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} 个月</option>)}
        </select></label>
      </div>
      <fieldset className="forecast-confirmations" disabled={busy}><legend>确认数据口径</legend>
        <label><input type="checkbox" checked={form.completeMonths} onChange={(e) => update({ completeMonths: e.target.checked })} /> 历史月份完整，适合按月预测</label>
        <label><input type="checkbox" checked={form.consistentUnits} onChange={(e) => update({ consistentUnits: e.target.checked })} /> 数值单位与业务范围一致</label>
        <label><input type="checkbox" checked={form.allRows} onChange={(e) => update({ allRows: e.target.checked })} /> 接受使用全部记录进行统计</label>
      </fieldset>
      <button type="submit" className="btn btn-primary" disabled={busy || Boolean(problem)}>{busy ? '正在计算…' : '开始预测'}</button>
      {problem && <p className="small-text">{problem}</p>}
      {error && <div className="banner banner-danger" role="alert"><span>{error.message}{error.httpStatus === 404 ? ' 请重新上传数据表后重试。' : ''}</span></div>}
    </form>
    {result && <div className="card forecast-results" aria-live="polite">
      <h2>预测结果</h2>
      <p>来源：{result.source} · 日期：{result.date_field} · 指标：{result.value_field} · {result.aggregation === 'sum' ? '每月求和' : '每月平均'} · 全部记录</p>
      <p>采用方法：<strong>{FORECAST_METHOD_NAMES[result.forecast.selected_method]}</strong>（{result.forecast.requested_method === 'auto' ? '按回测 MAE 自动选择' : '手动选择'}）</p>
      <p className="small-text">基于历史的统计外推，不保证未来结果。结果不会保存到历史会话；高精度历史数值以表格为准。</p>
      {chart ? <ChartPanel spec={chart} kind="line" /> : <p className="banner banner-warning">历史值包含高精度数字，已保留表格展示以避免图形精度损失。</p>}
      <div className="forecast-grid">
        <section><h3>历史月度数据</h3><div className="result-table-wrap"><table className="result-table"><thead><tr><th>月份</th><th>统计值</th><th>记录数</th></tr></thead><tbody>
          {result.monthly_series.map((p) => <tr key={p.month}><td>{p.month}</td><td>{formatCellValue(p.value)}</td><td>{p.row_count}</td></tr>)}
        </tbody></table></div></section>
        <section><h3>未来预测</h3><div className="result-table-wrap"><table className="result-table"><thead><tr><th>月份</th><th>预测值</th></tr></thead><tbody>
          {result.forecast.forecast.map((p) => <tr key={p.month}><td>{p.month}</td><td>{formatCellValue(p.value)}</td></tr>)}
        </tbody></table></div></section>
      </div>
      <section><h3>回测误差</h3><p className="small-text">最后 {result.forecast.holdout_count} 个月逐月回测，误差仅反映留出期表现。</p>
        <table className="result-table"><thead><tr><th>方法</th><th>MAE</th><th>RMSE</th></tr></thead><tbody>
          {(['naive', 'moving_average'] as const).map((name) => <tr key={name}><td>{FORECAST_METHOD_NAMES[name]}</td><td>{formatCellValue(result.forecast.backtest[name].mae)}</td><td>{formatCellValue(result.forecast.backtest[name].rmse)}</td></tr>)}
        </tbody></table>
        <details><summary>查看逐期回测</summary>{(['naive', 'moving_average'] as const).map((name) => <div key={name}><h4>{FORECAST_METHOD_NAMES[name]}</h4>
          <table className="result-table"><thead><tr><th>月份</th><th>实际</th><th>预测</th><th>误差</th></tr></thead><tbody>
            {result.forecast.backtest[name].points.map((p) => <tr key={p.month}><td>{p.month}</td><td>{formatCellValue(p.actual)}</td><td>{formatCellValue(p.predicted)}</td><td>{formatCellValue(p.error)}</td></tr>)}
          </tbody></table></div>)}</details>
      </section>
      <details><summary>查看月度汇总 SQL</summary><pre className="forecast-sql">{result.sql}</pre></details>
    </div>}
  </div>;
}
