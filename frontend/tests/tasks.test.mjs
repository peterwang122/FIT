import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick } from 'vue'
import { loadModule, viewSetup } from './viewHarness.mjs'

const options = loadModule('utils/collectionOptions.ts')()
const tasksView = viewSetup('views/TasksManageView.vue', { render: true })
function setup(t, api = {}, query = {}) {
  return tasksView(t, {
    '../api/stocks': {},
    '../api/tasks': { fetchTaskRuns: async () => [], ...api },
    '../stores/auth': { useAuthStore: () => ({ isRoot: true, isAuthenticated: true }) },
    '../utils/collectionOptions': options,
    'vue-router': { useRoute: () => ({ query }), useRouter: () => ({ replace() {} }) },
  })
}

const task = (collector_key, fields = {}) => ({
  id: 1, task_type: 'collection', collector_key, market_scope: 'cn_stock', strategy_ids: [],
  enabled: true, schedule_time: '09:00', name: '测试采集', ...fields,
})

test('all editable collectors preserve keys and targets, including saved single-stock tasks', async t => {
  const { state } = setup(t)
  const all = options.COLLECTION_GROUPS.flatMap(group => group.options)
  assert.equal(all.length, 46)
  assert.equal(new Set(all.map(option => option.value)).size, 46)
  for (const option of all) {
    const code = option.requiresTargetSelection ? '000001' : option.fixedTargetCode ?? null
    state.tasks = [task(option.value, {
      target_type: option.targetType, target_code: code, target_name: code ? '原名称' : null,
      market_scope: option.marketScope, manual_only: !!option.manualOnly,
    })]
    await state.selectTask(1)
    await nextTick()
    assert.equal(state.canSave, true, option.value)
    const payload = state.toPayload()
    assert.equal(payload.collector_key, option.value)
    assert.equal(payload.target_code, code)
    assert.equal(payload.target_name, code ? '原名称' : null)
    assert.equal(payload.stock_code, option.requiresTargetSelection ? code : null)
    assert.equal(payload.enabled, !option.manualOnly)
  }
})

test('route prefill keeps the selected stock until an explicit change', async t => {
  const { state } = setup(t, {}, { task_type: 'collection', stock_code: '000001', stock_name: '测试标的' })
  await state.applyRoutePrefill()
  await nextTick()
  assert.equal(state.collectionKeyword, '000001')
  assert.equal(state.toPayload().target_name, '测试标的')
  state.applyCollectionOptionDefaults('market_regime_daily')
  assert.equal(state.toPayload().target_code, null)
  assert.equal(state.collectionKeyword, '')
})

test('legacy and unrecognized keys preserve metadata in a read-only detail pane', async t => {
  const { state, html } = setup(t)
  for (const key of ['csi_tech_concentration_daily', 'future_collector', null]) {
    state.tasks = [task(key, { collection_label: '兼容采集', target_code: 'XYZ' })]
    await state.selectTask(1)
    assert.equal(state.draft.collector_key, key ?? '')
    assert.equal(state.canSave, false)
    assert.equal(state.readOnlyCollection, true)
    const text = html()
    assert.match(text, /仅供查看/)
    assert.match(text, /XYZ/)
    assert.match(text, /最近执行记录/)
    assert.doesNotMatch(text, /保存修改|删除任务|立即执行|启用任务|停用任务|<select/)
  }
})

test('detail and list distinguish weekly, calendar, market and manual schedules', async t => {
  const { state, html } = setup(t)
  for (const [key, label] of [
    ['forex_daily', '周一至周五'], ['forex_intraday', '周一至周五'],
    ['usd_index_daily', '周一至周五'], ['usd_index_intraday', '周一至周五'],
    ['cn_macro_cycle_daily', '自然日'], ['douyin_coze_emotion_daily', '自然日'],
    ['market_regime_daily', 'A股交易日'], ['index_hk_daily', '港股交易日'],
    ['index_us_daily', '美股交易日'], ['excel_emotion_import', '仅手动'],
  ]) {
    state.tasks = [task(key)]
    await state.selectTask(1)
    assert.equal(options.formatTaskScheduleScope(state.currentTask), label)
    assert.ok(html().includes('调度规则为' + label), key)
  }
})

test('anomaly rendering uses only server summaries, including older servers without the field', async t => {
  const { state, html } = setup(t, {
    fetchTaskRuns: async () => [{ id: 4, status: 'queued', trigger_type: 'manual', scheduled_for: '2026-04-01' }],
  })
  state.tasks = [task('cn_macro_cycle_daily'), task('stock_daily', { id: 2, delivery_anomaly: null })]
  await state.selectTask(1)
  assert.doesNotMatch(html(), /疑似投递异常/)
  state.tasks[0].delivery_anomaly = { count: 2, oldest_run_id: 123, oldest_queued_at: '2026-04-01T12:13:14' }
  state.tasks[1].delivery_anomaly = { count: 3, oldest_run_id: 456, oldest_queued_at: '2026-04-02T00:00:00' }
  const text = html()
  assert.match(text, /共 5 条记录疑似投递异常/)
  assert.equal(text.match(/疑似投递异常 2 条，最早 #123（2026-04-01 12:13:14）/g)?.length, 2)
  assert.match(text, /创建已满 15 分钟/)
  assert.doesNotMatch(text, /漏发/)
})

test('a slower run list cannot replace the selected task history', async t => {
  let release
  const { state } = setup(t, {
    fetchTaskRuns: id => id === 1 ? new Promise(done => { release = done }) : [{ id: 20 }],
  })
  state.tasks = [task('cn_macro_cycle_daily'), task('stock_daily', { id: 2 })]
  const previous = state.selectTask(1)
  await state.selectTask(2)
  release([{ id: 10 }])
  await previous
  assert.equal(state.runs[0].id, 20)
})
