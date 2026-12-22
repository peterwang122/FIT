import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, reactive } from 'vue'
import { viewSetup } from './viewHarness.mjs'

const setup = viewSetup('components/QuantIndexChart.vue')
const candle = day => ({ trade_date: '2026-01-0' + day, open: 1, high: 2, low: 1, close: 2 })

function chart(t) {
  const params = reactive({ ma: [5] })
  const { state, props } = setup(t, {
    'lightweight-charts': {},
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
  assert.equal(updates.length, 1)
  assert.deepEqual(emotionUpdates, [[]])
  params.ma[0] = 8
  await nextTick()
  assert.equal(updates.length, 2)
  props.cnMarketFearGreedPoints = [{ trade_date: '2026-01-05', fear_greed_value: 0 }]
  await nextTick()
  assert.deepEqual(emotionUpdates[2], [{ time: '2026-01-05', value: 0 }])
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
