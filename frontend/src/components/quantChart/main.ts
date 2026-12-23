import type { ISeriesApi, Time } from 'lightweight-charts'
import type { QuantChartPayload } from '../../types/quant'
import type { Bar, PanelWriter } from './panels'

type Line = ISeriesApi<'Line', Time>

export function updateMainChart(
  writer: PanelWriter,
  series: { candles: ISeriesApi<'Candlestick', Time>; ma: Line[]; boll: Line[]; anchors: Iterable<Line> },
  bars: Bar[],
  payload: QuantChartPayload,
  overlay: 'ma' | 'boll',
) {
  writer.candles(series.candles, bars)
  for (const anchor of series.anchors) writer.reference(anchor, bars)
  series.ma.forEach((line, index) => {
    writer.line(line, overlay === 'ma' ? payload.ma[index]?.data ?? [] : [])
  })
  series.boll.forEach((line, index) => {
    const key = (['upper', 'middle', 'lower'] as const)[index]
    writer.line(line, overlay === 'boll' ? payload.boll[key].data : [])
  })
}
