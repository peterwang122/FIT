import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, createChart,
  type IChartApi, type LineWidth,
} from 'lightweight-charts'
import type { PanelKey } from './types'

export function createBaseChart(container: HTMLDivElement, showTimeScale: boolean, controlsTimeScale = false) {
  return createChart(container, {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: '#ffffff' },
      textColor: '#14213d',
    },
    rightPriceScale: {
      borderColor: '#e2e8f0',
      autoScale: true,
    },
    leftPriceScale: {
      visible: false,
      borderColor: '#e2e8f0',
      autoScale: true,
    },
    timeScale: {
      borderColor: '#e2e8f0',
      timeVisible: true,
      visible: showTimeScale,
    },
    grid: {
      vertLines: { color: '#f3f4f6' },
      horzLines: { color: '#eef2f7' },
    },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: {
        color: '#94a3b8',
        labelBackgroundColor: '#0f4c75',
      },
      horzLine: {
        color: '#94a3b8',
        labelBackgroundColor: '#0f4c75',
      },
    },
    localization: {
      locale: 'zh-CN',
    },
    handleScroll: controlsTimeScale,
    handleScale: controlsTimeScale,
  })
}

export function addLineSeries(chart: IChartApi, color: string, lineWidth: LineWidth = 2, priceScaleId?: string) {
  return chart.addSeries(LineSeries, {
    color,
    lineWidth,
    lastValueVisible: false,
    priceLineVisible: false,
    crosshairMarkerRadius: 3,
    priceScaleId,
  })
}

export function addReferenceLineSeries(chart: IChartApi, color: string) {
  return chart.addSeries(LineSeries, {
    color,
    lineWidth: 1,
    lastValueVisible: false,
    priceLineVisible: false,
    crosshairMarkerVisible: false,
  })
}

export function addTimelineAnchorSeries(chart: IChartApi) {
  return chart.addSeries(LineSeries, {
    visible: false,
    lastValueVisible: false,
    priceLineVisible: false,
    crosshairMarkerVisible: false,
  })
}

export function addHistogramSeries(chart: IChartApi) {
  return chart.addSeries(HistogramSeries, {
    priceLineVisible: false,
    lastValueVisible: false,
    base: 0,
  })
}

export function addCandles(chart: IChartApi) {
  return chart.addSeries(CandlestickSeries, {
    upColor: '#ef4444',
    downColor: '#10b981',
    borderVisible: false,
    wickUpColor: '#ef4444',
    wickDownColor: '#10b981',
  })
}

export function addVixCandles(chart: IChartApi) {
  return chart.addSeries(CandlestickSeries, {
    upColor: '#ef4444',
    downColor: '#10b981',
    borderVisible: false,
    wickUpColor: '#ef4444',
    wickDownColor: '#10b981',
    lastValueVisible: false,
    priceLineVisible: false,
  })
}

export function createPanelChart(key: PanelKey, container: HTMLDivElement) {
  const showTime = !['main', 'macd', 'kdj', 'wr', 'rsi', 'emotion', 'basis'].includes(key)
  const chart = createBaseChart(container, showTime, key === 'main')
  if (key === 'breadth') {
    chart.priceScale('left').applyOptions({ visible: true, borderColor: '#e2e8f0', autoScale: true })
  }
  return chart
}
