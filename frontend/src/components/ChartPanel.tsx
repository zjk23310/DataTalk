import { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type { ChartKind, ChartSpec } from '../utils/chartUtils';

interface ChartPanelProps {
  spec: ChartSpec;
  kind: ChartKind;
  /** 点击柱子/数据点时回调，传入分类标签与其在 spec.categories 中的下标。 */
  onSelectCategory?: (category: string, index: number) => void;
  drillHint?: string;
}

const SERIES_PALETTE = ['#1d4ed8', '#0ea5e9', '#10b981', '#f59e0b'];
const KIND_LABELS: Record<ChartKind, string> = {
  bar: '柱状图',
  horizontalBar: '横向柱状图',
  line: '折线图',
  pie: '饼图',
  difference: '差值图',
};

function shortLabel(value: string, maxLength = 18): string {
  return value.length > maxLength ? `${value.slice(0, maxLength - 1)}…` : value;
}

function useNarrowViewport(): boolean {
  const [narrow, setNarrow] = useState(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return false;
    }
    return window.matchMedia('(max-width: 640px)').matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const query = window.matchMedia('(max-width: 640px)');
    const update = () => setNarrow(query.matches);
    update();
    query.addEventListener?.('change', update);
    return () => query.removeEventListener?.('change', update);
  }, []);

  return narrow;
}

export function ChartPanel({ spec, kind, onSelectCategory, drillHint }: ChartPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const onSelectCategoryRef = useRef(onSelectCategory);
  const isNarrow = useNarrowViewport();
  const drillable = Boolean(onSelectCategory);
  const isPie = kind === 'pie';
  const isHorizontal = kind === 'horizontalBar' || kind === 'difference';
  const displaySeries = kind === 'difference'
    ? (spec.difference ? [spec.difference] : [])
    : spec.series;
  const chartHeight = isPie
    ? isNarrow ? 300 : 330
    : isHorizontal
    ? Math.min(
        760,
        Math.max(
          isNarrow ? 240 : 300,
          spec.categories.length * (displaySeries.length > 1 ? 34 : 28) + (isNarrow ? 70 : 80),
        ),
      )
    : isNarrow
      ? 280
      : 310;
  const shouldRotate =
    !isHorizontal &&
    (isNarrow
      ? spec.categories.length > 3 || spec.categories.some((label) => label.length > 4)
      : spec.categories.length > 6 || spec.categories.some((label) => label.length > 6));

  useEffect(() => {
    onSelectCategoryRef.current = onSelectCategory;
  }, [onSelectCategory]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const chart = echarts.init(el);
    const hasRotatedDates = shouldRotate && spec.categories.some((label) => /^\d{4}-\d{2}-\d{2}$/.test(label));

    const option: echarts.EChartsOption = isPie ? {
      color: SERIES_PALETTE,
      animationDuration: isNarrow ? 200 : 320,
      tooltip: {
        trigger: 'item',
        confine: true,
        formatter: '{b}: {c}（{d}%）',
        backgroundColor: '#0f172a',
        borderColor: '#1e293b',
        textStyle: {
          color: '#f8fafc',
          fontSize: isNarrow ? 12 : 13,
        },
      },
      legend: {
        bottom: 0,
        left: 'center',
        textStyle: { color: '#475569', fontSize: 12 },
      },
      series: displaySeries.slice(0, 1).map((s) => ({
        name: s.name,
        type: 'pie',
        radius: isNarrow ? ['30%', '55%'] : ['34%', '60%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        label: {
          show: true,
          formatter: '{b}\n{c}',
          color: '#334155',
          fontSize: isNarrow ? 11 : 12,
        },
        data: spec.categories.flatMap((category, index) => {
          const value = s.values[index];
          return value === null ? [] : [{ name: category, value }];
        }),
      })),
    } : {
      color: SERIES_PALETTE,
      animationDuration: isNarrow ? 200 : 320,
      tooltip: {
        trigger: 'axis',
        confine: true,
        axisPointer: {
          type: kind === 'line' ? 'line' : 'shadow',
        },
        backgroundColor: '#0f172a',
        borderColor: '#1e293b',
        textStyle: {
          color: '#f8fafc',
          fontSize: isNarrow ? 12 : 13,
        },
      },
      legend:
        displaySeries.length > 1
          ? {
              top: 4,
              right: 8,
              textStyle: { color: '#475569', fontSize: 12 },
            }
          : undefined,
      grid: {
        top: displaySeries.length > 1 ? 42 : isNarrow ? 16 : 24,
        left: isHorizontal ? (isNarrow ? 4 : 12) : isNarrow ? 4 : 16,
        right:
          kind === 'difference'
            ? isNarrow
              ? 44
              : 64
            : isHorizontal
              ? isNarrow
                ? 12
                : 30
              : isNarrow
                ? 8
                : 20,
        bottom: isHorizontal ? 18 : shouldRotate ? (isNarrow ? 56 : 46) : isNarrow ? 18 : 26,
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
            nameGap: shouldRotate ? (isNarrow ? 44 : 36) + (hasRotatedDates ? 16 : 0) : 24,
            nameTextStyle: { color: '#64748b', fontSize: 12 },
            axisLine: { lineStyle: { color: '#cbd5e1' } },
            axisTick: { alignWithLabel: true },
            axisLabel: {
              color: '#334155',
              fontSize: isNarrow ? 11 : 12,
              rotate: shouldRotate ? (isNarrow ? 40 : 25) : 0,
              interval: 0,
              ...(isNarrow
                ? { formatter: (value: string) => shortLabel(value, 10) }
                : {}),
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
              fontSize: isNarrow ? 11 : 12,
              interval: 0,
              formatter: (value: string) => shortLabel(value, isNarrow ? 10 : 18),
            },
          }
        : {
            type: 'value',
            splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
            axisLabel: { color: '#64748b', fontSize: isNarrow ? 11 : 12 },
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
            barMaxWidth: isNarrow ? 22 : 28,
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
          barMaxWidth: isNarrow ? 34 : 44,
          itemStyle: { borderRadius: [5, 5, 0, 0] },
          label:
            displaySeries.length === 1 && spec.categories.length <= 10
              ? {
                  show: true,
                  position: 'top',
                  color: '#334155',
                  fontSize: isNarrow ? 11 : 12,
                }
              : undefined,
          data: s.values,
        };
      }),
    };

    chart.setOption(option);

    const handleClick = (params: unknown) => {
      const info = (params ?? {}) as { dataIndex?: unknown; name?: unknown };
      const index = typeof info.dataIndex === 'number' ? info.dataIndex : -1;
      if (index < 0 || index >= spec.categories.length) {
        return;
      }
      const callback = onSelectCategoryRef.current;
      if (!callback) {
        return;
      }
      const category = spec.categories[index]
        ?? (typeof info.name === 'string' ? info.name : String(index));
      callback(category, index);
    };
    chart.on('click', handleClick);

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(el);

    return () => {
      chart.off('click', handleClick);
      observer.disconnect();
      chart.dispose();
    };
  }, [spec, kind, isHorizontal, shouldRotate, chartHeight, isNarrow]);

  return (
    <div className="chart-wrapper">
      <div
        ref={containerRef}
        className={drillable ? 'chart-canvas chart-canvas-drillable' : 'chart-canvas'}
        style={{ height: chartHeight }}
        aria-label={KIND_LABELS[kind]}
      />
      {drillable && (
        <div className="chart-drill-hint" role="note">
          {drillHint ?? '点击柱子或数据点可下钻'}
        </div>
      )}
    </div>
  );
}
