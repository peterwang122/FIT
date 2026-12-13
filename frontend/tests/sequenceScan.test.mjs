import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, reactive } from 'vue'
import { loadModule, viewSetup } from './viewHarness.mjs'

const setup = viewSetup('views/QuantSequenceView.vue')
const event = (code, type = 'stock') => ({
  event_id: code, target_code: code, target_name: code, target_type: type,
})
const page = (number, code) => ({
  scan_result_id: 'scan', page: number, page_size: 1, total_event_count: 3,
  matched_event_count: 3, tradable_event_count: 3, matched_events: [event(code)],
})

// Resolve even aborted requests to check state ownership independently of Axios.
function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

async function scanner(t, api, route = { query: {} }) {
  const { state } = setup(t, {
    'vue-router': { useRoute: () => route },
    '../api/stocks': {
      fetchQuantSequenceScanTargetHits: async (_, code) => ({ hit_dates: [code], sell_trigger_dates: [code] }),
      fetchKline: async code => [{ code }],
      ...api,
    },
    '../components/KlineChart.vue': {},
    '../components/QuantSequenceRuleBuilder.vue': {},
    '../utils/quantSequence': { normalizeSequenceGroups: () => ({ groups: [{}] }) },
  })
  state.sequenceMode = 'market_scan'
  state.scanStartDate = '2026-01-05'
  state.scanEndDate = '2026-01-10'
  await nextTick()
  state.applyScanEventPage(page(1, 'A'))
  return state
}

test('switching rows cancels the hit lookup before it can request old candles', async t => {
  const old = deferred()
  const calls = []
  let oldSignal
  const state = await scanner(t, {
    fetchQuantSequenceScanTargetHits: (_, code, { signal }) => {
      if (code === 'B') return { hit_dates: ['B'], sell_trigger_dates: ['B2'] }
      oldSignal = signal
      return old.promise
    },
    fetchKline: async code => { calls.push(code); return [{ code }] },
  })
  const first = state.selectScanEvent(event('A'))
  await state.selectScanEvent(event('B'))
  assert.ok(oldSignal.aborted)
  old.resolve({ hit_dates: ['A'], sell_trigger_dates: ['A2'] })
  await first
  assert.deepEqual(calls, ['B'])
  assert.deepEqual(state.scanHitDates, ['B'])
  assert.deepEqual(state.scanSellTriggerDates, ['B2'])
  assert.equal(state.scanSymbolCode, 'B')
})

test('late ETF prices cannot overwrite the newest selection, even with the same event ID', async t => {
  const old = deferred()
  let signal
  const state = await scanner(t, {
    fetchEtfKline: (_, options) => { signal = options.signal; return old.promise },
  })
  const first = state.selectScanEvent(event('A', 'etf'))
  await nextTick()
  await state.selectScanEvent(event('B'))
  await state.selectScanEvent(event('A'))
  assert.ok(signal.aborted)
  old.resolve([{ code: 'stale' }])
  await first
  assert.deepEqual(state.scanCandles, [{ code: 'A' }])
  assert.equal(state.error, '')
})

test('superseded pages cannot change page, selection or the new pending state', async t => {
  const old = deferred()
  const fresh = deferred()
  const state = await scanner(t, {
    fetchQuantSequenceScanEvents: (_, number) => (number === 2 ? old : fresh).promise,
  })
  const first = state.loadScanEventsPage(2)
  const second = state.loadScanEventsPage(3)
  old.resolve(page(2, 'B'))
  await first
  assert.equal(state.scanPage, 1)
  assert.equal(state.scanLoading, true)
  assert.match(state.scanStatusMessage, /第 3 页/)
  fresh.resolve(page(3, 'C'))
  await second
  assert.equal(state.scanPage, 3)
  assert.equal(state.selectedScanEventId, 'C')
  assert.equal(state.scanSymbolCode, 'C')
  assert.equal(state.scanLoading, false)
})

test('late preview failures and page responses cannot clear a newer scan', async t => {
  const stalePage = deferred()
  const stalePreview = deferred()
  let count = 0
  const state = await scanner(t, {
    fetchQuantSequenceScanEvents: () => stalePage.promise,
    previewQuantSequenceScan: () => ++count === 1 ? stalePreview.promise : page(1, 'C'),
  })
  const oldPage = state.loadScanEventsPage(2)
  const oldPreview = state.executeMarketScan()
  await state.executeMarketScan()
  stalePage.resolve(page(2, 'B'))
  stalePreview.reject(new Error('old failure'))
  await Promise.all([oldPage, oldPreview])
  assert.equal(state.scanPreviewEvents[0].target_code, 'C')
  assert.deepEqual(state.scanCandles, [{ code: 'C' }])
  assert.equal(state.error, '')
})

test('changing target type clears the current scan and rejects its late preview', async t => {
  const preview = deferred()
  const state = await scanner(t, { previewQuantSequenceScan: () => preview.promise })
  const pending = state.executeMarketScan()
  state.targetType = 'etf'
  await nextTick()
  assert.equal(state.scanLoading, false)
  assert.equal(state.scanStatusMessage, '')
  preview.resolve(page(1, 'B'))
  await pending
  assert.equal(state.scanResultId, '')
  assert.deepEqual(state.scanPreviewEvents, [])
  assert.deepEqual(state.scanCandles, [])
})

test('stock and ETF candle clients forward the scan cancellation signal', async () => {
  const { signal } = new AbortController()
  const calls = []
  const api = loadModule('api/stocks.ts')({
    './client': { http: { get: async (_, options) => { calls.push(options.signal); return { data: {} } } } },
  })
  await api.fetchKline('A', { signal })
  await api.fetchEtfKline('B', { signal })
  assert.equal(calls.length, 2)
  assert.ok(calls.every(value => value === signal))
})

test('leaving a scan during route hydration prevents a stale strategy error', async t => {
  const strategy = deferred()
  const route = reactive({ query: {} })
  const state = await scanner(t, { fetchQuantStrategy: () => strategy.promise }, route)
  route.query.strategyId = '1'
  await nextTick()
  state.sequenceMode = 'single_target'
  await nextTick()
  strategy.reject(new Error('stale strategy'))
  await nextTick()
  assert.equal(state.error, '')
  assert.equal(state.strategyLoadMessage, '')
})
