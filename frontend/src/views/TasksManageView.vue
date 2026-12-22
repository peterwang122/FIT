<script setup lang="ts">
import CollectionQualityPanel from '../components/CollectionQualityPanel.vue'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import {
  createTask,
  deleteTask,
  fetchCollectionCatalog,
  fetchTaskRuns,
  fetchTasks,
  runTaskNow,
  saveManualDouyinEmotions,
  toggleTask,
  updateTask,
} from '../api/tasks'
import { fetchQuantStrategies, fetchSymbols } from '../api/stocks'
import { useAuthStore } from '../stores/auth'
import {
  editableOptions,
  findCollection,
  groupCollectionOptions,
  formatCollectionSchedule,
  formatTaskScheduleScope,
} from '../utils/collectionOptions'
import type { QuantStrategyConfig } from '../types/quant'
import type { StockSymbol } from '../types/stock'
import type {
  CollectionOption,
  ScheduledTask,
  ScheduledTaskRun,
  ScheduledTaskTriggerType,
  ScheduledTaskType,
  TaskDeliveryState,
  TaskMarketScope,
  TaskPayload,
} from '../types/tasks'

type TaskDraft = {
  name: string
  task_type: ScheduledTaskType
  market_scope: TaskMarketScope
  schedule_time: string
  enabled: boolean
  collector_key: string
  target_type: 'stock' | 'index' | null
  target_code: string
  target_name: string
  stock_code: string
  strategy_ids: number[]
}

function formatRunStatus(status: string | null | undefined): string {
  const labels: Record<string, string> = {
    queued: '等待执行', running: '运行中', success: '完成',
    partial: '部分完成', failed: '失败', skipped: '已跳过',
    review: '待核查', missed: '漏调度',
  }
  return status ? labels[status] || status : '尚未执行'
}

const triggerLabels: Record<ScheduledTaskTriggerType, string> = {
  manual: '手动执行', schedule: '定时执行', missed: '跨日核查', recovery: '自动复核与补采',
}
const deliveryLabels: Record<TaskDeliveryState, string> = {
  pending: '待投递', publishing: '投递中', published: '已投递', waiting: '等待下次轮询',
  running: '运行中', finished: '已结束', review: '待核查',
}
const queueLabels: Record<string, string> = {
  'fit-notifications': '通知队列', 'fit-collections': '普通采集队列', 'fit-long': '长任务队列',
  'fit-window': '限时采集队列', 'fit-recovery': '补采复核队列',
  'wechat-miniapp': '小程序队列', celery: '默认队列',
}
const mailLabels: Record<string, string> = {
  pending: '待发送', sending: '发送中', sent: '已发送', review: '待核查', failed: '发送失败',
}
const wechatLabels: Record<string, string> = {
  pending: '待同步', sending: '同步中', sent: '已同步', review: '待核查', disabled: '已停用', failed: '同步失败',
}

function runDetails(run: ScheduledTaskRun) {
  const state = run.delivery_state
  const details = []
  if (run.target_date) details.push(`目标日 ${run.target_date}`)
  if (run.recovery_of_id != null) details.push(`原记录 #${run.recovery_of_id}`)
  if (run.queue_name) details.push(queueLabels[run.queue_name] || run.queue_name)
  if (state && state !== 'finished' && state !== run.status) details.push(deliveryLabels[state] || state)
  if (run.attempt_count != null) details.push(`已尝试 ${run.attempt_count} 次`)
  if (run.next_attempt_at && state && ['pending', 'publishing', 'published', 'waiting'].includes(state)) {
    details.push(`下次检查 ${run.next_attempt_at.slice(0, 19).replace('T', ' ')}`)
  }
  return details.join(' · ')
}

type SourceStrategyInfo = {
  id: number | null
  name: string
  username: string
}

type ManualEmotionDraft = {
  emotion_date: string
  sz50_emotion: string
  hs300_emotion: string
  zz500_emotion: string
  zz1000_emotion: string
}

function createDefaultDraft(taskType: ScheduledTaskType): TaskDraft {
  return {
    name: '',
    task_type: taskType,
    market_scope: 'cn_stock',
    schedule_time: '09:00',
    enabled: true,
    collector_key: '',
    target_type: null,
    target_code: '',
    target_name: '',
    stock_code: '',
    strategy_ids: [],
  }
}

function extractErrorMessage(error: unknown, fallback: string) {
  if (typeof error === 'object' && error !== null) {
    const candidate = (error as { response?: { data?: { detail?: string } } }).response?.data?.detail
    if (typeof candidate === 'string' && candidate.trim()) {
      return candidate
    }
  }
  if (error instanceof Error && error.message.trim()) {
    return error.message
  }
  return fallback
}

function currentShanghaiDate() {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}

function cloneTaskToDraft(task: ScheduledTask): TaskDraft {
  const collectorKey = task.task_type === 'collection' ? task.collector_key ?? '' : ''
  return {
    name: task.name,
    task_type: task.task_type,
    market_scope: task.market_scope,
    schedule_time: task.schedule_time,
    enabled: task.enabled,
    collector_key: collectorKey,
    target_type: task.target_type,
    target_code: task.target_code ?? task.stock_code ?? '',
    target_name: task.target_name ?? task.stock_name ?? '',
    stock_code: task.stock_code ?? '',
    strategy_ids: [...task.strategy_ids],
  }
}

let collectionSearchTimer: number | null = null

const authStore = useAuthStore()
const route = useRoute()
const router = useRouter()

const tasks = ref<ScheduledTask[]>([])
const catalog = ref<CollectionOption[]>([])
const catalogError = ref(false)
const collectionOptions = computed(() => authStore.isRoot ? editableOptions(catalog.value) : [])
const collectionGroups = computed(() => groupCollectionOptions(collectionOptions.value))
const stockOption = computed(() => collectionOptions.value.find(item => item.requires_target))
const strategyOptions = ref<QuantStrategyConfig[]>([])
const selectedTaskId = ref<number | null>(null)
const runs = ref<ScheduledTaskRun[]>([])
const loading = ref(false)
const runsLoading = ref(false)
const saving = ref(false)
const actionLoading = ref(false)
// The server may have committed the run even if the response was lost.
const pendingRunKeys = reactive(new Map<number, string>())
const manualEmotionSaving = ref(false)
const error = ref('')
const message = ref('')
const isCreating = ref(false)
const sourceStrategy = ref<SourceStrategyInfo | null>(null)
const draft = reactive<TaskDraft>(createDefaultDraft('notification'))
const manualEmotionDraft = reactive<ManualEmotionDraft>({
  emotion_date: currentShanghaiDate(),
  sz50_emotion: '',
  hs300_emotion: '',
  zz500_emotion: '',
  zz1000_emotion: '',
})

const collectionKeyword = ref('')
const selectedCollectionName = ref('')
const showCollectionSuggestions = ref(false)
const collectionSuggestionLoading = ref(false)
const collectionSuggestions = ref<StockSymbol[]>([])

const currentTask = computed(() => tasks.value.find((item) => item.id === selectedTaskId.value) ?? null)
const isCurrentDouyinEmotionTask = computed(
  () =>
    !isCreating.value &&
    currentTask.value?.task_type === 'collection' &&
    collectionOptions.value.some(option =>
      option.collector_key === currentTask.value?.collector_key && option.manual_emotions,
    ) &&
    authStore.isRoot,
)
const canSaveManualEmotion = computed(() => {
  if (!isCurrentDouyinEmotionTask.value || !manualEmotionDraft.emotion_date || manualEmotionSaving.value) return false
  return [
    manualEmotionDraft.sz50_emotion,
    manualEmotionDraft.hs300_emotion,
    manualEmotionDraft.zz500_emotion,
    manualEmotionDraft.zz1000_emotion,
  ].every((rawValue) => {
    const normalizedValue = String(rawValue ?? '').trim()
    if (!normalizedValue) return false
    const value = Number(normalizedValue)
    return Number.isFinite(value) && value >= 0 && value <= 100
  })
})
const canCreateCollection = computed(() => collectionOptions.value.length > 0)
const canCreateNotification = computed(() => authStore.isAuthenticated && !authStore.isGuest)
const targetEmail = computed(() => authStore.user?.email ?? null)
const currentCollectionTargetOption = computed(() =>
  draft.task_type === 'collection'
    ? collectionOptions.value.find(option => option.collector_key === draft.collector_key)
    : undefined,
)
const manualOnly = computed(() => currentCollectionTargetOption.value?.schedule_kind === 'manual')
const invalidPollTime = computed(() => {
  const end = currentCollectionTargetOption.value?.poll_end_time
  return !!end && draft.schedule_time >= end
})
const readOnlyCollection = computed(() => draft.task_type === 'collection' && !currentCollectionTargetOption.value)
const deliveryAnomalyCount = computed(() =>
  tasks.value.reduce((count, task) => count + (task.delivery_anomaly?.count ?? 0), 0),
)

function deliveryWarning(task: ScheduledTask) {
  const anomaly = task.delivery_anomaly
  if (!anomaly?.count) return ''
  const created = anomaly.oldest_queued_at.slice(0, 19).replace('T', ' ')
  return `疑似投递异常 ${anomaly.count} 条，最早 #${anomaly.oldest_run_id}（${created}）`
}

const isSingleStockCollection = computed(
  () => draft.task_type === 'collection' && currentCollectionTargetOption.value?.requires_target,
)
const selectedCollectionTargetLabel = computed(() => {
  if (!draft.target_code.trim()) return ''
  return draft.target_name.trim() || selectedCollectionName.value.trim() || '未匹配到名称'
})

const formTitle = computed(() => {
  if (isCreating.value) {
    return draft.task_type === 'collection' ? '新建采集任务' : '新建通知任务'
  }
  if (readOnlyCollection.value) return currentTask.value?.name ?? '任务详情'
  return currentTask.value ? `编辑任务：${currentTask.value.name}` : '任务详情'
})

const canSave = computed(() => {
  if (!draft.name.trim() || !draft.schedule_time.trim()) return false
  if (draft.task_type === 'collection') {
    const option = currentCollectionTargetOption.value
    return !invalidPollTime.value && !!option && (!option.requires_target || Boolean(draft.target_code.trim()))
  }
  return canCreateNotification.value && Boolean(targetEmail.value) && draft.strategy_ids.length > 0
})

function resetCollectionPicker() {
  collectionKeyword.value = ''
  selectedCollectionName.value = ''
  showCollectionSuggestions.value = false
  collectionSuggestions.value = []
  collectionSuggestionLoading.value = false
}

function clearSourceStrategy() {
  sourceStrategy.value = null
}

function clearCollectionTarget() {
  draft.target_code = ''
  draft.target_name = ''
  draft.stock_code = ''
  resetCollectionPicker()
}

function applyCollectionOptionDefaults(collectorKey: string) {
  const option = collectionOptions.value.find(item => item.collector_key === collectorKey)
  if (!option) return
  draft.collector_key = option.collector_key
  draft.market_scope = option.market_scope
  draft.target_type = option.target_type
  if (option.schedule_kind === 'manual') {
    draft.enabled = false
  }
  if (option.requires_target) {
    clearCollectionTarget()
    return
  }
  draft.target_code = option.fixed_target_code ?? ''
  draft.target_name = option.fixed_target_name ?? ''
  draft.stock_code = ''
  resetCollectionPicker()
}

function applyDraftTask(taskType: ScheduledTaskType) {
  if (taskType === 'collection') {
    draft.strategy_ids = []
    applyCollectionOptionDefaults(
      draft.collector_key || stockOption.value?.collector_key || collectionOptions.value[0]?.collector_key,
    )
    return
  }
  clearCollectionTarget()
  clearSourceStrategy()
}

function toPayload(): TaskPayload {
  return {
    name: draft.name.trim(),
    task_type: draft.task_type,
    market_scope: draft.market_scope,
    schedule_time: draft.schedule_time,
    enabled: manualOnly.value ? false : draft.enabled,
    collector_key: currentCollectionTargetOption.value?.collector_key ?? null,
    target_type: draft.task_type === 'collection' ? draft.target_type : null,
    target_code: draft.task_type === 'collection' ? draft.target_code.trim() || null : null,
    target_name: draft.task_type === 'collection' ? draft.target_name.trim() || null : null,
    stock_code:
      draft.task_type === 'collection' && currentCollectionTargetOption.value?.requires_target
        ? draft.stock_code.trim() || null
        : null,
    strategy_ids: draft.task_type === 'notification' ? draft.strategy_ids : [],
  }
}

async function syncCollectionPickerFromCode(stockCode: string, stockName?: string | null) {
  const normalizedCode = stockCode.trim()
  draft.target_type = 'stock'
  draft.target_code = normalizedCode
  draft.stock_code = normalizedCode
  draft.target_name = stockName?.trim() || ''
  collectionKeyword.value = normalizedCode
  selectedCollectionName.value = draft.target_name
  if (!normalizedCode || draft.target_name) return
  try {
    const items = await fetchSymbols(20, normalizedCode)
    const exactMatch = items.find((item) => item.ts_code === normalizedCode)
    if (exactMatch && !draft.target_name && draft.target_code === normalizedCode && isSingleStockCollection.value) {
      draft.target_name = exactMatch.stock_name
      selectedCollectionName.value = exactMatch.stock_name
    }
  } catch {
    // keep code visible if lookup fails
  }
}

function resetForCreate(taskType: ScheduledTaskType, nextSourceStrategy: SourceStrategyInfo | null = null) {
  isCreating.value = true
  selectedTaskId.value = null
  runs.value = []
  Object.assign(draft, createDefaultDraft(taskType))
  resetCollectionPicker()
  sourceStrategy.value = nextSourceStrategy
  message.value = ''
  error.value = ''
  applyDraftTask(draft.task_type)
}

let runsRequest = 0

async function loadRuns(taskId: number) {
  const request = ++runsRequest
  const isCurrent = () => request === runsRequest && selectedTaskId.value === taskId
  runsLoading.value = true
  try {
    const result = await fetchTaskRuns(taskId)
    if (isCurrent()) runs.value = result
  } catch (loadError) {
    if (isCurrent()) error.value = extractErrorMessage(loadError, '执行记录加载失败')
  } finally {
    if (isCurrent()) runsLoading.value = false
  }
}

async function selectTask(taskId: number) {
  const target = tasks.value.find((item) => item.id === taskId)
  if (!target) return
  isCreating.value = false
  selectedTaskId.value = taskId
  clearSourceStrategy()
  // Hydrating a saved task must never trigger defaults intended for a new selection.
  resetCollectionPicker()
  Object.assign(draft, cloneTaskToDraft(target))
  runs.value = []
  if (isSingleStockCollection.value) {
    void syncCollectionPickerFromCode(draft.target_code || draft.stock_code, target.target_name || target.stock_name)
  }
  message.value = ''
  error.value = ''
  await loadRuns(taskId)
}

async function loadTasks(preferredTaskId?: number | null, preserveCreateState = false) {
  loading.value = true
  try {
    tasks.value = await fetchTasks()
    if (preserveCreateState) {
      selectedTaskId.value = null
      runs.value = []
      return
    }

    const nextId = preferredTaskId ?? selectedTaskId.value ?? tasks.value[0]?.id ?? null
    if (nextId && tasks.value.some((item) => item.id === nextId)) {
      await selectTask(nextId)
    } else {
      selectedTaskId.value = null
      runs.value = []
      if (!isCreating.value) {
        Object.assign(draft, createDefaultDraft(canCreateCollection.value ? 'collection' : 'notification'))
        resetCollectionPicker()
        clearSourceStrategy()
        applyDraftTask(draft.task_type)
      }
    }
  } catch (loadError) {
    error.value = extractErrorMessage(loadError, '任务列表加载失败')
  } finally {
    loading.value = false
  }
}

async function loadCollectionCatalog() {
  try {
    const items = await fetchCollectionCatalog()
    if (!Array.isArray(items) || !items.length || items.some(item => !item?.collector_key)) {
      throw new Error('Invalid collector catalog')
    }
    catalog.value = items
    catalogError.value = false
  } catch {
    // API rollback or network failure must not prevent notification management
    // or let a missing key silently fall back to a different collector.
    catalog.value = []
    catalogError.value = true
  }
}

async function loadStrategyOptions() {
  if (!canCreateNotification.value) {
    strategyOptions.value = []
    return
  }
  try {
    strategyOptions.value = await fetchQuantStrategies()
  } catch (loadError) {
    error.value = extractErrorMessage(loadError, '策略列表加载失败')
  }
}

async function loadCollectionSuggestions(keyword: string) {
  const trimmed = keyword.trim()
  if (!trimmed) {
    collectionSuggestions.value = []
    collectionSuggestionLoading.value = false
    return
  }
  const isCurrent = () => isSingleStockCollection.value && collectionKeyword.value.trim() === trimmed
  if (!isCurrent()) return
  collectionSuggestionLoading.value = true
  try {
    const items = await fetchSymbols(12, trimmed)
    if (isCurrent()) collectionSuggestions.value = items
  } catch {
    if (isCurrent()) collectionSuggestions.value = []
  } finally {
    if (isCurrent()) collectionSuggestionLoading.value = false
  }
}

function scheduleCollectionSearch(keyword: string) {
  if (collectionSearchTimer) {
    window.clearTimeout(collectionSearchTimer)
  }
  collectionSearchTimer = window.setTimeout(() => {
    void loadCollectionSuggestions(keyword)
  }, 280)
}

function handleCollectionInput(event: Event) {
  const value = (event.target as HTMLInputElement).value
  collectionKeyword.value = value
  draft.target_type = 'stock'
  draft.target_code = value.trim()
  draft.stock_code = value.trim()
  draft.target_name = ''
  selectedCollectionName.value = ''
  showCollectionSuggestions.value = Boolean(value.trim())
  scheduleCollectionSearch(value)
}

function pickCollectionSymbol(symbol: StockSymbol) {
  draft.target_type = 'stock'
  draft.target_code = symbol.ts_code
  draft.stock_code = symbol.ts_code
  draft.target_name = symbol.stock_name
  collectionKeyword.value = symbol.ts_code
  selectedCollectionName.value = symbol.stock_name
  collectionSuggestions.value = []
  collectionSuggestionLoading.value = false
  showCollectionSuggestions.value = false
}

function handleCollectionBlur() {
  window.setTimeout(() => {
    showCollectionSuggestions.value = false
  }, 120)
}

async function applyRoutePrefill() {
  const taskType = typeof route.query.task_type === 'string' ? route.query.task_type : ''
  const stockCode = typeof route.query.stock_code === 'string' ? route.query.stock_code.trim() : ''
  if (taskType !== 'collection' || !stockCode || !stockOption.value) {
    return false
  }

  const sourceStrategyIdRaw = typeof route.query.source_strategy_id === 'string' ? route.query.source_strategy_id : ''
  const sourceStrategyId = /^\d+$/.test(sourceStrategyIdRaw) ? Number(sourceStrategyIdRaw) : null
  const sourceStrategyName =
    typeof route.query.source_strategy_name === 'string' ? route.query.source_strategy_name.trim() : ''
  const sourceUsername = typeof route.query.source_username === 'string' ? route.query.source_username.trim() : ''
  const stockName = typeof route.query.stock_name === 'string' ? route.query.stock_name : ''

  resetForCreate('collection', {
    id: sourceStrategyId,
    name: sourceStrategyName,
    username: sourceUsername,
  })
  await syncCollectionPickerFromCode(stockCode, stockName)

  const nextQuery = { ...route.query }
  delete nextQuery.task_type
  delete nextQuery.stock_code
  delete nextQuery.stock_name
  delete nextQuery.source_strategy_id
  delete nextQuery.source_strategy_name
  delete nextQuery.source_username
  await router.replace({ path: route.path, query: nextQuery })
  return true
}

async function saveTask() {
  if (!canSave.value) return
  saving.value = true
  error.value = ''
  message.value = ''
  try {
    const payload = toPayload()
    const saved =
      isCreating.value || !selectedTaskId.value
        ? await createTask(payload)
        : await updateTask(selectedTaskId.value, payload)
    message.value = isCreating.value || !selectedTaskId.value ? `任务已创建：${saved.name}` : `任务已更新：${saved.name}`
    isCreating.value = false
    clearSourceStrategy()
    await loadTasks(saved.id)
  } catch (saveError) {
    error.value = extractErrorMessage(saveError, '任务保存失败')
  } finally {
    saving.value = false
  }
}

async function toggleCurrentTask() {
  if (!currentTask.value || readOnlyCollection.value) return
  actionLoading.value = true
  error.value = ''
  message.value = ''
  try {
    const updated = await toggleTask(currentTask.value.id, !currentTask.value.enabled)
    message.value = updated.enabled ? `任务已启用：${updated.name}` : `任务已停用：${updated.name}`
    await loadTasks(updated.id)
  } catch (toggleError) {
    error.value = extractErrorMessage(toggleError, '任务状态更新失败')
  } finally {
    actionLoading.value = false
  }
}

async function runCurrentTask(event?: MouseEvent) {
  // A local request can finish before the second click of a double click.
  if (!currentTask.value || readOnlyCollection.value || actionLoading.value || (event?.detail ?? 0) > 1) return
  actionLoading.value = true
  error.value = ''
  message.value = ''
  const task = currentTask.value
  try {
    const key = pendingRunKeys.get(task.id) ?? crypto.getRandomValues(new Uint32Array(4)).join('-')
    pendingRunKeys.set(task.id, key)
    const run = await runTaskNow(task.id, key)
    pendingRunKeys.delete(task.id)
    if (selectedTaskId.value !== task.id) return
    await loadTasks(task.id)
    if (selectedTaskId.value === task.id) message.value = `已收到手动请求，执行记录 #${run.id}`
  } catch (runError) {
    const status = (runError as { response?: { status?: number } } | null)?.response?.status
    if (status && status >= 400 && status < 500 && status !== 408) pendingRunKeys.delete(task.id)
    if (selectedTaskId.value !== task.id) return
    error.value = extractErrorMessage(runError, '任务立即执行失败')
    if (pendingRunKeys.has(task.id)) error.value += '。提交结果未知，请重试上次请求。'
  } finally {
    actionLoading.value = false
  }
}

async function submitManualEmotion() {
  if (!currentTask.value || !canSaveManualEmotion.value) return
  manualEmotionSaving.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await saveManualDouyinEmotions(currentTask.value.id, {
      emotion_date: manualEmotionDraft.emotion_date,
      sz50_emotion: Number(manualEmotionDraft.sz50_emotion),
      hs300_emotion: Number(manualEmotionDraft.hs300_emotion),
      zz500_emotion: Number(manualEmotionDraft.zz500_emotion),
      zz1000_emotion: Number(manualEmotionDraft.zz1000_emotion),
    })
    if (selectedTaskId.value !== result.run.scheduled_task_id) return
    message.value = result.summary
    await loadTasks(result.run.scheduled_task_id)
  } catch (submitError) {
    error.value = extractErrorMessage(submitError, '四项情绪指标手工录入失败')
  } finally {
    manualEmotionSaving.value = false
  }
}

async function removeCurrentTask() {
  if (!currentTask.value || readOnlyCollection.value) return
  actionLoading.value = true
  error.value = ''
  message.value = ''
  try {
    const deletingId = currentTask.value.id
    await deleteTask(deletingId)
    message.value = '任务已删除'
    selectedTaskId.value = null
    runs.value = []
    clearSourceStrategy()
    await loadTasks(tasks.value.find((item) => item.id !== deletingId)?.id ?? null)
  } catch (deleteError) {
    error.value = extractErrorMessage(deleteError, '任务删除失败')
  } finally {
    actionLoading.value = false
  }
}

watch(
  () => [
    route.query.task_type,
    route.query.stock_code,
    route.query.stock_name,
    route.query.source_strategy_id,
    route.query.source_strategy_name,
    route.query.source_username,
  ],
  async () => {
    if (!authStore.isAuthenticated) return
    await applyRoutePrefill()
  },
)

onMounted(async () => {
  await authStore.ensureInitialized()
  if (!authStore.isAuthenticated) return
  if (!authStore.isGuest) {
    await Promise.all([loadCollectionCatalog(), loadStrategyOptions()])
  }
  const hasPrefill = await applyRoutePrefill()
  await loadTasks(null, hasPrefill)
  if (!tasks.value.length && canCreateNotification.value && !hasPrefill) {
    resetForCreate(canCreateCollection.value ? 'collection' : 'notification')
  }
})

onUnmounted(() => {
  if (collectionSearchTimer) {
    window.clearTimeout(collectionSearchTimer)
  }
})
</script>

<template>
  <CollectionQualityPanel v-if="authStore.isRoot" />
  <section class="tasks-grid">
    <section class="card task-list-card">
      <div class="progress-section-head">
        <div class="progress-section-copy">
          <h3>我的任务</h3>
          <p class="muted">任务按当前登录用户隔离；root 可创建采集任务，普通用户可创建通知任务。</p>
        </div>
        <div class="compact-toolbar">
          <button v-if="canCreateCollection" class="btn" @click="resetForCreate('collection')">新建采集任务</button>
          <button v-if="canCreateNotification" class="btn primary" @click="resetForCreate('notification')">
            新建通知任务
          </button>
        </div>
      </div>

      <p v-if="error" class="banner-error">{{ error }}</p>
      <p v-else-if="message" class="banner-success">{{ message }}</p>

      <p v-if="catalogError" class="banner-error" role="status">
        采集目录暂不可用，已有采集任务仅供查看。请稍后刷新页面重试。
      </p>
      <p v-if="deliveryAnomalyCount" class="banner-error" role="status">
        共 {{ deliveryAnomalyCount }} 条记录疑似投递异常，请核对下方标记的任务及执行记录。
      </p>
      <p v-if="loading" class="muted">任务列表加载中...</p>
      <div v-else-if="tasks.length" class="timeline quant-strategy-list task-list">
        <button
          v-for="item in tasks"
          :key="item.id"
          type="button"
          class="sidebar-link quant-strategy-item"
          :class="{ active: selectedTaskId === item.id && !isCreating }"
          @click="selectTask(item.id)"
        >
          <strong>{{ item.name }}</strong>
          <span>
            {{ item.task_type === 'collection' ? (item.collection_label || '采集任务') : '通知任务' }} /
            {{ item.manual_only ? '仅手动' : item.schedule_time }}
          </span>
          <span v-if="item.task_type === 'collection'">
            {{ formatTaskScheduleScope(item, catalog) }}
            <template v-if="item.target_code && item.target_name"> / {{ item.target_code }} / {{ item.target_name }}</template>
          </span>
          <span v-else>{{ item.strategy_names.length }} 条策略 / {{ item.target_email || '未设置邮箱' }}</span>
          <span>{{ item.manual_only ? '仅手动' : item.enabled ? '启用中' : '已停用' }} / {{ formatRunStatus(item.last_run_status) }}</span>
          <span v-if="item.delivery_anomaly?.count" class="banner-error">{{ deliveryWarning(item) }}</span>
          <span v-if="item.last_run_status === 'partial'">{{ item.last_run_summary }}</span>
        </button>
      </div>
      <p v-else class="muted">
        {{ authStore.isGuest ? '游客账号当前没有可管理的任务。' : '当前还没有任务，先在右上角创建一条吧。' }}
      </p>
    </section>

    <section class="card task-detail-card">
      <template v-if="isCreating || currentTask">
        <div class="progress-section-head">
          <div class="progress-section-copy">
            <h3>{{ formTitle }}</h3>
            <p v-if="!readOnlyCollection" class="muted">
              <template v-if="draft.task_type === 'collection'">
                {{
                  manualOnly
                    ? '这条采集任务只支持手动“立即执行”，不会进入自动调度。'
                    : '采集任务按下方调度规则自动运行。手动“立即执行”不受休市日跳过规则影响。'
                }}
              </template>
              <template v-else>
                通知任务会按当前账户邮箱发送策略汇总邮件，即使当天没有信号也会写明“无操作”。
              </template>
            </p>
          </div>
          <span v-if="currentTask && !isCreating" class="account-readonly-tag">
            {{ currentTask.manual_only ? '仅手动' : currentTask.enabled ? '启用中' : '已停用' }}
          </span>
        </div>

        <p v-if="currentTask?.delivery_anomaly?.count" class="banner-error" role="status">
          {{ deliveryWarning(currentTask) }}。记录创建已满 15 分钟，仍在排队，尚未绑定 Celery 任务 ID，也没有开始或结束时间。请先核实投递情况。
        </p>
        <div v-if="readOnlyCollection && currentTask" class="task-form-section">
          <strong>{{ currentTask.collection_label || '采集任务' }}（{{ draft.collector_key || '未提供采集键' }}）</strong>
          <p class="muted">{{ findCollection(catalog, draft.collector_key) ? '当前采集不开放编辑' : '当前版本无法识别这项采集' }}，仅供查看。</p>
          <p>{{ formatTaskScheduleScope(currentTask, catalog) }} / {{ currentTask.schedule_time }}</p>
          <p v-if="draft.target_code">{{ draft.target_code }} {{ draft.target_name }}</p>
        </div>
        <div v-else class="quant-strategy-form">
          <label class="quant-field">
            <span class="quant-field-label">任务名称</span>
            <input
              v-model="draft.name"
              class="input"
              :placeholder="draft.task_type === 'collection' ? '例如：美股 VIX 日更' : '例如：每日策略通知'"
            />
          </label>
          <label class="quant-field">
            <span class="quant-field-label">任务类型</span>
            <select v-model="draft.task_type" class="input" :disabled="!isCreating" @change="applyDraftTask(draft.task_type)">
              <option v-if="canCreateCollection" value="collection">采集任务</option>
              <option v-if="canCreateNotification" value="notification">通知任务</option>
            </select>
          </label>
          <label class="quant-field">
            <span class="quant-field-label">执行时间</span>
            <input v-model="draft.schedule_time" class="input" type="time" :disabled="manualOnly" />
          </label>
          <label class="quant-field">
            <span class="quant-field-label">启用状态</span>
            <select v-model="draft.enabled" class="input" :disabled="manualOnly">
              <option :value="true">启用</option>
              <option :value="false">{{ manualOnly ? '仅手动' : '停用' }}</option>
            </select>
          </label>
        </div>

        <section v-if="isCurrentDouyinEmotionTask" class="task-form-section task-manual-emotion-section">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>手工录入四大指数情绪</h3>
              <p class="muted">指定日期后填写四项原始值；提交会覆盖该日旧值，并立即重算当日量化指数看板。</p>
            </div>
            <span class="account-readonly-tag">0–100</span>
          </div>

          <div class="task-manual-emotion-grid">
            <label class="quant-field">
              <span class="quant-field-label">指标日期</span>
              <input v-model="manualEmotionDraft.emotion_date" class="input" type="date" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">上证50</span>
              <input v-model="manualEmotionDraft.sz50_emotion" class="input" type="number" min="0" max="100" step="0.01" placeholder="0–100" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">沪深300</span>
              <input v-model="manualEmotionDraft.hs300_emotion" class="input" type="number" min="0" max="100" step="0.01" placeholder="0–100" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">中证500</span>
              <input v-model="manualEmotionDraft.zz500_emotion" class="input" type="number" min="0" max="100" step="0.01" placeholder="0–100" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">中证1000</span>
              <input v-model="manualEmotionDraft.zz1000_emotion" class="input" type="number" min="0" max="100" step="0.01" placeholder="0–100" />
            </label>
          </div>

          <div class="progress-hero-actions task-manual-emotion-actions">
            <button class="btn primary" :disabled="!canSaveManualEmotion" @click="submitManualEmotion()">
              {{ manualEmotionSaving ? '保存并重算中...' : '保存四项指标并重算' }}
            </button>
          </div>
        </section>

        <div v-if="currentCollectionTargetOption" class="task-form-section">
          <div v-if="sourceStrategy" class="task-source-banner">
            <strong>来源策略</strong>
            <span>来自 {{ sourceStrategy.username }} / {{ sourceStrategy.name }}</span>
          </div>

          <label class="quant-field">
            <span class="quant-field-label">采集对象</span>
            <select v-model="draft.collector_key" class="input" @change="applyCollectionOptionDefaults(draft.collector_key)">
              <optgroup v-for="group in collectionGroups" :key="group.group" :label="group.group">
                <option v-for="option in group.options" :key="option.collector_key" :value="option.collector_key">
                  {{ option.label }}
                </option>
              </optgroup>
            </select>
          </label>

          <p class="muted task-collection-hint">{{ currentCollectionTargetOption.description }}</p>
          <p class="muted">
            调度规则为{{ formatCollectionSchedule(currentCollectionTargetOption) }}
            <template v-if="currentCollectionTargetOption.poll_end_time">
              · {{ currentCollectionTargetOption.poll_inside_run ? '同一执行记录内' : '按计划' }}每
              {{ currentCollectionTargetOption.poll_interval_minutes }} 分钟检查一次，最晚至
              {{ currentCollectionTargetOption.poll_end_time }}
            </template>
          </p>
          <p v-if="invalidPollTime" class="banner-error" role="alert">
            执行时间必须早于轮询结束时间 {{ currentCollectionTargetOption.poll_end_time }}。
          </p>

          <template v-if="isSingleStockCollection">
            <label class="quant-field">
              <span class="quant-field-label">A股股票</span>
              <div class="search-wrap">
                <input
                  :value="collectionKeyword"
                  class="input"
                  placeholder="输入股票代码或名称后选择"
                  @focus="showCollectionSuggestions = Boolean(collectionKeyword.trim())"
                  @input="handleCollectionInput"
                  @blur="handleCollectionBlur"
                />
                <ul v-if="showCollectionSuggestions" class="suggest-list task-suggest-list">
                  <li v-if="collectionSuggestionLoading">
                    <span>搜索中...</span>
                  </li>
                  <li v-else-if="!collectionSuggestions.length">
                    <span>没有匹配结果</span>
                  </li>
                  <template v-else>
                    <li
                      v-for="item in collectionSuggestions"
                      :key="item.ts_code"
                      @mousedown.prevent="pickCollectionSymbol(item)"
                    >
                      <span>{{ item.ts_code }}</span>
                      <strong>{{ item.stock_name }}</strong>
                    </li>
                  </template>
                </ul>
              </div>
            </label>
            <div v-if="draft.target_code" class="task-stock-pill">
              <strong>{{ draft.target_code }}</strong>
              <span>{{ selectedCollectionTargetLabel }}</span>
            </div>
          </template>
          <template v-else>
            <div class="task-stock-pill">
              <strong>{{ currentCollectionTargetOption.label }}</strong>
              <span>{{ currentCollectionTargetOption.fixed_target_name || '无需选择具体标的，按接口定义执行整批采集。' }}</span>
            </div>
          </template>
        </div>

        <div v-else-if="draft.task_type === 'notification'" class="task-form-section">
          <div class="task-email-banner" :class="{ warn: !targetEmail }">
            <strong>当前通知邮箱：</strong>
            <span>{{ targetEmail || '未设置，请先到个人中心补充邮箱。' }}</span>
          </div>

          <div class="task-strategy-picker">
            <p class="muted">选择需要纳入每日通知的策略：</p>
            <div v-if="strategyOptions.length" class="task-strategy-checklist">
              <label v-for="strategy in strategyOptions" :key="strategy.id" class="task-strategy-option">
                <input v-model="draft.strategy_ids" type="checkbox" :value="strategy.id" />
                <span>{{ strategy.name }} / {{ strategy.target_name }}</span>
              </label>
            </div>
            <p v-else class="muted">当前账户还没有已保存策略，先去“策略回测”保存策略后再创建通知任务。</p>
          </div>
        </div>

        <div v-if="!readOnlyCollection" class="progress-hero-actions">
          <button class="btn primary" :disabled="saving || !canSave" @click="saveTask()">
            {{ saving ? '保存中...' : isCreating ? '创建任务' : '保存修改' }}
          </button>
          <button v-if="currentTask && !isCreating && !currentTask.manual_only" class="btn" :disabled="actionLoading" @click="toggleCurrentTask()">
            {{ currentTask.enabled ? '停用任务' : '启用任务' }}
          </button>
          <button v-if="currentTask && !isCreating" class="btn" :disabled="actionLoading" @click="runCurrentTask">
            {{ pendingRunKeys.has(currentTask.id) && !actionLoading ? '重试上次请求' : '立即执行' }}
          </button>
          <button v-if="currentTask && !isCreating" class="btn" :disabled="actionLoading" @click="removeCurrentTask()">
            删除任务
          </button>
        </div>

        <section v-if="currentTask && !isCreating" class="task-runs-panel">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>最近执行记录</h3>
              <p class="muted">每条记录显示原计划时间。目标日以创建记录时的参数为准。</p>
            </div>
            <button class="btn" type="button" :disabled="runsLoading" @click="loadRuns(currentTask.id)">刷新记录</button>
          </div>

          <p v-if="runsLoading" class="muted">执行记录加载中...</p>
          <div v-else-if="runs.length" class="timeline">
            <article v-for="run in runs" :key="run.id" class="timeline-item">
              <div class="timeline-date">{{ run.scheduled_for?.slice(0, 16).replace('T', ' ') || '-' }}</div>
              <div class="timeline-body">
                <h4>
                  #{{ run.id }} {{ triggerLabels[run.trigger_type] || run.trigger_type }} /
                  <span :class="{ 'run-attention': ['failed', 'review', 'missed'].includes(run.status) }">{{ formatRunStatus(run.status) }}</span>
                </h4>
                <p class="run-details">{{ runDetails(run) }}</p>
                <p v-if="run.mail_state || run.wechat_state" class="run-channels">
                  <span v-if="run.mail_state" :class="{ 'run-attention': run.mail_state === 'review' }">
                    邮件{{ mailLabels[run.mail_state] || run.mail_state }}
                  </span>
                  <span v-if="run.wechat_state" :class="{ 'run-attention': run.wechat_state === 'review' }">
                    微信小程序{{ wechatLabels[run.wechat_state] || run.wechat_state }}
                  </span>
                </p>
                <p v-if="run.summary || !run.error_message" class="muted">{{ run.summary || '暂无摘要信息' }}</p>
                <p v-if="run.error_message && run.error_message !== run.summary" class="run-attention">{{ run.error_message }}</p>
              </div>
            </article>
          </div>
          <p v-else class="muted">这条任务暂时还没有执行记录。</p>
        </section>
      </template>

      <template v-else>
        <div class="quant-stock-empty">
          <h3>任务详情</h3>
          <p class="muted">从左侧选择一条任务，或者先新建一条采集任务 / 通知任务。</p>
        </div>
      </template>
    </section>
  </section>
</template>

<style scoped>
.timeline-body {
  overflow-wrap: anywhere;
}
.run-details, .run-channels {
  font-size: 13px;
  margin: 6px 0;
  color: #475569;
}
.run-details:empty {
  display: none;
}
.run-channels {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.run-attention {
  color: #a23f10;
}
</style>
