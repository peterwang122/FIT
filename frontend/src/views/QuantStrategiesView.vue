<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  backtestQuantSequenceScan,
  deleteQuantStrategy,
  fetchQuantStrategies,
  fetchQuantStrategyEquityCurve,
  fetchQuantStrategyOptionTrades,
  fetchQuantStrategyTargetChart,
  previewQuantSequenceScan,
  sendQuantStrategy,
  updateQuantStrategy,
} from '../api/stocks'
import KlineChart from '../components/KlineChart.vue'
import StrategyEquityCurveChart from '../components/StrategyEquityCurveChart.vue'
import { useAuthStore } from '../stores/auth'
import type {
  QuantConflictMode,
  QuantEquityCurveResponse,
  QuantExecutionPriceMode,
  QuantOptionTrade,
  QuantOptionTradeResult,
  QuantPositionPair,
  QuantScanEvent,
  QuantScanBacktestSelection,
  QuantSequenceScanBacktestResponse,
  QuantSignalColor,
  QuantStrategyConfig,
  QuantStrategyPayload,
  QuantRiskComponent,
  QuantRiskStrategyPoint,
  QuantStrategyTargetChartResponse,
} from '../types/quant'
import type { UserSearchResult } from '../types/auth'

const strategies = ref<QuantStrategyConfig[]>([])
const selectedStrategyId = ref<number | null>(null)
const editingStrategy = ref<QuantStrategyConfig | null>(null)
const equityCurve = ref<QuantEquityCurveResponse | null>(null)
const optionTradeResult = ref<QuantOptionTradeResult | null>(null)
const sequenceScanBacktest = ref<QuantSequenceScanBacktestResponse | null>(null)
const sequenceScanResultId = ref('')
const sequenceScanSelection = ref<QuantScanBacktestSelection>({
  use_all_events: true,
  excluded_event_ids: [],
})
const sequenceScanPage = ref(1)
const sequenceScanPageSize = ref(100)
const selectedScanEventId = ref<string | null>(null)
const targetChart = ref<QuantStrategyTargetChartResponse | null>(null)
const targetChartLoading = ref(false)
const targetChartError = ref('')
const targetChartFocusDate = ref<string | null>(null)
let targetChartController: AbortController | null = null
let scanController: AbortController | null = null
const TARGET_CHART_CACHE_LIMIT = 12
const targetChartCache = new Map<string, QuantStrategyTargetChartResponse>()

const loading = ref(false)
const saving = ref(false)
const curveLoading = ref(false)
const optionTradeLoading = ref(false)
const optionTradeError = ref('')
const scanPageLoading = ref(false)
const curveRequested = ref(false)
const error = ref('')
const saveMessage = ref('')

const router = useRouter()
const authStore = useAuthStore()

const sendDialogOpen = ref(false)
const recipientKeyword = ref('')
const recipientLoading = ref(false)
const recipientOptions = ref<UserSearchResult[]>([])
const selectedRecipient = ref<UserSearchResult | null>(null)
const sendLoading = ref(false)
const showRecipientSuggestions = ref(false)
let recipientSearchTimer: number | null = null

const isRoot = computed(() => authStore.isRoot)
const scanEventBusy = computed(() => curveLoading.value || scanPageLoading.value)

const signalColorOptions: Array<{ value: QuantSignalColor; label: string }> = [
  { value: 'blue', label: '蓝色' },
  { value: 'red', label: '红色' },
]

const conflictModeOptions: Array<{ value: QuantConflictMode; label: string }> = [
  { value: 'sell_first', label: '紫色冲突优先卖出' },
  { value: 'buy_first', label: '紫色冲突优先买入' },
  { value: 'skip', label: '紫色冲突跳过' },
]

const executionModeOptions: Array<{ value: QuantExecutionPriceMode; label: string }> = [
  { value: 'next_open', label: '次日开盘价' },
  { value: 'next_close', label: '次日收盘价' },
  { value: 'next_best', label: '次日最优价' },
]

const priceBasisOptions: Array<{ value: 'open' | 'close'; label: string }> = [
  { value: 'open', label: '开盘价' },
  { value: 'close', label: '收盘价' },
]

const DEFAULT_SCAN_TRADE_CONFIG = {
  initial_capital: 1_000_000,
  buy_amount_per_event: 10_000,
  buy_offset_trading_days: 1,
  sell_offset_trading_days: 2,
  buy_price_basis: 'open' as const,
  sell_price_basis: 'open' as const,
  sell_trigger: null,
  board_filters: [],
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function isMarketScanStrategy(strategy: QuantStrategyConfig | null | undefined) {
  return strategy?.strategy_engine === 'sequence' && strategy.sequence_mode === 'market_scan'
}

function isRiskStrategy(strategy: QuantStrategyConfig | null | undefined) {
  return strategy?.strategy_engine === 'risk'
}

const riskStrategyMeta = {
  yellow_vulnerability: { label: '黄色脆弱期', color: 'amber', componentKey: 'yellow' },
  red_escalation: { label: '红色风险升级', color: 'red', componentKey: 'red' },
  global_shock: { label: '全球冲击', color: 'purple', componentKey: 'global' },
} as const

function hasScanSellTrigger(strategy: QuantStrategyConfig | null | undefined) {
  return Boolean(strategy?.scan_trade_config?.sell_trigger?.enabled)
}

function scanSellTriggerLabel(strategy: QuantStrategyConfig | null | undefined) {
  const trigger = strategy?.scan_trade_config?.sell_trigger
  if (!trigger?.enabled) return '未启用动态卖出条件'
  const operatorLabel = trigger.operator === 'gt' ? '高于' : '低于'
  const maPeriods = strategy?.indicator_params?.ma?.periods ?? [5, 10, 20, 60]
  const targetLabelMap: Record<string, string> = {
    'ma-1': `MA${maPeriods[0] ?? 5}`,
    'ma-2': `MA${maPeriods[1] ?? 10}`,
    'ma-3': `MA${maPeriods[2] ?? 20}`,
    'ma-4': `MA${maPeriods[3] ?? 60}`,
    'boll-upper': 'BOLL 上轨',
    'boll-middle': 'BOLL 中轨',
    'boll-lower': 'BOLL 下轨',
  }
  return `收盘价${operatorLabel}${targetLabelMap[trigger.target] ?? trigger.target}`
}

const sequenceSeriesLabelMap: Record<string, string> = {
  'market-breadth-up-pct': '涨跌家数百分比',
  'market-emotion': '市场情绪指标',
  'market-qvix': '市场QVIX均值',
  'market-basis-main': '主连期现差均值',
  'target-up-pct': '目标上涨幅度',
  'target-down-pct': '目标下跌幅度',
  'target-high-new-high': '最高价创历史新高',
  'target-close-new-high': '收盘价创历史新高',
}
const sequenceOperatorLabelMap: Record<string, string> = {
  gt: '大于',
  gte: '大于等于',
  lt: '小于',
  lte: '小于等于',
}

const boardFilterLabelMap: Record<string, string> = {
  main: '主板',
  chinext: '创业板',
  star: '科创板',
  bse: '北交所',
}

function sequenceBuyRuleSummary(strategy: QuantStrategyConfig | null | undefined) {
  const groups = strategy?.buy_sequence_groups ?? []
  if (!groups.length) return '未配置买入条件'
  const maPeriods = strategy?.indicator_params?.ma?.periods ?? [5, 10, 20, 60]
  return groups
    .map((group) =>
      (group.conditions ?? [])
        .map((condition) => {
          if (condition.series_key === 'target-high-new-high') return '当日最高价创历史新高'
          if (condition.series_key === 'target-close-new-high') return '当日收盘价创历史新高'
          const maBiasMatch = /^target-ma-bias-(\d)$/.exec(condition.series_key)
          const seriesLabel = maBiasMatch
            ? `收盘价相对 MA${maPeriods[Number(maBiasMatch[1]) - 1] ?? condition.series_key} 乖离`
            : sequenceSeriesLabelMap[condition.series_key] ?? condition.series_key
          const operatorLabel = sequenceOperatorLabelMap[condition.operator] ?? condition.operator
          const unitLabel = condition.series_key.startsWith('target-ma-bias-') ? '%' : ''
          return `${seriesLabel}${operatorLabel}${condition.threshold}${unitLabel}`
        })
        .join(' 且 '),
    )
    .filter(Boolean)
    .join('；或 ')
}

function scanBoardFilterSummary(strategy: QuantStrategyConfig | null | undefined) {
  const filters = strategy?.scan_trade_config?.board_filters ?? []
  if (!filters.length) return '全部板块'
  return filters.map((item) => boardFilterLabelMap[item] ?? item).join('、')
}

function strategyTypeLabel(strategyType: QuantStrategyConfig['strategy_type']) {
  if (strategyType === 'index') return '指数策略'
  if (strategyType === 'etf') return 'ETF 策略'
  return '股票策略'
}

function strategyEngineLabel(strategy: QuantStrategyConfig) {
  if (strategy.strategy_engine === 'risk') return '风险状态策略'
  if (strategy.strategy_engine !== 'sequence') return '单日策略'
  return strategy.sequence_mode === 'market_scan' ? '条件策略 / 扫描模式' : '条件策略 / 单标的'
}

function analysisPathForStrategy(strategy: QuantStrategyConfig) {
  if (strategy.strategy_engine === 'risk') return '/quant/strategies'
  if (strategy.strategy_engine === 'sequence') return '/quant/sequence'
  return strategy.strategy_type === 'index' ? '/quant/index' : '/quant/stock'
}

function analysisButtonLabel(strategy: QuantStrategyConfig) {
  if (strategy.strategy_engine === 'risk') return '风险状态'
  if (strategy.strategy_engine === 'sequence') return '加载到条件策略'
  return strategy.strategy_type === 'index' ? '加载到指数分析' : '加载到股票分析'
}

function formatPositionPct(value: number) {
  return `${(value * 100).toFixed(0)}%`
}

function formatPositionPair(pair: QuantPositionPair) {
  return `买入 ${formatPositionPct(pair.buy_position_pct)} / 卖出 ${formatPositionPct(pair.sell_position_pct)}`
}

function formatPositionPairWithReturn(pair: QuantPositionPair) {
  const base = formatPositionPair(pair)
  if (pair.cumulative_return_pct === null || pair.cumulative_return_pct === undefined || Number.isNaN(pair.cumulative_return_pct)) {
    return base
  }
  return `${base} / 总收益 ${pair.cumulative_return_pct.toFixed(2)}%`
}

function formatRecipientDisplay(option: UserSearchResult) {
  return `${option.nickname || option.username} / ${option.phone || option.username}`
}

function cloneStrategy(strategy: QuantStrategyConfig): QuantStrategyConfig {
  return {
    ...strategy,
    notes: strategy.notes ?? '',
    indicator_params: cloneJson(strategy.indicator_params),
    buy_sequence_groups: cloneJson(strategy.buy_sequence_groups ?? []),
    sell_sequence_groups: cloneJson(strategy.sell_sequence_groups ?? []),
    scan_trade_config: {
      ...DEFAULT_SCAN_TRADE_CONFIG,
      ...cloneJson(strategy.scan_trade_config ?? {}),
    },
    research_option_template: strategy.research_option_template
      ? cloneJson(strategy.research_option_template)
      : null,
    blue_filter_groups: cloneJson(strategy.blue_filter_groups ?? []),
    red_filter_groups: cloneJson(strategy.red_filter_groups ?? []),
    blue_filters: cloneJson(strategy.blue_filters),
    red_filters: cloneJson(strategy.red_filters),
    blue_boll_filter: cloneJson(strategy.blue_boll_filter),
    red_boll_filter: cloneJson(strategy.red_boll_filter),
  }
}

function toPayload(strategy: QuantStrategyConfig): QuantStrategyPayload {
  return {
    name: strategy.name,
    notes: strategy.notes ?? '',
    strategy_engine: strategy.strategy_engine,
    sequence_mode: strategy.sequence_mode,
    strategy_type: strategy.strategy_type,
    target_market: strategy.target_market,
    target_code: strategy.target_code,
    target_name: strategy.target_name,
    indicator_params: strategy.indicator_params,
    buy_sequence_groups: strategy.buy_sequence_groups,
    sell_sequence_groups: strategy.sell_sequence_groups,
    scan_trade_config: strategy.scan_trade_config,
    research_option_template: strategy.research_option_template,
    blue_filter_groups: strategy.blue_filter_groups,
    red_filter_groups: strategy.red_filter_groups,
    blue_filters: strategy.blue_filters,
    red_filters: strategy.red_filters,
    blue_boll_filter: strategy.blue_boll_filter,
    red_boll_filter: strategy.red_boll_filter,
    signal_buy_color: strategy.signal_buy_color,
    signal_sell_color: strategy.signal_sell_color,
    purple_conflict_mode: strategy.purple_conflict_mode,
    start_date: strategy.start_date || null,
    scan_start_date: strategy.scan_start_date || null,
    scan_end_date: strategy.scan_end_date || null,
    buy_position_pct: strategy.buy_position_pct,
    sell_position_pct: strategy.sell_position_pct,
    execution_price_mode: strategy.execution_price_mode,
  }
}

function buildScanPreviewPayload(strategy: QuantStrategyConfig) {
  return {
    strategy_type: strategy.strategy_type,
    indicator_params: strategy.indicator_params,
    buy_sequence_groups: strategy.buy_sequence_groups,
    scan_trade_config: {
      ...DEFAULT_SCAN_TRADE_CONFIG,
      ...(strategy.scan_trade_config ?? {}),
    },
    scan_start_date: strategy.scan_start_date || '',
    scan_end_date: strategy.scan_end_date || '',
  }
}

function resetSequenceScanState() {
  scanController?.abort()
  scanController = null
  scanPageLoading.value = false
  curveLoading.value = false
  sequenceScanResultId.value = ''
  sequenceScanSelection.value = { use_all_events: true, excluded_event_ids: [] }
  sequenceScanPage.value = 1
  sequenceScanBacktest.value = null
  selectedScanEventId.value = null
  targetChartFocusDate.value = null
  if (editingStrategy.value && isMarketScanStrategy(editingStrategy.value)) {
    resetTargetChartState()
  }
}

function resetTargetChartState() {
  targetChartController?.abort()
  targetChartController = null
  targetChart.value = null
  targetChartLoading.value = false
  targetChartError.value = ''
}

function isCanceledRequest(cause: unknown) {
  const name = (cause as { name?: string; code?: string } | null)?.name
  const code = (cause as { name?: string; code?: string } | null)?.code
  return name === 'CanceledError' || name === 'AbortError' || code === 'ERR_CANCELED'
}

function backtestError(cause: unknown, fallback: string) {
  const detail = (cause as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  if (detail === 'scan result not found') return '扫描结果已过期，请重新扫描后再回测。'
  if (typeof detail === 'string' && detail.trim()) return detail
  return cause instanceof Error ? cause.message : fallback
}

function targetChartCacheKey(strategy: QuantStrategyConfig, event: QuantScanEvent | null) {
  if (!event) return `strategy:${strategy.id}`
  return `scan:${strategy.id}:${sequenceScanResultId.value}:${event.target_code}`
}

function readTargetChartCache(key: string) {
  const cached = targetChartCache.get(key)
  if (!cached) return null
  targetChartCache.delete(key)
  targetChartCache.set(key, cached)
  return cached
}

function writeTargetChartCache(key: string, value: QuantStrategyTargetChartResponse) {
  targetChartCache.delete(key)
  targetChartCache.set(key, value)
  while (targetChartCache.size > TARGET_CHART_CACHE_LIMIT) {
    const oldestKey = targetChartCache.keys().next().value
    if (typeof oldestKey !== 'string') break
    targetChartCache.delete(oldestKey)
  }
}

function clearStrategyTargetChartCache(strategyId: number) {
  const fixedKey = `strategy:${strategyId}`
  const scanPrefix = `scan:${strategyId}:`
  for (const key of targetChartCache.keys()) {
    if (key === fixedKey || key.startsWith(scanPrefix)) targetChartCache.delete(key)
  }
}

async function loadTargetChart(strategy: QuantStrategyConfig, event: QuantScanEvent | null = null) {
  targetChartController?.abort()
  targetChartController = null
  const cacheKey = targetChartCacheKey(strategy, event)
  const cached = readTargetChartCache(cacheKey)
  if (cached) {
    targetChart.value = cached
    targetChartLoading.value = false
    targetChartError.value = ''
    if (event) targetChartFocusDate.value = event.signal_date
    return
  }

  const controller = new AbortController()
  targetChartController = controller
  targetChartLoading.value = true
  targetChart.value = null
  targetChartError.value = ''
  if (event) targetChartFocusDate.value = event.signal_date

  try {
    const response = await fetchQuantStrategyTargetChart(strategy.id, {
      scanResultId: event ? sequenceScanResultId.value : undefined,
      targetCode: event?.target_code,
      signal: controller.signal,
    })
    if (targetChartController !== controller || selectedStrategyId.value !== strategy.id) return
    writeTargetChartCache(cacheKey, response)
    targetChart.value = response
  } catch (cause) {
    if (!isCanceledRequest(cause) && targetChartController === controller) {
      targetChart.value = null
      targetChartError.value = backtestError(cause, '标的 K 线加载失败')
    }
  } finally {
    if (targetChartController === controller) {
      targetChartController = null
      targetChartLoading.value = false
    }
  }
}

function selectScanEventForChart(event: QuantScanEvent) {
  if (!editingStrategy.value || !isMarketScanStrategy(editingStrategy.value)) return
  selectedScanEventId.value = event.event_id
  targetChartFocusDate.value = event.signal_date
  if (targetChart.value?.target_code === event.target_code) return
  void loadTargetChart(editingStrategy.value, event)
}

function syncScanTargetChart(strategy: QuantStrategyConfig, events: QuantScanEvent[]) {
  const event =
    events.find((item) => item.event_id === selectedScanEventId.value)
    ?? events[0]
    ?? null
  if (!event) {
    selectedScanEventId.value = null
    targetChartFocusDate.value = null
    resetTargetChartState()
    return
  }
  selectScanEventForChart(event)
}

async function loadStrategies(preferredId?: number | null) {
  loading.value = true
  error.value = ''
  try {
    strategies.value = (await fetchQuantStrategies()).filter((item) => item.strategy_engine !== 'risk')
    const nextId = preferredId ?? selectedStrategyId.value ?? strategies.value[0]?.id ?? null
    if (nextId && strategies.value.some((item) => item.id === nextId)) {
      selectStrategy(nextId)
    } else {
      selectedStrategyId.value = null
      editingStrategy.value = null
      equityCurve.value = null
      optionTradeResult.value = null
      resetSequenceScanState()
      curveRequested.value = false
    }
  } catch (loadError) {
    error.value = loadError instanceof Error ? loadError.message : '策略加载失败'
  } finally {
    loading.value = false
  }
}

async function loadEquityCurve(strategy: QuantStrategyConfig) {
  const current = editingStrategy.value
  if (current?.id !== strategy.id) return
  curveLoading.value = true
  error.value = ''
  optionTradeError.value = ''
  optionTradeResult.value = null
  optionTradeLoading.value = false
  if (strategy.research_option_template) {
    equityCurve.value = null
    optionTradeLoading.value = true
    try {
      const result = await fetchQuantStrategyOptionTrades(strategy.id)
      if (current === editingStrategy.value) optionTradeResult.value = result
    } catch (loadError) {
      if (current === editingStrategy.value) optionTradeError.value = backtestError(loadError, '期权回测加载失败')
    } finally {
      if (current === editingStrategy.value) {
        optionTradeLoading.value = false
        curveLoading.value = false
      }
    }
    return
  }
  try {
    const result = await fetchQuantStrategyEquityCurve(strategy.id)
    if (current === editingStrategy.value) equityCurve.value = result
  } catch (loadError) {
    if (current !== editingStrategy.value) return
    error.value = backtestError(loadError, '收益曲线加载失败')
    equityCurve.value = null
  } finally {
    if (current === editingStrategy.value) curveLoading.value = false
  }
}

async function loadSequenceScanBacktest(
  strategy: QuantStrategyConfig,
  page = sequenceScanPage.value,
  resetScanResult = false,
  loadingMode: 'curve' | 'page' = 'curve',
) {
  if (strategy.id !== selectedStrategyId.value) return
  scanController?.abort()
  const controller = new AbortController()
  scanController = controller
  const { signal } = controller
  scanPageLoading.value = loadingMode === 'page' && Boolean(sequenceScanBacktest.value)
  curveLoading.value = !scanPageLoading.value
  error.value = ''
  try {
    if (resetScanResult || !sequenceScanResultId.value) {
      // Rescanning corrected prices can return the same parameter-based ID.
      clearStrategyTargetChartCache(strategy.id)
      resetTargetChartState()
      const preview = await previewQuantSequenceScan(buildScanPreviewPayload(strategy), { signal })
      if (signal.aborted) return
      sequenceScanResultId.value = preview.scan_result_id
      sequenceScanPage.value = preview.page
      sequenceScanPageSize.value = preview.page_size
    }
    const response = await backtestQuantSequenceScan({
      scan_result_id: sequenceScanResultId.value,
      scan_trade_config: {
        ...DEFAULT_SCAN_TRADE_CONFIG,
        ...(strategy.scan_trade_config ?? {}),
      },
      selection: sequenceScanSelection.value,
      page,
      page_size: sequenceScanPageSize.value,
    }, { signal })
    if (signal.aborted) return
    sequenceScanBacktest.value = response
    sequenceScanPage.value = response.page
    sequenceScanPageSize.value = response.page_size
    syncScanTargetChart(strategy, response.matched_events)
  } catch (loadError) {
    if (signal.aborted) return
    error.value = backtestError(loadError, '扫描回测加载失败')
    // Never present an older selection's curve after a rejected valuation.
    resetSequenceScanState()
  } finally {
    if (scanController === controller) {
      scanController = null
      scanPageLoading.value = false
      curveLoading.value = false
    }
  }
}

function selectStrategy(strategyId: number) {
  const target = strategies.value.find((item) => item.id === strategyId)
  if (!target) return
  selectedStrategyId.value = strategyId
  editingStrategy.value = cloneStrategy(target)
  resetTargetChartState()
  targetChartFocusDate.value = null
  equityCurve.value = null
  optionTradeResult.value = null
  optionTradeError.value = ''
  optionTradeLoading.value = false
  resetSequenceScanState()
  curveRequested.value = false
  curveLoading.value = false
  scanPageLoading.value = false
  saveMessage.value = ''
  error.value = ''
  if (!isMarketScanStrategy(target)) {
    void loadTargetChart(target)
  }
}

async function persistStrategy(showSavedMessage = true) {
  const current = editingStrategy.value
  if (!current || saving.value) return null
  saving.value = true
  error.value = ''
  if (showSavedMessage) saveMessage.value = ''
  try {
    const updated = await updateQuantStrategy(current.id, toPayload(current))
    clearStrategyTargetChartCache(updated.id)
    strategies.value = strategies.value.map(item => item.id === updated.id ? updated : item)
    if (current !== editingStrategy.value) return null
    selectStrategy(updated.id)
    if (showSavedMessage) {
      saveMessage.value = `已更新策略：${updated.name}`
    }
    return updated
  } catch (saveError) {
    if (current === editingStrategy.value) error.value = backtestError(saveError, '策略保存失败')
    return null
  } finally {
    saving.value = false
  }
}

async function saveStrategy() {
  await persistStrategy(true)
}

async function confirmAndLoadCurve() {
  if (!editingStrategy.value) return
  saveMessage.value = ''
  const updated = await persistStrategy(false)
  if (!updated) return
  curveRequested.value = true
  equityCurve.value = null
  resetSequenceScanState()
  if (isMarketScanStrategy(updated)) {
    if (!updated.scan_start_date || !updated.scan_end_date) {
      error.value = '全市场扫描策略必须先设置扫描开始日期和结束日期'
      curveRequested.value = false
      return
    }
    await loadSequenceScanBacktest(updated, 1, true)
    return
  }
  await loadEquityCurve(updated)
}

async function toggleSequenceScanEvent(eventId: string, checked: boolean) {
  if (!editingStrategy.value || !sequenceScanBacktest.value || !isMarketScanStrategy(editingStrategy.value)) return
  const excluded = new Set(sequenceScanSelection.value.excluded_event_ids)
  if (checked) excluded.delete(eventId)
  else excluded.add(eventId)
  sequenceScanSelection.value = {
    use_all_events: true,
    excluded_event_ids: [...excluded],
  }
  await loadSequenceScanBacktest(editingStrategy.value, sequenceScanPage.value, false, 'curve')
}

async function changeSequenceScanPage(page: number) {
  if (!editingStrategy.value || !isMarketScanStrategy(editingStrategy.value)) return
  if (page < 1 || page > sequenceScanTotalPages.value) return
  await loadSequenceScanBacktest(editingStrategy.value, page, false, 'page')
}

async function removeStrategy() {
  if (!editingStrategy.value) return
  error.value = ''
  saveMessage.value = ''
  try {
    const deletingId = editingStrategy.value.id
    await deleteQuantStrategy(deletingId)
    clearStrategyTargetChartCache(deletingId)
    const nextId = strategies.value.find((item) => item.id !== deletingId)?.id ?? null
    await loadStrategies(nextId)
    curveRequested.value = false
    saveMessage.value = '策略已删除'
  } catch (deleteError) {
    error.value = deleteError instanceof Error ? deleteError.message : '策略删除失败'
  }
}

function loadStrategyToAnalysis() {
  if (!editingStrategy.value) return
  void router.push({
    path: analysisPathForStrategy(editingStrategy.value),
    query: {
      strategyId: String(editingStrategy.value.id),
      loadAt: String(Date.now()),
    },
  })
}

function resetSendDialog() {
  if (recipientSearchTimer !== null) {
    window.clearTimeout(recipientSearchTimer)
    recipientSearchTimer = null
  }
  sendDialogOpen.value = false
  recipientKeyword.value = ''
  recipientOptions.value = []
  selectedRecipient.value = null
  recipientLoading.value = false
  sendLoading.value = false
  showRecipientSuggestions.value = false
}

function openSendDialog() {
  if (!editingStrategy.value) return
  resetSendDialog()
  sendDialogOpen.value = true
}

async function loadRecipients(keyword: string) {
  if (!isRoot.value) return
  const trimmedKeyword = keyword.trim()
  if (!trimmedKeyword) {
    recipientOptions.value = []
    recipientLoading.value = false
    showRecipientSuggestions.value = false
    return
  }
  recipientLoading.value = true
  try {
    recipientOptions.value = await authStore.searchUsers(trimmedKeyword)
    showRecipientSuggestions.value = recipientOptions.value.length > 0
  } catch (searchError) {
    error.value = searchError instanceof Error ? searchError.message : '用户搜索失败'
    recipientOptions.value = []
    showRecipientSuggestions.value = false
  } finally {
    recipientLoading.value = false
  }
}

function scheduleRecipientSearch(keyword: string) {
  if (recipientSearchTimer !== null) {
    window.clearTimeout(recipientSearchTimer)
  }
  recipientSearchTimer = window.setTimeout(() => {
    recipientSearchTimer = null
    void loadRecipients(keyword)
  }, 280)
}

function handleRecipientInput(event: Event) {
  const value = (event.target as HTMLInputElement).value
  recipientKeyword.value = value
  selectedRecipient.value = null
  showRecipientSuggestions.value = value.trim().length > 0
  if (!value.trim()) {
    if (recipientSearchTimer !== null) {
      window.clearTimeout(recipientSearchTimer)
      recipientSearchTimer = null
    }
    recipientOptions.value = []
    recipientLoading.value = false
    return
  }
  scheduleRecipientSearch(value)
}

async function handleRecipientSearch() {
  selectedRecipient.value = null
  showRecipientSuggestions.value = recipientKeyword.value.trim().length > 0
  await loadRecipients(recipientKeyword.value)
}

function handleRecipientBlur() {
  window.setTimeout(() => {
    showRecipientSuggestions.value = false
  }, 120)
}

function pickRecipientOption(option: UserSearchResult) {
  selectedRecipient.value = option
  recipientKeyword.value = formatRecipientDisplay(option)
  recipientOptions.value = []
  recipientLoading.value = false
  showRecipientSuggestions.value = false
}

async function confirmSendStrategy() {
  if (!editingStrategy.value || !selectedRecipient.value) return
  sendLoading.value = true
  error.value = ''
  saveMessage.value = ''
  try {
    await sendQuantStrategy(editingStrategy.value.id, selectedRecipient.value.username)
    saveMessage.value = `策略已发送给 ${selectedRecipient.value.nickname || selectedRecipient.value.username}`
    resetSendDialog()
  } catch (sendError) {
    error.value = sendError instanceof Error ? sendError.message : '策略发送失败'
  } finally {
    sendLoading.value = false
  }
}

function formatMoney(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `¥${value.toFixed(2)}`
}

function formatQuantity(value: number | null | undefined, targetType?: QuantScanEvent['target_type']) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${value}${targetType === 'etf' ? '份' : '股'}`
}

function formatPrice(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return value.toFixed(2)
}

function formatOptionPrice(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return Math.abs(value) < 10 ? value.toFixed(4) : value.toFixed(2)
}

function formatSignedPercent(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
}

function formatSignedMoney(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${value >= 0 ? '+' : '-'}¥${Math.abs(value).toFixed(2)}`
}

function optionExchangeLabel(value: QuantOptionTrade['exchange']) {
  if (value === 'SSE') return '上交所'
  if (value === 'SZSE') return '深交所'
  return '中金所'
}

function optionTypeLabel(value: QuantOptionTrade['option_type']) {
  return value === 'PUT' ? '认沽' : '认购'
}

function optionTradeStatus(trade: QuantOptionTrade) {
  if (trade.status === 'completed') return { label: '已完成', tone: 'success' }
  if (trade.status === 'pending') return { label: '持有期未结束', tone: 'info' }
  if (trade.status === 'not_listed') return { label: '期权未上市', tone: 'muted' }
  if (trade.status === 'direction_mismatch') return { label: '方向不符', tone: 'muted' }
  return { label: '不可计算', tone: 'warning' }
}

function optionTradeProfitTone(trade: QuantOptionTrade) {
  if (trade.return_pct === null || trade.return_pct === undefined) return ''
  return trade.return_pct >= 0 ? 'is-profit' : 'is-loss'
}

function formatSellPlanSub(event: QuantScanEvent, strategy: QuantStrategyConfig) {
  const priceText = formatPrice(event.sell_price)
  if (event.sell_reason === 'trigger') {
    return `${priceText} / 命中后次日${strategy.scan_trade_config.sell_price_basis === 'open' ? '开盘价' : '收盘价'}`
  }
  if (event.sell_reason === 'fallback_end') {
    return `${priceText} / 未命中，结束日收盘价`
  }
  return `${priceText} / ${strategy.scan_trade_config.sell_price_basis === 'open' ? '开盘价' : '收盘价'}`
}

function formatSellReasonLabel(event: QuantScanEvent) {
  if (event.sell_reason === 'trigger') return event.sell_trigger_date ? `卖出条件命中：${event.sell_trigger_date}` : '卖出条件命中'
  if (event.sell_reason === 'fallback_end') return '未命中卖出条件'
  return '固定偏移卖出'
}

function formatBoardLabel(event: QuantScanEvent) {
  if (event.target_type === 'etf') return 'ETF'
  return event.board || '-'
}

function formatLotRuleLabel(event: QuantScanEvent) {
  if (event.target_type === 'etf') return '最少 100 份，按 100 份递增'
  const board = String(event.board || '')
  if (board.includes('科创板')) return '最少 200 股，200 股以上按 1 股递增'
  if (board.includes('北交所') || board.includes('北证')) return '最少 100 股，100 股以上按 1 股递增'
  if (board.includes('主板')) return '最少 100 股，按 100 股递增'
  if (board.includes('创业板')) return '最少 100 股，按 100 股递增'
  return event.lot_rule || '-'
}

function formatPlannedOrderRule(event: QuantScanEvent) {
  const rule = formatLotRuleLabel(event)
  if (rule === '-') return formatBoardLabel(event)
  return `${formatBoardLabel(event)}：${rule}`
}

function formatDisabledReason(event: QuantScanEvent) {
  if (event.tradable) return '-'
  if (event.disabled_reason) return event.disabled_reason
  if (!event.buy_date) return '买入执行日超出行情范围'
  if (!event.sell_date) return '卖出执行日超出行情范围'
  if (event.target_type === 'stock' && !event.board) return '无法根据 board 判断最小交易单位'
  if ((event.buy_price ?? 0) <= 0 || (event.sell_price ?? 0) <= 0) return '买卖执行价格无效'
  if (!event.planned_quantity || !event.planned_buy_amount) return '无法生成合法下单数量'
  return event.disabled_reason || '不可回测'
}

function formatSkipReason(reason: string | null | undefined) {
  if (!reason) return '-'
  if (reason === 'insufficient_cash') return '资金不足，未开仓'
  if (reason === 'invalid_trade_plan') return '交易计划无效'
  if (reason === 'duplicate_open_position') return '同标的仍在持仓中，未重复买入'
  return reason
}

function scanEventStatus(event: QuantScanEvent) {
  if (!event.tradable) return { label: '不可回测', tone: 'muted', detail: formatDisabledReason(event) }
  if (!event.selected) return { label: '未选中', tone: 'muted', detail: '本次回测未纳入该事件' }
  if (event.executed) {
    return {
      label: '已执行',
      tone: 'success',
      detail: `单笔收益 ${event.return_pct?.toFixed(2) ?? '0.00'}% / 盈亏 ${formatMoney(event.pnl_amount)}`,
    }
  }
  if (event.skip_reason) return { label: '已跳过', tone: 'warning', detail: formatSkipReason(event.skip_reason) }
  return { label: '待执行', tone: 'info', detail: '等待本次回测撮合' }
}

const curvePoints = computed(() => {
  if (sequenceScanBacktest.value) return sequenceScanBacktest.value.points
  if (optionTradeResult.value) return optionTradeResult.value.points
  return equityCurve.value?.points ?? []
})

const curveDisplayMode = computed(() =>
  optionTradeResult.value || (editingStrategy.value && isMarketScanStrategy(editingStrategy.value) && sequenceScanBacktest.value)
    ? 'capital'
    : 'nav',
)

const curveInitialCapital = computed(() => {
  if (optionTradeResult.value) return optionTradeResult.value.initial_capital
  const optionCapital = Number(editingStrategy.value?.research_option_template?.initial_capital)
  if (Number.isFinite(optionCapital) && optionCapital > 0) return optionCapital
  const value = Number(editingStrategy.value?.scan_trade_config?.initial_capital)
  return Number.isFinite(value) && value > 0 ? value : 1
})

const activeBacktestMetrics = computed(() => {
  if (optionTradeResult.value) return optionTradeResult.value
  if (sequenceScanBacktest.value) return sequenceScanBacktest.value
  return equityCurve.value
})

const scanEvents = computed<QuantScanEvent[]>(() => sequenceScanBacktest.value?.matched_events ?? [])
const targetChartHighlightSummary = computed(() => ({
  blue: targetChart.value?.highlight_bands.filter((item) => item.color === 'blue').length ?? 0,
  red: targetChart.value?.highlight_bands.filter((item) => item.color === 'red').length ?? 0,
  purple: targetChart.value?.highlight_bands.filter((item) => item.color === 'purple').length ?? 0,
}))
const activeRiskMeta = computed(() => {
  const key = editingStrategy.value?.indicator_params?.risk_strategy?.key
  return key ? riskStrategyMeta[key] ?? null : null
})
const latestRiskPoint = computed<QuantRiskStrategyPoint | null>(() => {
  const points = targetChart.value?.risk_strategy_points ?? []
  return points.length ? points[points.length - 1] : null
})
const activeRiskState = computed<boolean | null>(() => {
  const key = editingStrategy.value?.indicator_params?.risk_strategy?.key
  const point = latestRiskPoint.value
  if (!key || !point) return null
  if (key === 'yellow_vulnerability') return point.yellow_vulnerability
  if (key === 'red_escalation') return point.red_escalation
  return point.global_shock
})
const activeRiskScore = computed<number | null>(() => {
  const key = editingStrategy.value?.indicator_params?.risk_strategy?.key
  const point = latestRiskPoint.value
  if (!key || !point) return null
  if (key === 'yellow_vulnerability') return point.yellow_score
  if (key === 'red_escalation') return point.red_score
  return point.global_score
})
const activeRiskComponentPayload = computed<Record<string, unknown>>(() => {
  const meta = activeRiskMeta.value
  const value = meta ? latestRiskPoint.value?.components?.[meta.componentKey] : null
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
})

function collectRiskComponents(value: unknown, output: QuantRiskComponent[] = []): QuantRiskComponent[] {
  if (Array.isArray(value)) {
    for (const item of value) collectRiskComponents(item, output)
    return output
  }
  if (!value || typeof value !== 'object') return output
  const record = value as Record<string, unknown>
  if (typeof record.label === 'string') output.push(record as QuantRiskComponent)
  for (const [key, child] of Object.entries(record)) {
    if (key !== 'label') collectRiskComponents(child, output)
  }
  return output
}

const activeRiskComponents = computed(() => collectRiskComponents(activeRiskComponentPayload.value))
const activeRiskModeLabel = computed(() => ({
  broad_risk_off: '全面避险',
  tech_deleveraging: '科技去杠杆',
  'broad_risk_off+tech_deleveraging': '全面避险 + 科技去杠杆',
}[latestRiskPoint.value?.global_mode ?? ''] ?? latestRiskPoint.value?.global_mode ?? '-'))

function formatRiskValue(value: unknown, unit = '') {
  const numberValue = Number(value)
  if (!Number.isFinite(numberValue)) return '-'
  if (unit === '元') return `${(numberValue / 100_000_000).toFixed(2)}亿元`
  return `${Math.abs(numberValue) >= 1000 ? numberValue.toFixed(0) : numberValue.toFixed(2)}${unit}`
}

function formatRiskThreshold(component: QuantRiskComponent) {
  const isLowDirection = component.direction === 'low'
    || (component.direction === undefined && Number(component.absolute_threshold) < 0)
  const direction = isLowDirection ? '≤' : '≥'
  const absolute = formatRiskValue(component.absolute_threshold, component.unit ?? '')
  const percentile = component.percentile_threshold === null || component.percentile_threshold === undefined
    ? ''
    : ` 且分位${direction}${Number(component.percentile_threshold).toFixed(0)}%`
  return `${direction}${absolute}${percentile}`
}
const optionTrades = computed<QuantOptionTrade[]>(() => optionTradeResult.value?.trades ?? [])
const sequenceScanTotalPages = computed(() => {
  const total = sequenceScanBacktest.value?.total_event_count ?? 0
  const size = sequenceScanBacktest.value?.page_size ?? sequenceScanPageSize.value
  if (!total || !size) return 1
  return Math.max(1, Math.ceil(total / size))
})

onMounted(async () => {
  await authStore.ensureInitialized()
  await loadStrategies()
})

onUnmounted(() => {
  scanController?.abort()
  targetChartController?.abort()
  targetChartController = null
  if (recipientSearchTimer !== null) {
    window.clearTimeout(recipientSearchTimer)
    recipientSearchTimer = null
  }
})
</script>

<template>
  <p v-if="error" class="banner-error">{{ error }}</p>

  <div class="progress-grid quant-strategy-grid">
    <section class="card progress-card">
      <div class="progress-section-head">
        <div class="progress-section-copy">
          <h3>已保存策略</h3>
          <p class="muted">这里会按当前账号加载自己的策略，扫描模式会在策略回测页里重新执行全市场扫描。</p>
        </div>
      </div>

      <p v-if="loading" class="muted">策略列表加载中...</p>
      <div v-else-if="strategies.length" class="timeline quant-strategy-list">
        <button
          v-for="item in strategies"
          :key="item.id"
          type="button"
          class="sidebar-link quant-strategy-item"
          :class="{ active: selectedStrategyId === item.id }"
          @click="selectStrategy(item.id)"
        >
          <strong>{{ item.name }}</strong>
          <span>{{ strategyEngineLabel(item) }} / {{ strategyTypeLabel(item.strategy_type) }}</span>
          <span>{{ item.target_name }}</span>
        </button>
      </div>
      <p v-else class="muted">当前还没有已保存策略，请先去指数、股票或条件策略页面保存一条策略。</p>
    </section>

    <section class="card progress-card progress-card-wide">
      <template v-if="editingStrategy">
        <div class="progress-section-head">
          <div class="progress-section-copy">
            <h3>{{ editingStrategy.name }}</h3>
            <p class="muted">{{ strategyEngineLabel(editingStrategy) }} / {{ strategyTypeLabel(editingStrategy.strategy_type) }} / {{ editingStrategy.target_name }}</p>
          </div>
        </div>

        <div class="quant-strategy-form">
          <label class="quant-field">
            <span class="quant-field-label">策略名称</span>
            <input v-model="editingStrategy.name" class="input" />
          </label>
          <label class="quant-field quant-field-full">
            <span class="quant-field-label">策略备注</span>
            <textarea v-model="editingStrategy.notes" class="input progress-textarea progress-textarea-compact" />
          </label>
          <label v-if="editingStrategy.strategy_engine === 'snapshot' && !editingStrategy.research_option_template" class="quant-field">
            <span class="quant-field-label">买入信号颜色</span>
            <select v-model="editingStrategy.signal_buy_color" class="input">
              <option v-for="option in signalColorOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <label v-if="editingStrategy.strategy_engine === 'snapshot' && !editingStrategy.research_option_template" class="quant-field">
            <span class="quant-field-label">卖出信号颜色</span>
            <select v-model="editingStrategy.signal_sell_color" class="input">
              <option v-for="option in signalColorOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <label v-if="editingStrategy.strategy_engine === 'snapshot' && !editingStrategy.research_option_template" class="quant-field">
            <span class="quant-field-label">紫色冲突处理</span>
            <select v-model="editingStrategy.purple_conflict_mode" class="input">
              <option v-for="option in conflictModeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <template v-if="isRiskStrategy(editingStrategy)">
            <div class="quant-scan-backtest-note quant-field-full quant-risk-strategy-note">
              <strong>风险状态策略不产生买卖交易</strong>
              <p class="muted">状态按每个交易日的完整条件即时判断；条件不满足时当日立即解除，不设置延迟退出。</p>
              <p class="muted">命中日只用于风险管理提示，不生成仓位、交易和收益曲线。</p>
            </div>
          </template>
          <template v-else-if="isMarketScanStrategy(editingStrategy)">
            <div class="quant-scan-backtest-note quant-field-full">
              <strong>扫描模式组合回测参数</strong>
              <p class="muted">以下参数只影响扫描模式策略的组合回测，不影响扫描命中事件本身。</p>
              <p class="muted">买入条件：{{ sequenceBuyRuleSummary(editingStrategy) }}</p>
              <p class="muted">扫描板块：{{ scanBoardFilterSummary(editingStrategy) }}</p>
              <p class="muted">卖出条件：{{ scanSellTriggerLabel(editingStrategy) }}</p>
            </div>
            <label class="quant-field">
              <span class="quant-field-label">扫描开始日期</span>
              <input v-model="editingStrategy.scan_start_date" class="input" type="date" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">扫描结束日期</span>
              <input v-model="editingStrategy.scan_end_date" class="input" type="date" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">初始资金</span>
              <input v-model.number="editingStrategy.scan_trade_config.initial_capital" class="input" type="number" min="1000" step="1000" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">单事件目标买入金额</span>
              <input v-model.number="editingStrategy.scan_trade_config.buy_amount_per_event" class="input" type="number" min="1000" step="1000" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">买入偏移交易日</span>
              <input v-model.number="editingStrategy.scan_trade_config.buy_offset_trading_days" class="input" type="number" min="1" step="1" />
            </label>
            <label v-if="!hasScanSellTrigger(editingStrategy)" class="quant-field">
              <span class="quant-field-label">卖出偏移交易日</span>
              <input v-model.number="editingStrategy.scan_trade_config.sell_offset_trading_days" class="input" type="number" min="1" step="1" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">买入价格</span>
              <select v-model="editingStrategy.scan_trade_config.buy_price_basis" class="input">
                <option v-for="option in priceBasisOptions" :key="`buy-${option.value}`" :value="option.value">{{ option.label }}</option>
              </select>
            </label>
            <label class="quant-field">
              <span class="quant-field-label">{{ hasScanSellTrigger(editingStrategy) ? '命中后卖出价格' : '卖出价格' }}</span>
              <select v-model="editingStrategy.scan_trade_config.sell_price_basis" class="input">
                <option v-for="option in priceBasisOptions" :key="`sell-${option.value}`" :value="option.value">
                  {{ hasScanSellTrigger(editingStrategy) ? `次日${option.label}` : option.label }}
                </option>
              </select>
            </label>
          </template>
          <template v-else-if="editingStrategy.research_option_template">
            <div class="quant-scan-backtest-note quant-field-full">
              <strong>期权专用回测</strong>
              <p class="muted">
                初始资金 {{ formatMoney(editingStrategy.research_option_template.initial_capital) }}，每次有效信号买入
                {{ editingStrategy.research_option_template.contracts_per_trade }} 张真实期权合约。
              </p>
              <p class="muted">
                {{ optionExchangeLabel(editingStrategy.research_option_template.exchange) }} ·
                {{ editingStrategy.research_option_template.product_name }} ·
                方向自动（认购 / 认沽） ·
                {{ editingStrategy.research_option_template.expiry_bucket_label }} ·
                {{ editingStrategy.research_option_template.moneyness_label }}
              </p>
              <p class="muted">
                信号后下一交易日开盘买入，持有 {{ editingStrategy.research_option_template.holding_days }} 个交易日后按收盘价卖出；
                买卖两端均计入 0.5% 滑点，持仓期间按真实期权每日收盘价计市值。
              </p>
            </div>
          </template>
          <template v-else>
            <label class="quant-field">
              <span class="quant-field-label">策略开始日期</span>
              <input v-model="editingStrategy.start_date" class="input" type="date" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">每次买入仓位</span>
              <input v-model.number="editingStrategy.buy_position_pct" class="input" type="number" min="0" step="0.01" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">每次卖出仓位</span>
              <input v-model.number="editingStrategy.sell_position_pct" class="input" type="number" min="0" step="0.01" />
            </label>
            <label class="quant-field">
              <span class="quant-field-label">成交价格模式</span>
              <select v-model="editingStrategy.execution_price_mode" class="input">
                <option v-for="option in executionModeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
              </select>
            </label>
          </template>
        </div>

        <div class="progress-hero-actions">
          <button v-if="!isRiskStrategy(editingStrategy)" class="btn" @click="loadStrategyToAnalysis">{{ analysisButtonLabel(editingStrategy) }}</button>
          <button v-if="isRoot && !isRiskStrategy(editingStrategy)" class="btn" @click="openSendDialog">发送给用户</button>
          <button class="btn" :disabled="saving" @click="saveStrategy">保存策略</button>
          <button v-if="!isRiskStrategy(editingStrategy)" class="btn primary" :disabled="saving || curveLoading || optionTradeLoading" @click="confirmAndLoadCurve">
            {{ editingStrategy.research_option_template ? '确定并加载期权回测' : '确定并加载收益曲线' }}
          </button>
          <button class="btn" :disabled="saving" @click="removeStrategy">删除策略</button>
        </div>

        <p v-if="saveMessage" class="muted">{{ saveMessage }}</p>

        <section class="card quant-chart-card quant-strategy-target-chart-card">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>标的 K 线</h3>
              <p v-if="targetChart" class="muted">
                {{ targetChart.target_name }}（{{ targetChart.target_code }}）
                <template v-if="isMarketScanStrategy(editingStrategy) && targetChartFocusDate">
                  · 当前事件 {{ targetChartFocusDate }}
                </template>
              </p>
              <p v-else-if="isMarketScanStrategy(editingStrategy)" class="muted">
                执行扫描后默认显示首个事件标的；点击事件行可以切换标的和定位信号日。
              </p>
              <p v-else-if="isRiskStrategy(editingStrategy)" class="muted">显示中证1000行情及该风险状态的全部历史命中日期。</p>
              <p v-else class="muted">显示策略标的行情及保存规则产生的全部红蓝命中日期。</p>
            </div>
            <div v-if="targetChart && isRiskStrategy(editingStrategy)" class="quant-strategy-chart-legend" aria-label="风险日期图例">
              <span class="quant-strategy-chart-legend-item" :class="`tone-${activeRiskMeta?.color ?? 'amber'}`">
                {{ activeRiskMeta?.label ?? '风险命中' }} {{ targetChart.highlight_bands.length }}
              </span>
            </div>
            <div v-else-if="targetChart" class="quant-strategy-chart-legend" aria-label="命中日期图例">
              <span class="quant-strategy-chart-legend-item tone-blue">蓝 {{ targetChartHighlightSummary.blue }}</span>
              <span class="quant-strategy-chart-legend-item tone-red">红 {{ targetChartHighlightSummary.red }}</span>
              <span class="quant-strategy-chart-legend-item tone-purple">紫 {{ targetChartHighlightSummary.purple }}</span>
            </div>
          </div>

          <p v-if="targetChart?.data_coverage" class="muted">
            因子完整起点：{{ targetChart.data_coverage.start_date ?? '数据不完整' }}；此前数据不完整，不回退其他模型。信息截止 {{ targetChart.data_coverage.as_of_time }}。
          </p>
          <p v-if="targetChartLoading" class="muted">标的 K 线加载中...</p>
          <p v-else-if="targetChartError" class="banner-error">{{ targetChartError }}</p>
          <KlineChart
            v-else-if="targetChart?.candles.length"
            :candles="targetChart.candles"
            :highlight-bands="targetChart.highlight_bands"
            :symbol-name="targetChart.target_name"
            :symbol-code="targetChart.target_code"
            :focus-trade-date="targetChartFocusDate"
            :default-visible-days="120"
            :height="520"
          />
          <div v-else-if="!isMarketScanStrategy(editingStrategy)" class="quant-stock-empty quant-strategy-chart-empty">
            <h3>暂无标的行情</h3>
            <p class="muted">当前策略的标的 K 线或筛选快照暂时无法读取。</p>
          </div>
        </section>

        <section v-if="isRiskStrategy(editingStrategy)" class="quant-risk-detail-card">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>当日风险状态</h3>
              <p class="muted">数据日期 {{ latestRiskPoint?.trade_date ?? '-' }}，所有百分位均只使用此前最多1260个交易日。</p>
            </div>
            <span class="quant-risk-status" :class="activeRiskState === true ? `tone-${activeRiskMeta?.color ?? 'red'}` : activeRiskState === false ? 'tone-success' : 'tone-muted'">
              {{ activeRiskState === true ? '命中' : activeRiskState === false ? '未命中 / 已解除' : '数据不完整' }}
            </span>
          </div>
          <div class="summary quant-risk-summary">
            <div>
              <div class="label">状态</div>
              <div class="value small">{{ activeRiskMeta?.label ?? '-' }}</div>
            </div>
            <div>
              <div class="label">完成度得分</div>
              <div class="value">{{ activeRiskScore === null ? '-' : `${activeRiskScore.toFixed(1)}%` }}</div>
            </div>
            <div v-if="editingStrategy.indicator_params.risk_strategy?.key === 'global_shock'">
              <div class="label">命中模式</div>
              <div class="value small">{{ activeRiskModeLabel }}</div>
            </div>
          </div>
          <div class="quant-scan-event-table-wrap">
            <table class="quant-scan-event-table quant-risk-component-table">
              <thead>
                <tr>
                  <th>组件</th>
                  <th>原值</th>
                  <th>历史分位</th>
                  <th>联合阈值</th>
                  <th>数据日期 / 来源</th>
                  <th>结果</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(component, index) in activeRiskComponents" :key="`${component.label}-${index}`">
                  <td>{{ component.label || '-' }}</td>
                  <td>{{ formatRiskValue(component.value, component.unit ?? '') }}</td>
                  <td>{{ component.percentile === null || component.percentile === undefined ? '-' : `${Number(component.percentile).toFixed(1)}%` }}</td>
                  <td>{{ formatRiskThreshold(component) }}</td>
                  <td>
                    <div class="quant-scan-cell-main">{{ component.data_date || '-' }}</div>
                    <div class="quant-scan-cell-sub">{{ component.data_source || '-' }}</div>
                  </td>
                  <td>
                    <span :class="component.matched === true ? 'tone-red' : component.matched === false ? 'tone-success' : 'tone-muted'">
                      {{ component.matched === true ? '满足' : component.matched === false ? '未满足' : '缺失' }}
                    </span>
                    <div v-if="component.missing_reason" class="quant-scan-cell-sub">{{ component.missing_reason }}</div>
                  </td>
                </tr>
                <tr v-if="!activeRiskComponents.length">
                  <td colspan="6" class="muted">当前日期没有完整组件明细。</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <div v-if="curveRequested && activeBacktestMetrics" class="summary quant-strategy-summary">
          <div>
            <div class="label">累计收益</div>
            <div class="value">{{ (activeBacktestMetrics?.cumulative_return_pct ?? 0).toFixed(2) }}%</div>
          </div>
          <div>
            <div class="label">年化收益</div>
            <div class="value">{{ (activeBacktestMetrics?.annualized_return_pct ?? 0).toFixed(2) }}%</div>
          </div>
          <div>
            <div class="label">最大回撤</div>
            <div class="value">{{ (activeBacktestMetrics?.max_drawdown_pct ?? 0).toFixed(2) }}%</div>
          </div>
          <div>
            <div class="label">回测交易日数</div>
            <div class="value">{{ curvePoints.length }}</div>
          </div>

          <template v-if="isMarketScanStrategy(editingStrategy) && sequenceScanBacktest">
            <div>
              <div class="label">命中事件</div>
              <div class="value">{{ sequenceScanBacktest.summary.matched_event_count }}</div>
            </div>
            <div>
              <div class="label">已执行事件</div>
              <div class="value">{{ sequenceScanBacktest.summary.executed_event_count }}</div>
            </div>
            <div>
              <div class="label">资金不足跳过</div>
              <div class="value">{{ sequenceScanBacktest.summary.skipped_event_count }}</div>
            </div>
          </template>

          <template v-else-if="equityCurve && !editingStrategy.research_option_template">
            <div>
              <div class="label">当前执行价模式</div>
              <div class="value small">{{ editingStrategy.execution_price_mode }}</div>
            </div>
            <div class="quant-strategy-optimization-card">
              <div class="label">最小回撤组合</div>
              <div class="value">{{ equityCurve.position_optimization.min_drawdown.value_pct.toFixed(2) }}%</div>
              <div v-if="equityCurve.position_optimization.min_drawdown.combinations.length" class="quant-strategy-optimization-list">
                <div
                  v-for="(pair, index) in equityCurve.position_optimization.min_drawdown.combinations"
                  :key="`drawdown-${index}-${pair.buy_position_pct}-${pair.sell_position_pct}`"
                  class="quant-strategy-optimization-item"
                >
                  {{ formatPositionPairWithReturn(pair) }}
                </div>
              </div>
              <div v-else class="muted quant-strategy-optimization-empty">暂无可计算结果</div>
            </div>
            <div class="quant-strategy-optimization-card">
              <div class="label">最大总收益组合</div>
              <div class="value">{{ equityCurve.position_optimization.max_total_return.value_pct.toFixed(2) }}%</div>
              <div v-if="equityCurve.position_optimization.max_total_return.combinations.length" class="quant-strategy-optimization-list">
                <div
                  v-for="(pair, index) in equityCurve.position_optimization.max_total_return.combinations"
                  :key="`return-${index}-${pair.buy_position_pct}-${pair.sell_position_pct}`"
                  class="quant-strategy-optimization-item"
                >
                  {{ formatPositionPair(pair) }}
                </div>
              </div>
              <div v-else class="muted quant-strategy-optimization-empty">暂无可计算结果</div>
            </div>
          </template>
        </div>

        <section v-if="isMarketScanStrategy(editingStrategy) && sequenceScanBacktest" class="card progress-card quant-scan-backtest-card">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>扫描事件回测</h3>
              <p v-if="sequenceScanBacktest.engine_version" class="muted">回测引擎 {{ sequenceScanBacktest.engine_version }}</p>
              <p class="muted">默认全选全部可回测事件。取消勾选后，会重新按当前事件集合生成组合收益曲线。</p>
            </div>
          </div>
          <p v-if="scanPageLoading" class="muted">正在加载事件页...</p>

          <div class="quant-scan-event-table-wrap">
            <table class="quant-scan-event-table">
              <thead>
                <tr>
                  <th>选择</th>
                  <th>信号日</th>
                  <th>标的</th>
                  <th>板块 / 交易单位</th>
                  <th>买入计划</th>
                  <th>卖出计划</th>
                  <th>计划下单</th>
                  <th>实际成交</th>
                  <th>结果</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="event in scanEvents"
                  :key="`table-${event.event_id}`"
                  :class="{
                    disabled: !event.tradable,
                    inactive: !event.selected,
                    selected: selectedScanEventId === event.event_id,
                  }"
                  @click="selectScanEventForChart(event)"
                >
                  <td>
                    <input
                      type="checkbox"
                      :checked="Boolean(event.selected)"
                      :disabled="scanEventBusy || !event.tradable"
                      @click.stop
                      @change="toggleSequenceScanEvent(event.event_id, ($event.target as HTMLInputElement).checked)"
                    />
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ event.signal_date }}</div>
                    <div class="quant-scan-cell-sub">命中组 {{ event.hit_buy_groups.join('、') || '-' }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ event.target_name }}</div>
                    <div class="quant-scan-cell-sub">{{ event.target_code }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ formatBoardLabel(event) }}</div>
                    <div class="quant-scan-cell-sub">{{ formatLotRuleLabel(event) }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ event.buy_date ?? '-' }}</div>
                    <div class="quant-scan-cell-sub">{{ formatPrice(event.buy_price) }} / {{ editingStrategy.scan_trade_config.buy_price_basis === 'open' ? '开盘价' : '收盘价' }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ event.sell_date ?? '-' }}</div>
                    <div class="quant-scan-cell-sub">{{ formatSellPlanSub(event, editingStrategy) }}</div>
                    <div class="quant-scan-cell-sub">{{ formatSellReasonLabel(event) }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ formatQuantity(event.planned_quantity, event.target_type) }}</div>
                    <div class="quant-scan-cell-sub">{{ formatPlannedOrderRule(event) }}</div>
                    <div class="quant-scan-cell-sub">{{ formatMoney(event.planned_buy_amount) }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ formatQuantity(event.actual_quantity, event.target_type) }}</div>
                    <div class="quant-scan-cell-sub">买 {{ formatMoney(event.actual_buy_amount) }} / 卖 {{ formatMoney(event.actual_sell_amount) }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-status" :class="`tone-${scanEventStatus(event).tone}`">
                      {{ scanEventStatus(event).label }}
                    </div>
                    <div class="quant-scan-cell-sub">
                      {{ event.tradable ? scanEventStatus(event).detail : formatDisabledReason(event) }}
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="sequenceScanBacktest.total_event_count > sequenceScanBacktest.page_size" class="progress-hero-actions">
            <button class="btn" :disabled="scanEventBusy || sequenceScanBacktest.page <= 1" @click="changeSequenceScanPage(sequenceScanBacktest.page - 1)">上一页</button>
            <span class="muted">第 {{ sequenceScanBacktest.page }} / {{ sequenceScanTotalPages }} 页，共 {{ sequenceScanBacktest.total_event_count }} 条事件</span>
            <button class="btn" :disabled="scanEventBusy || sequenceScanBacktest.page >= sequenceScanTotalPages" @click="changeSequenceScanPage(sequenceScanBacktest.page + 1)">下一页</button>
          </div>

          <div v-if="false" class="quant-scan-events">
            <label
              v-for="event in scanEvents"
              :key="event.event_id"
              class="quant-scan-event-item"
              :class="{ disabled: !event.tradable }"
            >
              <input
                type="checkbox"
                :checked="Boolean(event.selected)"
                :disabled="curveLoading || !event.tradable"
                @change="toggleSequenceScanEvent(event.event_id, ($event.target as HTMLInputElement).checked)"
              />
              <div class="quant-scan-event-main">
                <strong>{{ event.target_name }}（{{ event.target_code }}）</strong>
                <span>{{ event.signal_date }} 命中</span>
              </div>
              <div class="quant-scan-event-meta">
                <span>买：{{ event.buy_date ?? '-' }}</span>
                <span>卖：{{ event.sell_date ?? '-' }}</span>
                <span v-if="event.executed">已执行 / 收益 {{ (event.return_pct ?? 0).toFixed(2) }}%</span>
                <span v-else-if="event.skip_reason">跳过：{{ event.skip_reason }}</span>
                <span v-else>{{ event.tradable ? '待执行' : event.disabled_reason || '不可回测' }}</span>
              </div>
            </label>
          </div>
        </section>

        <p v-if="!isRiskStrategy(editingStrategy) && !curveRequested && !curveLoading" class="muted">
          当前只加载了策略配置。调整好选项后，点击“确定并加载收益曲线”再开始回测。
        </p>
        <StrategyEquityCurveChart
          v-else-if="!isRiskStrategy(editingStrategy)"
          :points="curvePoints"
          :loading="curveLoading"
          :display-mode="curveDisplayMode"
          :initial-capital="curveInitialCapital"
        />

        <section v-if="editingStrategy?.research_option_template" class="quant-option-trade-section">
          <div class="progress-section-head">
            <div class="progress-section-copy">
              <h3>期权逐笔交易</h3>
              <p class="muted">
                {{ optionExchangeLabel(editingStrategy.research_option_template.exchange) }} ·
                {{ editingStrategy.research_option_template.product_name }} ·
                方向自动（认购 / 认沽） ·
                {{ editingStrategy.research_option_template.expiry_bucket_label }} ·
                {{ editingStrategy.research_option_template.moneyness_label }} ·
                持有 {{ editingStrategy.research_option_template.holding_days }} 个交易日
              </p>
              <p class="muted">买入为信号后下一交易日开盘，卖出为持有期结束日收盘；买卖两端均计入 0.5% 滑点。</p>
            </div>
          </div>

          <p v-if="optionTradeLoading" class="muted">期权逐笔交易加载中...</p>
          <p v-else-if="optionTradeError" class="banner-error">{{ optionTradeError }}</p>

          <div v-if="optionTradeResult" class="summary quant-option-trade-summary">
            <div>
              <div class="label">信号数</div>
              <div class="value">{{ optionTradeResult.summary.signal_count }}</div>
            </div>
            <div>
              <div class="label">完整交易</div>
              <div class="value">{{ optionTradeResult.summary.completed_count }}</div>
            </div>
            <div>
              <div class="label">等待完成</div>
              <div class="value">{{ optionTradeResult.summary.pending_count }}</div>
            </div>
            <div>
              <div class="label">期权未上市</div>
              <div class="value">{{ optionTradeResult.summary.not_listed_count }}</div>
            </div>
            <div>
              <div class="label">数据不足</div>
              <div class="value">{{ optionTradeResult.summary.unavailable_count }}</div>
            </div>
          </div>

          <div v-if="optionTrades.length" class="quant-scan-event-table-wrap quant-option-trade-table-wrap">
            <table class="quant-scan-event-table quant-option-trade-table">
              <thead>
                <tr>
                  <th>信号日</th>
                  <th>方向依据</th>
                  <th>买入合约</th>
                  <th>买入</th>
                  <th>卖出</th>
                  <th>每张盈亏</th>
                  <th>收益率</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="trade in optionTrades" :key="`${trade.signal_date}-${trade.contract_code || trade.status}`">
                  <td>
                    <div class="quant-scan-cell-main">{{ trade.signal_date }}</div>
                    <div class="quant-scan-cell-sub">
                      20D {{ formatSignedPercent(trade.prior_20d_return_pct) }} /
                      40D {{ formatSignedPercent(trade.prior_40d_return_pct) }}
                    </div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ optionTypeLabel(trade.option_type) }}</div>
                    <div class="quant-scan-cell-sub quant-option-direction-reason">{{ trade.direction_reason }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ trade.contract_code || '-' }}</div>
                    <div class="quant-scan-cell-sub">
                      {{ trade.contract_month_label || trade.expiry_bucket_label }} · {{ trade.moneyness_label }}
                    </div>
                    <div class="quant-scan-cell-sub">
                      行权价 {{ formatOptionPrice(trade.strike_price) }} · 一张 {{ trade.contract_unit ? trade.contract_unit.toFixed(0) : '-' }} 单位
                    </div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ trade.buy_date || '-' }}</div>
                    <div class="quant-scan-cell-sub">{{ formatOptionPrice(trade.buy_price) }}</div>
                    <div class="quant-scan-cell-sub">
                      {{ trade.contract_quantity ? `${trade.contract_quantity} 张` : '-' }} · {{ formatMoney(trade.buy_amount) }}
                    </div>
                  </td>
                  <td>
                    <div class="quant-scan-cell-main">{{ trade.sell_date || '-' }}</div>
                    <div class="quant-scan-cell-sub">{{ formatOptionPrice(trade.sell_price) }}</div>
                    <div class="quant-scan-cell-sub">{{ formatMoney(trade.sell_amount) }}</div>
                  </td>
                  <td :class="optionTradeProfitTone(trade)">
                    <div class="quant-scan-cell-main">{{ formatSignedMoney(trade.profit_per_contract) }}</div>
                  </td>
                  <td :class="optionTradeProfitTone(trade)">
                    <div class="quant-scan-cell-main">{{ formatSignedPercent(trade.return_pct) }}</div>
                  </td>
                  <td>
                    <div class="quant-scan-status" :class="`tone-${optionTradeStatus(trade).tone}`">
                      {{ optionTradeStatus(trade).label }}
                    </div>
                    <div class="quant-scan-cell-sub">{{ trade.status_reason }}</div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else-if="optionTradeResult" class="muted">当前策略还没有可列出的期权信号。</p>
        </section>
      </template>

      <template v-else>
        <div class="quant-stock-empty">
          <h3>策略回测</h3>
          <p class="muted">从左侧选择一条已保存策略后，这里会显示交易规则和收益曲线。</p>
        </div>
      </template>
    </section>
  </div>

  <div v-if="sendDialogOpen" class="modal-overlay" @click.self="resetSendDialog">
    <section class="card auth-dialog account-send-dialog">
      <div class="auth-dialog-head">
        <h3>发送给用户</h3>
        <button type="button" class="btn btn-secondary btn-compact" @click="resetSendDialog">关闭</button>
      </div>

      <p class="muted">会复制一份独立策略给目标正式用户，之后双方修改互不影响。</p>

      <div class="search-wrap">
        <div class="login-code-row">
          <label class="quant-field">
            <span class="quant-field-label">搜索用户</span>
            <input
              :value="recipientKeyword"
              class="input"
              placeholder="按手机号或账号搜索正式用户"
              @focus="showRecipientSuggestions = Boolean(recipientKeyword.trim()) && recipientOptions.length > 0"
              @input="handleRecipientInput"
              @blur="handleRecipientBlur"
            />
          </label>
          <button type="button" class="btn btn-secondary" :disabled="recipientLoading" @click="handleRecipientSearch">
            {{ recipientLoading ? '搜索中...' : '搜索' }}
          </button>
        </div>

        <ul v-if="showRecipientSuggestions && recipientOptions.length" class="suggest-list account-send-suggest-list">
          <li v-for="option in recipientOptions" :key="option.id" @mousedown.prevent="pickRecipientOption(option)">
            <span>{{ option.nickname || option.username }}</span>
            <span>{{ option.phone || option.username }}</span>
          </li>
        </ul>
      </div>

      <p class="muted">
        当前选择：
        <strong>{{ selectedRecipient ? `${selectedRecipient.nickname || selectedRecipient.username} / ${selectedRecipient.phone || selectedRecipient.username}` : '未选择用户' }}</strong>
      </p>

      <div class="quant-modal-actions">
        <button class="btn btn-secondary" @click="resetSendDialog">取消</button>
        <button class="btn btn-primary" :disabled="sendLoading || !selectedRecipient" @click="confirmSendStrategy">
          {{ sendLoading ? '发送中...' : '确认发送' }}
        </button>
      </div>
    </section>
  </div>
</template>
