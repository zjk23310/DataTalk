import type { Report } from '../api/reports';
import type { CellValue } from '../types';
import { formatCellValue } from './chartUtils';

export function safeFileName(title: string): string {
  const cleaned = title.trim().replace(/[\\/:*?"<>|]/g, '_');
  return cleaned || '分析报告';
}

function escapeHtml(value: unknown): string {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function tableHtml(columns: string[], rows: CellValue[][]): string {
  if (columns.length === 0) {
    return '<p class="empty">该结果没有可展示的表格列。</p>';
  }
  const head = columns.map((column) => `<th>${escapeHtml(column)}</th>`).join('');
  const body = rows.length === 0
    ? `<tr><td colspan="${columns.length}">无结果</td></tr>`
    : rows.map((row) => (
        `<tr>${columns.map((_, index) => `<td>${escapeHtml(formatCellValue(row[index]))}</td>`).join('')}</tr>`
      )).join('');
  return `<div class="table-scroll"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

export function buildReportHtml(
  report: Report,
  chartImages: Record<number, string>,
): string {
  const sections = report.items.map((item, index) => {
    const source = item.sheet ? `${item.source}（工作表 ${item.sheet}）` : item.source;
    const filterHtml = (item.filters ?? []).length > 0
      ? `<p><strong>筛选条件：</strong>${(item.filters ?? []).map(escapeHtml).join('；')}</p>`
      : '<p><strong>筛选条件：</strong>无</p>';
    const warningHtml = (item.warnings ?? []).length > 0
      ? `<p><strong>限制与提示：</strong>${(item.warnings ?? []).map(escapeHtml).join('；')}</p>`
      : '';
    const chartImage = chartImages[index];
    const chartHtml = chartImage
      ? `<figure><img src="${escapeHtml(chartImage)}" alt="${escapeHtml(item.question || '分析图表')}"><figcaption>图表</figcaption></figure>`
      : '';
    return `
      <section class="report-item">
        <h2>${escapeHtml(item.question || `分析结果 ${index + 1}`)}</h2>
        <p><strong>数据来源：</strong>${escapeHtml(source)}</p>
        ${filterHtml}
        ${item.summary ? `<p><strong>结果摘要：</strong>${escapeHtml(item.summary)}</p>` : ''}
        ${chartHtml}
        ${tableHtml(item.columns, item.rows)}
        ${warningHtml}
      </section>`;
  }).join('');

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(report.title)}</title>
<style>
body { font-family: "Microsoft YaHei", "PingFang SC", Arial, sans-serif; color: #1e293b; margin: 0; background: #f8fafc; }
main { max-width: 960px; margin: 0 auto; padding: 24px 16px 40px; }
h1 { font-size: 26px; margin: 0 0 6px; }
.meta { color: #64748b; font-size: 13px; margin: 0 0 20px; }
.report-item { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px; margin: 16px 0; }
.report-item h2 { font-size: 18px; margin: 0 0 10px; }
p { line-height: 1.7; margin: 8px 0; }
.table-scroll { overflow-x: auto; margin-top: 12px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { border: 1px solid #e2e8f0; padding: 7px 9px; text-align: left; white-space: nowrap; }
th { background: #f1f5f9; }
figure { margin: 12px 0; text-align: center; }
figure img { max-width: 100%; height: auto; border: 1px solid #e2e8f0; border-radius: 8px; }
figcaption { color: #64748b; font-size: 12px; margin-top: 4px; }
.footer { color: #64748b; font-size: 12px; line-height: 1.7; margin-top: 24px; }
.empty { color: #64748b; }
@media (max-width: 600px) { main { padding: 16px 10px 30px; } .report-item { padding: 14px; } }
</style>
</head>
<body>
<main>
  <h1>${escapeHtml(report.title)}</h1>
  <p class="meta">生成时间：${escapeHtml(new Date(report.created_at).toLocaleString('zh-CN'))}</p>
  ${sections}
  <p class="footer">本报告汇总已选分析结果，仅用于呈报数据来源、筛选条件、指标和图表；不证明因果关系，数据范围以各结果筛选条件为准。</p>
</main>
</body>
</html>`;
}

export async function downloadReportPdf(report: Report, element: HTMLElement): Promise<void> {
  const html2canvas = (await import('html2canvas')).default;
  const { jsPDF } = await import('jspdf');
  const scale = 2;
  const blocks: { top: number; bottom: number }[] = [];
  const canvas = await html2canvas(element, {
    scale,
    backgroundColor: '#ffffff',
    useCORS: true,
    logging: false,
    onclone(doc, clone) {
      // 只在导出副本中按纸张宽度排版，避免截取手机上横向滚动表格的可见区域。
      clone.querySelector('[data-report-actions]')?.remove();
      clone.classList.add('report-pdf');
      // 桌面端的图表已按原宽度绘制，避免缩窄副本裁掉画布。
      clone.style.width = `${Math.max(760, element.offsetWidth)}px`;
      doc.body.appendChild(clone);
      const tables = Array.from(clone.querySelectorAll<HTMLElement>('.report-table-scroll'));
      const overflow = Math.max(0, ...tables.map((table) => table.scrollWidth - table.clientWidth));
      if (overflow > 0) clone.style.width = `${clone.offsetWidth + overflow}px`;
      const origin = clone.getBoundingClientRect().top;
      clone.querySelectorAll('.report-item-card, .report-item-chart, tr, p, h3').forEach((node) => {
        const rect = node.getBoundingClientRect();
        blocks.push({
          top: Math.floor((rect.top - origin) * scale),
          bottom: Math.ceil((rect.bottom - origin) * scale),
        });
      });
    },
  });
  if (canvas.width === 0 || canvas.height === 0) {
    throw new Error('报告页面为空，无法生成 PDF。');
  }
  const pdf = new jsPDF({ unit: 'mm', format: 'a4', orientation: 'portrait' });
  const pageWidth = pdf.internal.pageSize.getWidth();
  const pageHeight = pdf.internal.pageSize.getHeight();
  const margin = 10;
  const contentWidth = pageWidth - margin * 2;
  const usableHeight = pageHeight - margin * 2;
  const ratio = contentWidth / canvas.width;
  const sourceSliceHeight = Math.max(1, Math.floor(usableHeight / ratio));

  for (let offset = 0; offset < canvas.height;) {
    const limit = Math.min(offset + sourceSliceHeight, canvas.height);
    // 先保留完整的分析卡片；超出一页时再按图表、表格行和段落分页。
    const split = blocks.find(({ top, bottom }) =>
      top > offset && top < limit && bottom > limit && bottom - top <= sourceSliceHeight,
    );
    const sliceHeight = (split?.top ?? limit) - offset;
    const slice = document.createElement('canvas');
    slice.width = canvas.width;
    slice.height = sliceHeight;
    const context = slice.getContext('2d');
    if (!context) {
      throw new Error('无法创建 PDF 画布。');
    }
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, slice.width, slice.height);
    context.drawImage(canvas, 0, offset, canvas.width, sliceHeight, 0, 0, canvas.width, sliceHeight);
    if (offset > 0) {
      pdf.addPage();
    }
    pdf.addImage(
      slice.toDataURL('image/jpeg', 0.92),
      'JPEG',
      margin,
      margin,
      contentWidth,
      sliceHeight * ratio,
    );
    offset += sliceHeight;
  }
  pdf.save(`${safeFileName(report.title)}.pdf`);
}
