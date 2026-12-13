import assert from 'node:assert/strict'
import test from 'node:test'
import { loadModule, viewSetup } from './viewHarness.mjs'

const indicators = loadModule('utils/quantIndicators.ts')({
  './bearSwing': { BEAR_SWING_FIELDS: [] },
  './csi500Swing': { CSI500_SWING_FIELDS: [] },
})

test('emotion series preserves zero and gaps, including the shared series', () => {
  const candles = ['2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08'].map(trade_date => ({
    trade_date, high: 1, low: 1, close: 1,
  }))
  const points = [0, null, 50].map((emotion_value, i) => ({
    emotion_date: candles[i].trade_date, index_name: '沪深300', emotion_value,
  }))
  for (const name of ['沪深300', '上证指数']) {
    const series = indicators.calculateQuantEmotionSeries(candles, name, points)
    assert.deepEqual(series.data.map(item => item.value), [0, null, 50, null])
  }
})

const view = viewSetup('views/QuantStrategiesView.vue')
function setup(t, api) {
  const { state } = view(t, {
    '../api/stocks': api,
    '../components/KlineChart.vue': {},
    '../components/StrategyEquityCurveChart.vue': {},
    '../stores/auth': { useAuthStore: () => ({}) },
  })
  state.strategies = [1, 2].map(id => ({
    id, strategy_engine: 'sequence', sequence_mode: 'market_scan', strategy_type: 'stock',
    scan_start_date: '2026-01-05', scan_end_date: '2026-01-08', indicator_params: {},
    blue_filters: {}, red_filters: {}, blue_boll_filter: {}, red_boll_filter: {},
  }))
  state.selectStrategy(1)
  return state
}

test('a rejected valuation clears stale curves and exposes the stock and date', async t => {
  const detail = 'A 在 2026-01-07 缺少有效收盘价，无法完成回测估值，请核对行情。'
  const state = setup(t, {
    backtestQuantSequenceScan: async () => { throw { response: { data: { detail } } } },
  })
  state.sequenceScanResultId = 'previous'
  state.sequenceScanBacktest = { page: 1 }
  await state.loadSequenceScanBacktest(state.editingStrategy)
  assert.equal(state.error, detail)
  assert.equal(state.sequenceScanBacktest, null)
  assert.equal(state.sequenceScanResultId, '')
  assert.equal(state.curveLoading, false)
})

test('late scan response cannot replace a different strategy or its pending state', async t => {
  const pending = []
  const state = setup(t, {
    backtestQuantSequenceScan: (payload, { signal }) => new Promise(resolve => pending.push({ resolve, signal })),
  })
  state.sequenceScanResultId = 'first'
  const first = state.loadSequenceScanBacktest(state.editingStrategy)
  state.selectStrategy(2)
  state.sequenceScanResultId = 'second'
  const second = state.loadSequenceScanBacktest(state.editingStrategy)
  assert.equal(pending[0].signal.aborted, true)
  pending[0].resolve({ page: 3, page_size: 100, matched_events: [] })
  await first
  assert.equal(state.sequenceScanBacktest, null)
  assert.equal(state.curveLoading, true)
  pending[1].resolve({ page: 1, page_size: 100, matched_events: [] })
  await second
  assert.equal(state.sequenceScanBacktest.page, 1)
  assert.equal(state.curveLoading, false)
})

test('switching while saving does not reselect or run the previously edited strategy', async t => {
  let finish
  const state = setup(t, {
    updateQuantStrategy: () => new Promise(resolve => { finish = resolve }),
  })
  const saving = state.confirmAndLoadCurve()
  state.selectStrategy(2)
  finish({ ...state.strategies[0], name: '已保存' })
  await saving
  assert.equal(state.strategies[0].name, '已保存')
  assert.equal(state.selectedStrategyId, 2)
  assert.equal(state.curveRequested, false)
  assert.equal(state.error, '')
})

test('a fresh preview with an identical ID reloads the target chart', async t => {
  let quote = 10
  const state = setup(t, {
    previewQuantSequenceScan: async () => ({ scan_result_id: 'same', page: 1, page_size: 100 }),
    backtestQuantSequenceScan: async () => ({
      page: 1, page_size: 100, matched_events: [{ event_id: 'e', target_code: 'A', signal_date: '2026-01-05' }],
    }),
    fetchQuantStrategyTargetChart: async () => ({ target_code: 'A', candles: [{ close: quote }] }),
  })
  for (quote of [10, 11]) {
    await state.loadSequenceScanBacktest(state.editingStrategy, 1, true)
    assert.equal(state.targetChart.candles[0].close, quote)
  }
})
