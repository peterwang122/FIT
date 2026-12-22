import assert from 'node:assert/strict'
import test from 'node:test'
import { loadModule, viewSetup } from './viewHarness.mjs'

const view = viewSetup('components/CollectionQualityPanel.vue', { render: true })
const day = '2026-12-22'
const source = {
  key: 'raw:cffex:MO', label: '中金所 MO', kind: 'raw', status: 'incomplete',
  actual_date: day, available_at: day + 'T15:00:00', actual: 477, expected: 480,
  expected_contracts: 2, complete_contracts: 1, note: '缺少有效报价', resolved_by_id: 15,
  gaps: [{ contract: 'MO2701-C-6000', missing: 3, ranges: ['09:31–09:33'], reason: '缺少分钟行情' }],
}
const check = (id, extra = {}) => ({
  id, task_id: 1, task_name: '期权分钟', collector_key: 'option_minute_daily',
  run_id: 500, run_status: 'success', recovery_of_id: null, recheck_of_id: null,
  target_date: day, checked_at: day + 'T17:00:00', origin: 'run', rule_version: 'v1',
  status: 'incomplete', upstream_partial: true, source_count: 2, complete_sources: 0,
  gap_count: 1, resolved_by_id: null, sources: [source, {
    ...source, key: 'vix:cffex:MO', label: 'MO 波动率', kind: 'vix', status: 'unverified',
    expected: null, actual: 0, actual_date: null, available_at: null, expected_contracts: null,
    complete_contracts: null, gaps: [], note: '未取得来源', resolved_by_id: null,
  }], ...extra,
})
const page = (items, has_more = false) => ({ items, has_more })
const panel = (t, api = {}) => view(t, { '../api/quality': {
  fetchQualityHistory: async () => page([check(10, { sources: null })]),
  fetchQualityCheck: async id => check(id),
  ...api,
} })

function pending() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

test('quality API uses cursor and frozen day, and only posts to the check endpoint', async () => {
  const calls = []
  const http = Object.fromEntries(['get', 'post'].map(method => [method, async (...args) => {
    calls.push([method, ...args])
    return { data: { data: 'payload' } }
  }]))
  const api = loadModule('api/quality.ts')({ './client': { http } })
  const { signal } = new AbortController()
  assert.equal(await api.fetchQualityHistory(day, 25, signal), 'payload')
  assert.equal(await api.fetchQualityCheck(7, signal), 'payload')
  assert.equal(await api.recheckQuality(7), 'payload')
  assert.deepEqual(calls, [
    ['get', '/tasks/quality', { params: { target_date: day, before_id: 25, limit: 20 }, signal }],
    ['get', '/tasks/quality/7', { signal }],
    ['post', '/tasks/quality/7/recheck'],
  ])
})

test('folded panel loads summaries only and separates execution from evidence and source coverage', async t => {
  let selected
  const { state, html } = panel(t, { fetchQualityCheck: async id => {
    selected = id
    return check(id, { origin: 'recovery', recovery_of_id: 498, resolved_by_id: 16 })
  } })
  await state.loadHistory()
  assert.equal(selected, undefined)
  assert.match(html(), /aria-expanded="false"/)
  assert.match(html(), /不完整或缺失 1/)
  state.togglePanel()
  await Promise.resolve()
  assert.equal(selected, 10)
  const text = html()
  for (const field of ['质量不完整', '执行 #500 · 成功', '原执行 #498', '上游返回部分数据', '完整合约 1/2', '完整率 99.38%', '合约完整率 98.75%',
    '行情覆盖至 2026-12-22 15:00:00', '库内最后更新 未确认', 'MO2701-C-6000', '09:31–09:33',
    '来源补齐记录 #15', '补齐记录 #16', '只查库，不触发补采', '未核验']) {
    assert.ok(text.includes(field), field)
  }
  state.search = 'mo2701-c'
  assert.match(html(), /MO2701-C-6000/)
  assert.doesNotMatch(html(), /MO 波动率/)
  state.search = 'VIX'
  assert.match(html(), /MO 波动率/)
  assert.doesNotMatch(html(), /MO2701-C-6000/)
})

test('old pages and details cannot replace a more recent filter or selection', async t => {
  const stalePage = pending()
  const staleDetail = pending()
  const requests = []
  const { state } = panel(t, {
    fetchQualityHistory: (date, cursor, signal) => {
      requests.push({ date, cursor, signal })
      if (cursor) return stalePage.promise
      return date ? page([check(8)]) : page([check(10), check(9)], true)
    },
    fetchQualityCheck: id => id === 9 ? staleDetail.promise : check(id),
  })
  state.togglePanel()
  await state.loadHistory()
  const oldDetail = state.selectCheck(9)
  const oldPage = state.loadHistory(true)
  state.targetDate = day
  await state.loadHistory()
  assert.equal(requests[1].cursor, 9)
  assert.equal(requests[1].signal.aborted, true)
  assert.equal(requests[2].date, day)
  assert.equal(requests[2].cursor, undefined)
  stalePage.resolve(page([check(6)]))
  staleDetail.resolve(check(9))
  await Promise.all([oldPage, oldDetail])
  assert.deepEqual(state.history.map(item => item.id), [8])
  assert.equal(state.detail.id, 8)
  assert.equal(state.loading, false)
})

test('recheck is single flight, preserves the original and links to it', async t => {
  const reply = pending()
  const calls = []
  const { state, html } = panel(t, { recheckQuality: id => { calls.push(id); return reply.promise } })
  state.togglePanel()
  await state.loadHistory()
  const original = state.history[0]
  const recheck = state.recheck()
  await state.recheck()
  assert.deepEqual(calls, [10])
  reply.resolve(check(11, { origin: 'recheck', recheck_of_id: 10, status: 'complete', run_id: null, run_status: null }))
  await recheck
  assert.equal(state.history[1], original)
  assert.equal(original.status, 'incomplete')
  assert.equal(state.detail.id, 11)
  assert.match(html(), /原核验 #10/)
  assert.match(html(), /质量完整/)
  assert.match(html(), /无执行状态/)
})

test('a delayed recheck cannot hijack a new selection or leak across filter changes', async t => {
  const reply = pending()
  const { state } = panel(t, { recheckQuality: () => reply.promise })
  state.togglePanel()
  await state.loadHistory()
  const previous = state.recheck()
  await state.selectCheck(4)
  reply.resolve(check(11))
  await previous
  assert.equal(state.detail.id, 4)
  assert.deepEqual(state.history.map(item => item.id), [11, 10])
  const again = state.recheck()
  state.targetDate = day
  await state.loadHistory()
  await again
  assert.deepEqual(state.history.map(item => item.id), [10])
})

test('history, detail and recheck failures are distinct, safe to render and recoverable', async t => {
  const fail = () => { throw new Error('private server message') }
  let attempts = 0
  const { state, html } = panel(t, {
    fetchQualityHistory: () => attempts++ ? page([check(10)]) : fail(),
    fetchQualityCheck: id => id === 10 ? fail() : check(id),
    recheckQuality: fail,
  })
  state.togglePanel()
  await state.loadHistory()
  assert.match(html(), /核验记录加载失败/)
  await state.loadHistory()
  assert.match(html(), /无法加载这条核验记录/)
  await state.selectCheck(7)
  await state.recheck()
  assert.match(html(), /未收到复核结果/)
  assert.doesNotMatch(html(), /private server message|加载失败|无法加载这条核验记录/)
  assert.equal(state.detail.id, 7)
  assert.equal(state.rechecking, null)
})
