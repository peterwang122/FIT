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

test('history distinguishes missed slots, uncertain checks, linked repairs and legacy records', async t => {
  const { state, html } = setup(t)
  state.tasks = [task('cn_macro_cycle_daily')]
  await state.selectTask(1)
  state.runs = [
    { id: 50, trigger_type: 'manual', status: 'success', scheduled_for: '2026-12-15T08:00:00' },
    { id: 51, trigger_type: 'missed', status: 'missed', delivery_state: 'finished', attempt_count: 0 },
    { id: 52, trigger_type: 'missed', status: 'review', delivery_state: 'review', summary: '历史计划未确认' },
    {
      id: 53, trigger_type: 'recovery', status: 'running', scheduled_for: '2026-12-16T08:00:00',
      target_date: '2026-12-14', recovery_of_id: 51, queue_name: 'fit-long', attempt_count: 2,
      delivery_state: 'waiting', next_attempt_at: '2026-12-16T09:01:00',
    },
  ]
  const text = html()
  assert.match(text, /#50 手动执行/)
  assert.match(text, /#51 跨日核查[^#]*漏调度[^#]*已尝试 0 次/)
  assert.match(text, /#52 跨日核查[^#]*待核查[^#]*历史计划未确认/)
  assert.match(text, /#53 自动复核与补采/)
  assert.match(text, /目标日 2026-12-14 · 原记录 #51 · 长任务队列 · 等待下次轮询 · 已尝试 2 次 · 下次检查 2026-12-16 09:01:00/)
  assert.equal(text.match(/目标日 2026/g)?.length, 1)
  assert.doesNotMatch(text, /null|undefined/)
})

test('published messages, actual execution and channel delivery have separate statuses', async t => {
  const { state, html } = setup(t)
  state.tasks = [task('cn_macro_cycle_daily')]
  await state.selectTask(1)
  state.runs = [
    { id: 60, trigger_type: 'schedule', status: 'queued', delivery_state: 'published', queue_name: 'fit-collections' },
    { id: 61, trigger_type: 'schedule', status: 'success', queue_name: 'fit-notifications',
      mail_state: 'sent', wechat_state: 'review' },
    { id: 62, trigger_type: 'manual', status: 'review', mail_state: 'review',
      summary: '需人工核查', error_message: '连接中断' },
    { id: 63, trigger_type: 'schedule', status: 'success', mail_state: 'sent', wechat_state: 'sent' },
  ]
  const text = html()
  assert.match(text, /等待执行[^#]*普通采集队列 · 已投递/)
  assert.match(text, /通知队列[^#]*邮件已发送[^#]*微信小程序待核查/)
  assert.match(text, /邮件待核查[^#]*需人工核查[^#]*连接中断/)
  assert.match(text, /微信小程序已同步/)
})

test('manual requests ignore double clicks and reuse one key after a lost response only', async t => {
  const calls = []
  let rejectFirst
  const api = loadModule('api/tasks.ts')({
    './client': { http: {
      post(url, body, config) {
        calls.push({ url, key: config.headers['Idempotency-Key'] })
        if (calls.length === 1) return new Promise((_, reject) => { rejectFirst = reject })
        return { data: { data: { id: 70 + calls.length } } }
      },
    } },
  })
  const tasks = [task('cn_macro_cycle_daily'), task('forex_daily', { id: 2 })]
  const { state, html } = setup(t, { runTaskNow: api.runTaskNow, fetchTasks: async () => tasks })
  state.tasks = tasks
  await state.selectTask(1)
  const first = state.runCurrentTask()
  await state.runCurrentTask()
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/tasks/1/run')
  assert.ok(calls[0].key && calls[0].key.length <= 128)
  rejectFirst(new Error('网络中断'))
  await first
  assert.match(html(), /重试上次请求/)
  await state.selectTask(2)
  await state.runCurrentTask()
  assert.notEqual(calls[1].key, calls[0].key)
  await state.selectTask(1)
  await state.runCurrentTask()
  assert.deepEqual(calls[2], calls[0])
  assert.match(html(), /执行记录 #73/)
  assert.doesNotMatch(html(), /重试上次请求/)
  await state.runCurrentTask({ detail: 2 })
  assert.equal(calls.length, 3)
  await state.runCurrentTask({ detail: 0 })
  assert.notEqual(calls[3].key, calls[0].key)
})

test('explicitly rejected manual requests allow a fresh intent after correction', async t => {
  const keys = []
  const { state, html } = setup(t, {
    runTaskNow: async (_, key) => {
      keys.push(key)
      throw { response: { status: 422, data: { detail: '参数有误' } } }
    },
  })
  state.tasks = [task('cn_macro_cycle_daily')]
  await state.selectTask(1)
  await state.runCurrentTask({ detail: 1 })
  assert.match(html(), /参数有误/)
  assert.doesNotMatch(html(), /重试上次请求/)
  await state.runCurrentTask({ detail: 1 })
  assert.notEqual(keys[0], keys[1])
})
