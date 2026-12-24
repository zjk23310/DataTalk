import { useEffect, useRef, useState } from 'react';
import { Download, FileText, Loader2, RefreshCw, Save, Trash2 } from 'lucide-react';
import type { Report, ReportItemInput, ReportSummary } from '../api/reports';
import { createReport, deleteReport, getReport, listReports } from '../api/reports';
import type { ChartSpec } from '../utils/chartUtils';
import {
  chartSpecFromHint,
  formatCellValue,
  inferChartSpec,
} from '../utils/chartUtils';
import { buildReportHtml, downloadReportPdf, safeFileName } from '../utils/reportExport';
import { ChartPanel } from './ChartPanel';

interface ReportViewProps {
  draftItems: ReportItemInput[];
  onClearDraft: () => void;
  onRemoveDraftItem: (index: number) => void;
}

function reportChartSpec(item: ReportItemInput): ChartSpec | null {
  if (item.chart) {
    return chartSpecFromHint(item.chart);
  }
  return inferChartSpec(item.columns, item.rows, item.chart_type ?? null);
}

function ReportItemPreview({
  item,
  chartIndex,
  onRemove,
}: {
  item: ReportItemInput;
  chartIndex: number;
  onRemove?: () => void;
}) {
  const chartSpec = reportChartSpec(item);
  return (
    <article className="report-item-card">
      <div className="report-item-head">
        <h3>{item.question || '分析结果'}</h3>
        {onRemove && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={onRemove}>
            <Trash2 size={14} /> 移除
          </button>
        )}
      </div>
      <p className="small-text">
        <FileText size={13} /> 数据来源：{item.source}
        {item.sheet ? `（工作表 ${item.sheet}）` : ''}
      </p>
      {item.filters && item.filters.length > 0 && (
        <p className="small-text">筛选条件：{item.filters.join('；')}</p>
      )}
      {item.summary && <p className="report-summary">{item.summary}</p>}
      {chartSpec && (
        <div className="report-item-chart" data-report-chart-index={chartIndex}>
          <ChartPanel spec={chartSpec} kind={chartSpec.recommended} />
        </div>
      )}
      <div className="report-table-scroll">
        <table className="report-table">
          <thead>
            <tr>
              {item.columns.map((column, index) => <th key={`${column}-${index}`}>{column}</th>)}
            </tr>
          </thead>
          <tbody>
            {item.rows.length === 0 ? (
              <tr>
                <td colSpan={Math.max(1, item.columns.length)}>无结果</td>
              </tr>
            ) : item.rows.map((row, rowIndex) => (
              <tr key={rowIndex}>
                {item.columns.map((_, cellIndex) => (
                  <td key={cellIndex}>{formatCellValue(row[cellIndex])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {item.warnings && item.warnings.length > 0 && (
        <p className="small-text report-warning">限制与提示：{item.warnings.join('；')}</p>
      )}
    </article>
  );
}

export function ReportView({ draftItems, onClearDraft, onRemoveDraftItem }: ReportViewProps) {
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [selectedReport, setSelectedReport] = useState<Report | null>(null);
  const [title, setTitle] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmReportId, setConfirmReportId] = useState<string | null>(null);
  const [deletingReportId, setDeletingReportId] = useState<string | null>(null);
  const reportContentRef = useRef<HTMLElement | null>(null);

  const loadReports = async () => {
    setLoading(true);
    const result = await listReports();
    if (result.ok) {
      setReports(result.data.reports);
      setError(null);
    } else {
      setError(result.error.message);
    }
    setLoading(false);
  };

  useEffect(() => {
    void loadReports();
  }, []);

  const saveDraft = async () => {
    if (draftItems.length === 0 || saving) {
      return;
    }
    setSaving(true);
    setError(null);
    const result = await createReport(title.trim() || '分析报告', draftItems);
    setSaving(false);
    if (!result.ok) {
      setError(result.error.message);
      return;
    }
    setSelectedReport(result.data);
    setTitle('');
    onClearDraft();
    void loadReports();
  };

  const openReport = async (reportId: string) => {
    setError(null);
    const result = await getReport(reportId);
    if (!result.ok) {
      setError(result.error.message);
      return;
    }
    setSelectedReport(result.data);
  };

  const removeSavedReport = async (report: ReportSummary) => {
    setDeletingReportId(report.report_id);
    setError(null);
    const result = await deleteReport(report.report_id);
    setDeletingReportId(null);
    if (!result.ok) {
      setError(result.error.message);
      return;
    }
    setConfirmReportId(null);
    if (selectedReport?.report_id === report.report_id) {
      setSelectedReport(null);
    }
    void loadReports();
  };

  const exportReport = async () => {
    if (!selectedReport || !reportContentRef.current) {
      return;
    }
    const images: Record<number, string> = {};
    await new Promise((resolve) => setTimeout(resolve, 80));
    reportContentRef.current.querySelectorAll<HTMLElement>('[data-report-chart-index]').forEach((node) => {
      const index = Number(node.dataset.reportChartIndex);
      const canvas = node.querySelector<HTMLCanvasElement>('canvas');
      if (Number.isInteger(index) && canvas) {
        images[index] = canvas.toDataURL('image/png');
      }
    });
    const html = buildReportHtml(selectedReport, images);
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${safeFileName(selectedReport.title)}.html`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const exportPdf = async () => {
    if (!selectedReport || !reportContentRef.current || exportingPdf) {
      return;
    }
    setExportingPdf(true);
    setError(null);
    const actions = reportContentRef.current.querySelector<HTMLElement>('[data-report-actions]');
    const previousDisplay = actions?.style.display;
    if (actions) {
      actions.style.display = 'none';
    }
    try {
      await new Promise((resolve) => setTimeout(resolve, 80));
      await downloadReportPdf(selectedReport, reportContentRef.current);
    } catch {
      setError('导出 PDF 失败，请重试。');
    } finally {
      if (actions) {
        actions.style.display = previousDisplay ?? '';
      }
      setExportingPdf(false);
    }
  };

  return (
    <div className="page-container report-page">
      <div className="page-header">
        <div>
          <h1>分析报告</h1>
          <p className="page-subtitle">把对话结果和图表加入报告，保存后可重新打开并导出。</p>
        </div>
        <button type="button" className="btn btn-secondary" disabled={loading} onClick={() => void loadReports()}>
          <RefreshCw size={14} /> 刷新
        </button>
      </div>

      {error && <div className="banner banner-danger" role="alert">{error}</div>}

      <section className="card report-draft-card">
        <div className="report-section-head">
          <div>
            <h2>报告草稿</h2>
            <p className="small-text">在对话分析的结果卡点击“加入报告”，在这里预览并保存。</p>
          </div>
          <span className="muted-tag">{draftItems.length} 项</span>
        </div>
        <div className="report-title-field">
          <label htmlFor="report-title">报告标题</label>
          <input
            id="report-title"
            type="text"
            maxLength={200}
            value={title}
            placeholder="例如：M2 销售分析报告"
            onChange={(event) => setTitle(event.target.value)}
          />
        </div>
        <div className="report-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={draftItems.length === 0 || saving}
            onClick={() => void saveDraft()}
          >
            {saving ? <Loader2 size={14} className="spin" /> : <Save size={14} />}
            {saving ? '保存中…' : '保存报告'}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={draftItems.length === 0 || saving}
            onClick={onClearDraft}
          >
            清空草稿
          </button>
        </div>
        {draftItems.length === 0 ? (
          <p className="small-text report-empty">暂无报告草稿。</p>
        ) : (
          <div className="report-items">
            {draftItems.map((item, index) => (
              <ReportItemPreview
                key={`${item.question}-${index}`}
                item={item}
                chartIndex={index}
                onRemove={() => onRemoveDraftItem(index)}
              />
            ))}
          </div>
        )}
      </section>

      <section className="card report-list-card">
        <div className="report-section-head">
          <h2>已保存报告</h2>
          <span className="muted-tag">{reports.length} 份</span>
        </div>
        {loading && reports.length === 0 && <p className="small-text">正在读取已保存报告…</p>}
        {!loading && reports.length === 0 && <p className="small-text report-empty">还没有已保存报告。</p>}
        <div className="report-list">
          {reports.map((report) => (
            <div className="report-list-row" key={report.report_id}>
              <div>
                <strong>{report.title}</strong>
                <p className="small-text">
                  {report.item_count} 项 · {new Date(report.updated_at).toLocaleString('zh-CN')}
                </p>
              </div>
              <div className="report-list-actions">
                {confirmReportId === report.report_id ? (
                  <>
                    <span className="history-confirm-text">确认删除该报告？</span>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={deletingReportId === report.report_id}
                      onClick={() => void removeSavedReport(report)}
                    >
                      {deletingReportId === report.report_id
                        ? <Loader2 size={14} className="spin" />
                        : <Trash2 size={14} />}
                      {deletingReportId === report.report_id ? '删除中…' : '确认删除'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={deletingReportId === report.report_id}
                      onClick={() => setConfirmReportId(null)}
                    >
                      取消
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => void openReport(report.report_id)}>
                      打开报告
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setConfirmReportId(report.report_id)}
                    >
                      <Trash2 size={14} /> 删除
                    </button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {selectedReport && (
        <section className="card report-view-card" ref={reportContentRef}>
          <div className="report-section-head">
            <div>
              <h2>{selectedReport.title}</h2>
              <p className="small-text">保存时间：{new Date(selectedReport.created_at).toLocaleString('zh-CN')}</p>
            </div>
            <div className="report-view-actions" data-report-actions>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={exportingPdf}
                onClick={() => void exportPdf()}
              >
                {exportingPdf ? <Loader2 size={14} className="spin" /> : <FileText size={14} />}
                {exportingPdf ? '生成中…' : '导出 PDF'}
              </button>
              <button type="button" className="btn btn-primary" onClick={() => void exportReport()}>
                <Download size={14} /> 导出 HTML
              </button>
            </div>
          </div>
          <div className="report-items">
            {selectedReport.items.map((item, index) => (
              <ReportItemPreview key={`${selectedReport.report_id}-${index}`} item={item} chartIndex={index} />
            ))}
          </div>
          <p className="small-text report-footnote">
            报告仅汇总已选分析结果；不证明因果关系，数据范围以各结果筛选条件为准。
          </p>
        </section>
      )}
    </div>
  );
}
