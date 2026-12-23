import type { IChartApi, ISeriesApi, LogicalRange, MouseEventParams, SeriesType, Time } from 'lightweight-charts'
import type { PanelKey } from './types'

export function createChartLinks(
  charts: Partial<Record<PanelKey, IChartApi>>,
  primarySeriesMap: Map<PanelKey, ISeriesApi<SeriesType, Time>>,
  panelValueMaps: Map<PanelKey, Map<string, number>>,
  getActivePanelKeys: () => PanelKey[],
  onHover: (time: string | null) => void,
  maybeRequestMoreHistory: (range: LogicalRange | null) => void,
) {
  let isSyncingRange = false
  let isSyncingCrosshair = false
  const unsubs: Array<() => void> = []

  function syncVisibleRange(sourceKey: PanelKey, range: LogicalRange | null) {
    if (sourceKey !== 'main' || !range || isSyncingRange) {
      return
    }

    isSyncingRange = true
    try {
      getActivePanelKeys().forEach((panelKey) => {
        if (panelKey !== sourceKey) {
          charts[panelKey]?.timeScale().setVisibleLogicalRange(range)
        }
      })
    } finally {
      isSyncingRange = false
    }
  }

  function syncCrosshair(sourceKey: PanelKey, param: MouseEventParams<Time>) {
    if (isSyncingCrosshair) {
      return
    }

    onHover(param.time ? String(param.time) : null)
    isSyncingCrosshair = true
    try {
      const time = param.time ? String(param.time) : null
      getActivePanelKeys().forEach((panelKey) => {
        if (panelKey === sourceKey) {
          return
        }

        const chart = charts[panelKey]
        const series = primarySeriesMap.get(panelKey)
        if (!chart || !series || !time) {
          chart?.clearCrosshairPosition()
          return
        }

        const price = panelValueMaps.get(panelKey)?.get(time)
        if (price === undefined) {
          chart.clearCrosshairPosition()
          return
        }

        chart.setCrosshairPosition(price, time as Time, series)
      })
    } finally {
      isSyncingCrosshair = false
    }
  }

  function attachSync(panelKey: PanelKey, chart: IChartApi) {
    const crosshairHandler = (param: MouseEventParams<Time>) => syncCrosshair(panelKey, param)
    chart.subscribeCrosshairMove(crosshairHandler)
    unsubs.push(() => chart.unsubscribeCrosshairMove(crosshairHandler))

    if (panelKey === 'main') {
      const visibleRangeHandler = (range: LogicalRange | null) => {
        syncVisibleRange(panelKey, range)
        maybeRequestMoreHistory(range)
      }
      chart.timeScale().subscribeVisibleLogicalRangeChange(visibleRangeHandler)
      unsubs.push(() => chart.timeScale().unsubscribeVisibleLogicalRangeChange(visibleRangeHandler))
    }
  }

  function dispose(detachHighlights: () => void) {
    for (const unsubscribe of unsubs.splice(0)) unsubscribe()
    detachHighlights()
    for (const key of Object.keys(charts) as PanelKey[]) {
      charts[key]?.remove()
      delete charts[key]
    }
    primarySeriesMap.clear()
    panelValueMaps.clear()
  }

  return { attachSync, dispose }
}
