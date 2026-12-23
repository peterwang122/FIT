import type { ISeriesApi, Time } from 'lightweight-charts'
import type { PanelKey } from './types'

type Line = ISeriesApi<'Line', Time>
type Histogram = ISeriesApi<'Histogram', Time>
type Candle = ISeriesApi<'Candlestick', Time>
type Metric = { time: Time; value: number | null; color?: string }
type Quote = { trade_date: string; open: number | null; high: number | null; low: number | null; close: number | null }
export type Bar = { time: Time; open: number; high: number; low: number; close: number }
type Point = { time: Time; value?: number; color?: string } | Bar

// Chart inputs are projected from immutable computed snapshots. Only compare
// fields passed to the renderer, including whitespace and histogram colours.
function samePoints(left: Point[], right: Point[]) {
  return left.length === right.length && left.every((a, i) => {
    const b = right[i]
    if (a.time !== b.time) return false
    if ('open' in a) {
      return 'open' in b && a.open === b.open && a.close === b.close && a.high === b.high && a.low === b.low
    }
    return !('open' in b) && a.value === b.value && a.color === b.color
  })
}

export function createPanelWriter(values: Map<PanelKey, Map<string, number>>) {
  // Each chart rebuild owns new series. A removed series must not stay alive
  // through the cache or prevent the initial write to its replacement.
  const rendered = new WeakMap<object, { source: object; data: Point[]; level?: number }>()
  const styles = new WeakMap<object, string>()

  function write<T extends Point>(
    series: { setData(data: T[]): void },
    source: object,
    project: () => T[],
    level?: number,
  ) {
    const last = rendered.get(series)
    if (last?.source === source && last.level === level) return false
    const data = project()
    if (last && samePoints(last.data, data)) {
      last.source = source
      last.level = level
      return false
    }
    series.setData(data)
    rendered.set(series, { source, data, level })
    return true
  }

  function style(series: Line, color: string, format?: Parameters<Line['applyOptions']>[0]['priceFormat']) {
    const key = color + ':' + (format?.minMove ?? '')
    if (styles.get(series) === key) return
    series.applyOptions(format ? { color, priceFormat: format } : { color })
    styles.set(series, key)
  }

  function line(series: Line | null | undefined, points: Metric[], key?: PanelKey, color?: string) {
    if (!series) return
    if (color) style(series, color)
    const changed = write(series, points, () => points.map(({ time, value }) =>
      value === null ? { time } : { time, value },
    ))
    if (key && changed) {
      const prices = new Map<string, number>()
      for (const point of points) {
        if (point.value !== null && Number.isFinite(point.value)) prices.set(String(point.time), point.value)
      }
      values.set(key, prices)
    }
  }

  function histogram(series: Histogram | null, points: Metric[]) {
    if (!series) return
    write(series, points, () => points.map(({ time, value, color }) =>
      value === null ? { time } : { time, value, color },
    ))
  }

  function quotes(key: PanelKey, series: Candle | null, points: Quote[]) {
    if (!series || rendered.get(series)?.source === points) return
    write(series, points, () => points.map(({ trade_date, open, high, low, close }) => {
      const time = trade_date as Time
      return open === null || high === null || low === null || close === null
        ? { time } : { time, open, high, low, close }
    }))
    // A close can arrive before the other three prices. Even if the candle
    // is still whitespace the crosshair must track the latest known close.
    const prices = new Map<string, number>()
    for (const point of points) {
      if (point.close !== null) prices.set(point.trade_date, point.close)
    }
    values.set(key, prices)
  }

  function reference(series: Line | null, bars: Bar[], level?: number) {
    if (!series) return
    write(series, bars, () => bars.map(({ time }) => level === undefined ? { time } : { time, value: level }), level)
  }

  function candles(series: Candle, bars: Bar[]) {
    if (write(series, bars, () => bars)) {
      values.set('main', new Map(bars.map(({ time, close }) => [String(time), close])))
    }
  }

  return { line, histogram, quotes, reference, candles, style }
}

export type PanelWriter = ReturnType<typeof createPanelWriter>
