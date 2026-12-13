import assert from 'node:assert/strict'
import test from 'node:test'
import * as pinia from 'pinia'
import { loadModule, viewSetup } from './viewHarness.mjs'

const history = loadModule('utils/historyWindow.ts')()
const stock = loadModule('stores/stock.ts')
const indexView = viewSetup('views/QuantIndexView.vue')
const candle = (close, trade_date = '2026-04-10') => ({ close, trade_date })

// Deliberately ignore cancellation to exercise late responses too.
function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function storeFor(fetch) {
  return stock({
    pinia, '../utils/historyWindow': history,
    '../api/stocks': { fetchIndexKline: fetch, fetchForexKline: fetch },
  }).useStockStore(pinia.createPinia())
}

for (const kind of ['index', 'forex']) {
  test(kind + ' switches do not overwrite the current chart, cache or loading state', async () => {
    const requests = []
    const store = storeFor((...args) => {
      const request = deferred()
      requests.push({ ...request, signal: args.at(-1) })
      return request.promise
    })
    const select = code => {
      store[kind + 'Code'] = code
      return store.loadQuoteKline(kind)
    }
    const a = select('A')
    const b = select('B')
    assert.ok(requests[0].signal.aborted)
    requests[1].resolve([candle(2)])
    await b
    requests[0].resolve([candle(1)])
    await a
    assert.equal(store[kind + 'Candles'][0].close, 2)
    assert.equal(store[kind + 'HistoryByCode'].B.candles[0].close, 2)
    const c = select('C')
    assert.deepEqual(store[kind + 'Candles'], [])
    assert.ok(store[kind + 'Loading'])
    await select('B')
    requests[2].reject(new Error('stale failure'))
    await c
    assert.equal(store[kind + 'Loading'], false)
    assert.equal(store.error, '')
    assert.equal(store[kind + 'Candles'][0].close, 2)
  })

  test(kind + ' history is isolated by symbol and can retry after a failure', async () => {
    const pending = []
    const store = storeFor((code, start, end) => {
      if (!end) return Promise.resolve([candle(code === 'A' ? 1 : 2)])
      const request = deferred()
      pending.push(request)
      return request.promise
    })
    const select = code => {
      store[kind + 'Code'] = code
      return store.loadQuoteKline(kind)
    }
    await select('A')
    const old = store.loadMoreQuoteHistory(kind)
    await select('B')
    pending[0].resolve([candle(100, '2026-04-01')])
    await old
    assert.deepEqual(store[kind + 'HistoryByCode'].B.candles, [candle(2)])
    await select('A')
    const failed = store.loadMoreQuoteHistory(kind)
    pending[1].reject(new Error('offline'))
    await failed
    assert.equal(store[kind + 'HistoryLoadingMore'], false)
    const retry = store.loadMoreQuoteHistory(kind)
    pending[2].resolve([candle(3, '2026-04-01')])
    await retry
    assert.deepEqual(store[kind + 'Candles'].map(x => x.close), [3, 1])
  })
}

function dashboard(code, market, candles) {
  return {
    index: { code, name: code }, market, candles, supports_auxiliary_panels: false,
    emotion_points: [], basis_points: [], breadth_points: [], vix_points: [],
    us_vix_points: [], us_fear_greed_points: [], us_hedge_proxy_points: [],
  }
}

function dashboardFor(t, api) {
  return indexView(t, {
    '../api/stocks': api, '../utils/historyWindow': history,
    '../components/QuantIndexChart.vue': {}, '../components/QuantRuleGroupBuilder.vue': {},
    '../utils/quantIndicators': {}, '../utils/quantRuleGroups': {},
  }).state
}

test('a late A history response cannot release a newer A request after A → B → A', async t => {
  const pending = []
  const view = dashboardFor(t, {
    fetchIndexDashboard(code, options) {
      if (!options.endDate) return Promise.resolve(dashboard(code, 'cn', [candle(1)]))
      const request = deferred()
      pending.push(request)
      return request.promise
    },
  })
  await view.handleChartIndexSelect('A')
  const old = view.loadMoreDashboardHistory()
  await view.handleChartIndexSelect('B')
  await view.handleChartIndexSelect('A')
  assert.equal(view.loadingMoreHistory, false)
  const retry = view.loadMoreDashboardHistory()
  await view.loadMoreDashboardHistory()
  assert.equal(pending.length, 2)
  pending[0].resolve(dashboard('A', 'cn', [candle(100, '2026-04-01')]))
  await old
  assert.equal(view.loadingMoreHistory, true)
  pending[1].resolve(dashboard('A', 'cn', [candle(2, '2026-04-01')]))
  await retry
  assert.equal(view.loadingMoreHistory, false)
  assert.deepEqual(view.indexCandles.map(x => x.close), [2, 1])
})

test('market selection ignores superseded options', async t => {
  const old = deferred()
  const view = dashboardFor(t, {
    fetchIndexOptions: market => market === 'hk' ? old.promise : [{ code: 'US', name: 'US' }],
    fetchIndexDashboard: (code, { market }) => dashboard(code, market, [candle(2)]),
  })
  const hk = view.switchTargetMarket('hk')
  await view.switchTargetMarket('us')
  old.resolve([{ code: 'HK', name: 'HK' }])
  await hk
  assert.equal(view.indexCode, 'US')
  assert.equal(view.targetMarket, 'us')
  assert.deepEqual(Object.keys(view.dashboardStatesByKey), ['us:US'])
})

test('quote requests pass abort signals to the HTTP client', async () => {
  const { signal } = new AbortController()
  const requests = []
  const api = loadModule('api/stocks.ts')({
    './client': { http: { get: async (url, options) => { requests.push(options); return { data: {} } } } },
  })
  await api.fetchIndexOptions('hk', signal)
  await api.fetchIndexDashboard('A', { market: 'hk', signal })
  await api.fetchIndexKline('B', undefined, undefined, 'cn', signal)
  await api.fetchForexKline('C', undefined, undefined, signal)
  assert.equal(requests.length, 4)
  assert.ok(requests.every(options => options.signal === signal))
})
