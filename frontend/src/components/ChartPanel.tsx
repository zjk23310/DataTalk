import { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import type { ChartKind, ChartSpec } from '../utils/chartUtils';

interface ChartPanelProps {
  spec: ChartSpec;
  kind: ChartKind;
}

const SERIES_PALETTE = ['#1d4ed8', '#0ea5e9', '#10b981', '#f59e0b'];
const KIND_LABELS: Record<ChartKind, string> = {
  bar: '柱状图',
  horizontalBar: '横向柱状图',
  line: '折线图',
  difference: '差值图',
};

function shortLabel(value: string): string {
  return value.length > 18 ? `${value.slice(0, 17)}…` : value;
}

export function ChartPanel({ spec, kind }: ChartPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const isHorizontal = kind === 'horizontalBar' || kind === 'difference';
  const displaySeries = kind === 'difference'
    ? (spec.difference ? [spec.difference] : [])
    : spec.series;
  const chartHeight = isHorizontal
    ? Math.min(760, Math.max(300, spec.categories.length * (displaySeries.length > 1 ? 34 : 28) + 80))
    : 310;
  const shouldRotate =
    !isHorizontal &&
    (spec.categories.length > 6 || spec.categories.some((label) => label.length > 6));

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const chart = echarts.init(el);

    const option: echarts.EChartsOption = {
      color: SERIES_PALETTE,
      animationDuration: 320,
      tooltip: {
        trigger: 'axis',
        axisPointer: {
          type: kind === 'line' ? 'line' : 'shadow',
        },
        backgroundColor: '#0f172a',
        borderColor: '#1e293b',
        textStyle: {
          color: '#f8fafc',
          fontSize: 13,
        },
      },
      legend:
        displaySeries.length > 1
          ? {
              top: 4,
              right: 12,
              textStyle: { color: '#475569', fontSize: 12 },
            }
          : undefined,
      grid: {
        top: displaySeries.length > 1 ? 42 : 24,
        left: isHorizontal ? 12 : 16,
        right: kind === 'difference' ? 64 : isHorizontal ? 30 : 20,
        bottom: isHorizontal ? 20 : shouldRotate ? 46 : 26,
        containLabel: true,
      },
      xAxis: isHorizontal
        ? {
            type: 'value',
            splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
            axisLabel: { color: '#64748b', fontSize: 12 },
          }
        : {
            type: 'category',
            data: spec.categories,
            name: spec.xAxisName,
            nameLocation: 'middle',
            nameGap: shouldRotate ? 36 : 24,
            nameTextStyle: { color: '#64748b', fontSize: 12 },
            axisLine: { lineStyle: { color: '#cbd5e1' } },
            axisTick: { alignWithLabel: true },
            axisLabel: {
              color: '#334155',
              fontSize: 12,
              rotate: shouldRotate ? 25 : 0,
              interval: 0,
            },
          },
      yAxis: isHorizontal
        ? {
            type: 'category',
            data: spec.categories,
            inverse: true,
            name: spec.xAxisName,
            nameLocation: 'end',
            nameGap: 12,
            nameTextStyle: { color: '#64748b', fontSize: 12 },
            axisLine: { lineStyle: { color: '#cbd5e1' } },
            axisTick: { alignWithLabel: true },
            axisLabel: {
              color: '#334155',
              fontSize: 12,
              interval: 0,
              formatter: shortLabel,
            },
          }
        : {
            type: 'value',
            splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
            axisLabel: { color: '#64748b', fontSize: 12 },
          },
      series: displaySeries.map((s) => {
        if (kind === 'line') {
          return {
            name: s.name,
            type: 'line',
            smooth: 0.25,
            symbol: 'circle',
            symbolSize: 8,
            lineStyle: { width: 2.5 },
            areaStyle:
              displaySeries.length === 1
                ? {
                    color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                      { offset: 0, color: 'rgba(29, 78, 216, 0.20)' },
                      { offset: 1, color: 'rgba(29, 78, 216, 0.02)' },
                    ]),
                  }
                : undefined,
            data: s.values,
          };
        }

        if (isHorizontal) {
          const data = kind === 'difference'
            ? s.values.map((value) => ({
                value,
                itemStyle: {
                  color: value === null
                    ? '#cbd5e1'
                    : value < 0
                      ? '#dc2626'
                      : '#16a34a',
                },
              }))
            : s.values;
          return {
            name: s.name,
            type: 'bar',
            barMaxWidth: 28,
            itemStyle: { borderRadius: [0, 5, 5, 0] },
            label:
              kind === 'difference'
                ? { show: true, position: 'right', color: '#334155', fontSize: 11 }
                : undefined,
            data,
            ...(kind === 'difference'
              ? {
                  markLine: {
                    silent: true,
                    symbol: 'none',
                    lineStyle: { color: '#94a3b8', type: 'dashed' },
                    data: [{ xAxis: 0 }],
                  },
                }
              : {}),
          };
        }

        return {
          name: s.name,
          type: 'bar',
          barMaxWidth: 44,
          itemStyle: { borderRadius: [5, 5, 0, 0] },
          label:
            displaySeries.length === 1 && spec.categories.length <= 10
              ? {
                  show: true,
                  position: 'top',
                  color: '#334155',
                  fontSize: 12,
                }
              : undefined,
          data: s.values,
        };
      }),
    };

    chart.setOption(option);

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [spec, kind, isHorizontal, shouldRotate, chartHeight]);

  return (
    <div className="chart-wrapper">
      <div
        ref={containerRef}
        className="chart-canvas"
        style={{ height: chartHeight }}
        aria-label={KIND_LABELS[kind]}
      />
    </div>
  );
}
