import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, reactive } from 'vue'
import { modules } from './chartModules.mjs'
import { loadModule, viewSetup } from './viewHarness.mjs'

const setup = viewSetup('components/QuantIndexChart.vue')
const candle = day => ({ trade_date: '2026-01-0' + day, open: 1, high: 2, low: 1, close: 2 })

function chart(t) {
  const params = reactive({ ma: [5] })
  const { state, props } = setup(t, {
    ...modules,
    '../utils/dateHighlightPrimitive': {},
    '../utils/quantIndicators': { buildQuantFilterDataset: () => ({ chart: {} }) },
    '../utils/bearSwing': { BEAR_SWING_FIELDS: [{ key: 'bear-bank-tightness' }] },
    '../utils/csi500Swing': { CSI500_SWING_PLOT_FIELDS: [] },
  }, { props: {
    symbolCode: 'A', symbolName: 'A', candles: [candle(5)], params,
    supportsVixPanel: true, supportsMarginTradingPanel: true,
  } })
  const updates = []
  const emotionUpdates = []
  const ranges = []
  const scale = {
    getVisibleLogicalRange: () => ({ from: 0, to: 1 }),
    setVisibleLogicalRange: range => ranges.push(range),
    setVisibleRange: range => ranges.push(range),
  }
  state.charts.main = { timeScale: () => scale }
  state.mainCandleSeries = { setData: data => updates.push(data.map(point => point.time)) }
  state.visibleSubPanels = ['emotion']
  state.emotionSeries = { applyOptions() {}, setData: data => emotionUpdates.push(data) }
  state.shouldResetVisibleRange = false
  state.updateAllSeries()
  updates.length = 0
  emotionUpdates.length = 0
  return { state, props, params, updates, emotionUpdates, ranges }
}

test('one dashboard refresh updates the chart once and preserves the history viewport', async t => {
  const { props, params, updates, ranges } = chart(t)
  props.candles = [candle(3), candle(4), candle(5)]
  props.breadthPoints = []
  props.vixPoints = []
  params.ma[0] = 9
  await nextTick()
  assert.deepEqual(ranges, [{ from: 2, to: 3 }])
  assert.equal(updates.length, 1)
  assert.deepEqual(updates[0], ['2026-01-03', '2026-01-04', '2026-01-05'])
})

test('independent indicator changes refresh chart data without moving the viewport', async t => {
  const { state, props, params, updates, emotionUpdates, ranges } = chart(t)
  state.selectEmotionMetric('marketFearGreed')
  await nextTick()
  assert.equal(updates.length, 0)
  assert.deepEqual(emotionUpdates, [])
  params.ma[0] = 8
  await nextTick()
  assert.equal(updates.length, 0)
  props.cnMarketFearGreedPoints = [{ trade_date: '2026-01-05', fear_greed_value: 0 }]
  await nextTick()
  assert.deepEqual(emotionUpdates, [[{ time: '2026-01-05', value: 0 }]])
  assert.deepEqual(updates, [])
  assert.deepEqual(ranges, [])
})

test('hovering over the main chart does not redraw chart data', async t => {
  const { state, updates } = chart(t)
  state.hoveredTradeDate = '2026-01-05'
  await nextTick()
  assert.deepEqual(updates, [])
})

test('symbol switch applies the default range to the new candles exactly once', async t => {
  const { props, updates, ranges } = chart(t)
  props.symbolCode = 'B'
  props.candles = [candle(1), candle(2)]
  await nextTick()
  assert.equal(ranges.length, 1)
  assert.equal(ranges[0].to, '2026-01-02')
  assert.equal(updates.length, 1)
})

test('real indicator dataset renders all panels, skips identical data and repaints after disposal', t => {
  const writes = []
  const removed = []
  const library = {
    ColorType: { Solid: 'solid' }, CrosshairMode: { Normal: 0 },
    createChart(container) {
      return {
        addSeries: () => ({
          applyOptions() {}, attachPrimitive() {}, detachPrimitive() {},
          setData(points) { writes.push([container.key, points]) },
        }),
        timeScale: () => ({
          subscribeVisibleLogicalRangeChange() {}, unsubscribeVisibleLogicalRangeChange() {},
          setVisibleRange() {}, fitContent() {},
        }),
        priceScale: () => ({ applyOptions() {} }),
        subscribeCrosshairMove() {}, unsubscribeCrosshairMove() {},
        remove() { removed.push(container.key) },
      }
    },
  }
  const bear = loadModule('utils/bearSwing.ts')()
  const csi = { CSI500_SWING_FIELDS: [], CSI500_SWING_PLOT_FIELDS: [] }
  const indicators = loadModule('utils/quantIndicators.ts')({ './bearSwing': bear, './csi500Swing': csi })
  const { state } = setup(t, {
    ...modules,
    './quantChart/series': loadModule('components/quantChart/series.ts')({ 'lightweight-charts': library }),
    '../utils/dateHighlightPrimitive': { DateHighlightPrimitive: class { setHighlights() {} } },
    '../utils/quantIndicators': indicators,
    '../utils/bearSwing': bear, '../utils/csi500Swing': csi,
  }, { props: {
    symbolCode: 'sh000852', symbolName: '中证1000', candles: [candle(3), candle(4), candle(5)],
    params: {
      ma: { periods: [2, 3, 4, 5] }, boll: { period: 2, multiplier: 2 },
      wr: { period: 2 }, rsi: { period: 2 }, macd: { fast: 2, slow: 3, signal: 2 },
      kdj: { period: 2, kSmoothing: 3, dSmoothing: 3 },
    },
    supportsAuxiliaryPanels: true, supportsBasisPanel: true, supportsCnOptionPutCallPanel: true,
    supportsFundPurchaseLimitPanel: true, supportsMarginTradingPanel: true, supportsVixPanel: true,
    supportsSelfSentimentPanel: true, supportsTurnoverConcentrationPanel: true, supportsUsVixPanel: true,
    supportsUsFearGreedPanel: true, supportsUsHedgeProxyPanel: true, supportsUsPutCallPanel: true,
    supportsUsTreasuryYieldPanel: true, supportsUsCreditSpreadPanel: true,
    cnOptionSeries: [{
      source_key: 'SSE-510300', exchange: 'SSE', exchange_label: '上交所', product_code: '510300',
      flow_points: [], put_call_points: [], vix_points: [{ trade_date: '2026-01-05', vix_close: 20 }],
    }],
  } })
  state.visibleSubPanels = state.availableSubPanelOptions.map(option => option.key)
  const keys = state.getActivePanelKeys()
  assert.equal(keys.length, 26)
  for (const key of keys) state[key + 'ContainerRef'] = { key }
  state.renderCharts()
  assert.equal(state.renderError, '')
  assert.deepEqual(new Set(writes.map(([key]) => key)), new Set(keys))
  const first = writes.splice(0)
  state.updateAllSeries()
  assert.deepEqual(writes, [])
  state.disposeCharts()
  assert.deepEqual(removed, keys)
  state.renderCharts()
  assert.equal(state.renderError, '')
  assert.deepEqual(writes, first)
  state.disposeCharts()
})
