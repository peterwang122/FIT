import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick } from 'vue'
import { modules } from './chartModules.mjs'
import { viewSetup } from './viewHarness.mjs'

for (const name of ['KlineChart', 'QuantIndexChart']) {
  const setup = viewSetup('components/' + name + '.vue')

  test(name + ' retries a failed history window on the next gesture, never on redraw', async t => {
    const events = []
    const candle = { trade_date: '2026-01-05', open: 1, high: 2, low: 1, close: 2 }
    const { state, props } = setup(t, {
      ...modules,
      'lightweight-charts': {},
      '../utils/dateHighlightPrimitive': {},
      '../utils/quantIndicators': { buildQuantFilterDataset: () => ({}) },
      '../utils/bearSwing': { BEAR_SWING_FIELDS: [] },
      '../utils/csi500Swing': { CSI500_SWING_PLOT_FIELDS: [] },
    }, {
      props: { symbolCode: 'A', symbolName: 'A', candles: [candle], hasMoreHistory: true },
      emit: (...args) => events.push(args),
    })
    const nearLeft = () => state.maybeRequestMoreHistory({ from: 1, to: 20 })
    nearLeft()
    nearLeft()
    assert.deepEqual(events, [['requestMoreHistory', candle.trade_date]])
    props.loadingMoreHistory = true
    await nextTick()
    state.beginHistoryGesture()
    nearLeft()
    props.loadingMoreHistory = false // Failed. Same symbol and same oldest date.
    await nextTick()
    for (let i = 0; i < 5; i++) nearLeft()
    assert.equal(events.length, 1)

    state.beginHistoryGesture()
    state.maybeRequestMoreHistory({ from: 50, to: 70 })
    assert.equal(events.length, 1)
    nearLeft()
    nearLeft()
    assert.deepEqual(events[1], ['requestMoreHistory', candle.trade_date])
    assert.equal(events.length, 2)

    if (name === 'QuantIndexChart') {
      state.charts.main = {
        timeScale: () => ({
          getVisibleLogicalRange: () => ({ from: 1, to: 20 }),
          setVisibleLogicalRange: nearLeft,
        }),
      }
      state.zoomChart('out')
      assert.equal(events.length, 3, 'one zoom click and its range callback share one request')
    }
    const beforeEnd = events.length
    props.hasMoreHistory = false
    state.beginHistoryGesture()
    nearLeft()
    assert.equal(events.length, beforeEnd)
  })
}
