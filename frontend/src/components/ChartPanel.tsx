import { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import type { ChartKind, ChartSpec } from '../utils/chartUtils';

interface ChartPanelProps {
  spec: ChartSpec;
  kind: ChartKind;
}

const SERIES_PALETTE = ['#1d4ed8', '#0ea5e9', '#10b981', '#f59e0b'];

export function ChartPanel({ spec, kind }: ChartPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }

    const chart = echarts.init(el);
    const shouldRotate =
      spec.categories.length > 6 || spec.categories.some((label) => label.length > 6);

    const option: echarts.EChartsOption = {
      color: SERIES_PALETTE,
      animationDuration: 320,
      tooltip: {
        trigger: 'axis',
        axisPointer: {
          type: kind === 'bar' ? 'shadow' : 'line',
        },
        backgroundColor: '#0f172a',
        borderColor: '#1e293b',
        textStyle: {
          color: '#f8fafc',
          fontSize: 13,
        },
      },
      legend:
        spec.series.length > 1
          ? {
              top: 4,
              right: 12,
              textStyle: { color: '#475569', fontSize: 12 },
            }
          : undefined,
      grid: {
        top: spec.series.length > 1 ? 42 : 24,
        left: 16,
        right: 20,
        bottom: shouldRotate ? 46 : 26,
        containLabel: true,
      },
      xAxis: {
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
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
        axisLabel: {
          color: '#64748b',
          fontSize: 12,
        },
      },
      series: spec.series.map((s) =>
        kind === 'line'
          ? {
              name: s.name,
              type: 'line',
              smooth: 0.25,
              symbol: 'circle',
              symbolSize: 8,
              lineStyle: { width: 2.5 },
              areaStyle:
                spec.series.length === 1
                  ? {
                      color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                        { offset: 0, color: 'rgba(29, 78, 216, 0.20)' },
                        { offset: 1, color: 'rgba(29, 78, 216, 0.02)' },
                      ]),
                    }
                  : undefined,
              data: s.values,
            }
          : {
              name: s.name,
              type: 'bar',
              barMaxWidth: 44,
              itemStyle: { borderRadius: [5, 5, 0, 0] },
              label:
                spec.series.length === 1 && spec.categories.length <= 10
                  ? {
                      show: true,
                      position: 'top',
                      color: '#334155',
                      fontSize: 12,
                    }
                  : undefined,
              data: s.values,
            },
      ),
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
  }, [spec, kind]);

  return (
    <div className="chart-wrapper">
      <div ref={containerRef} className="chart-canvas" aria-label={`${kind === 'bar' ? '柱状图' : '折线图'}`} />
    </div>
  );
}
