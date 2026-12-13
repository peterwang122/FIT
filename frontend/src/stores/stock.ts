import { defineStore } from 'pinia'
import { loadHistoryWindow } from '../utils/historyWindow'

import {
  collectForexSymbol,
  fetchCffexNetPositionSeries,
  fetchCffexNetPositions,
  fetchForexKline,
  fetchForexOptions,
  fetchIndexEmotions,
  fetchIndexKline,
  fetchIndexOptions,
  fetchKline,
  fetchSymbols,
  fetchTaskStatus,
  submitCollectTask,
} from '../api/stocks'
import type {
  IndexEmotionPoint,
  KlineCandle,
  MarketOption,
  NetPositionSeriesGroup,
  NetPositionSeries,
  NetPositionTables,
  StockSymbol,
} from '../types/stock'

const DEFAULT_FOREX_CODE = 'UDI'
const DEFAULT_FOREX_NAME = '美元指数'
const INDEX_RECENT_MONTHS = 4
const FOREX_RECENT_MONTHS = 3
const EMOTION_RECENT_MONTHS = 6
const NET_POSITION_SERIES_RECENT_MONTHS = 12

type QuoteKind = 'index' | 'forex'

// Keep controllers outside serializable Pinia state and independent per store.
const quoteRequests = new WeakMap<object, Partial<Record<QuoteKind, AbortController>>>()

function beginQuoteRequest(store: object, kind: QuoteKind) {
  const requests = quoteRequests.get(store) ?? {}
  requests[kind]?.abort()
  const controller = new AbortController()
  requests[kind] = controller
  quoteRequests.set(store, requests)
  return controller.signal
}

function fetchQuoteCandles(kind: QuoteKind, code: string, signal: AbortSignal, start: string, end?: string) {
  return kind === 'index'
    ? fetchIndexKline(code, start, end, 'cn', signal)
    : fetchForexKline(code, start, end, signal)
}

type ChunkedHistoryState = {
  candles: KlineCandle[]
  earliestLoadedDate: string | null
  hasMoreHistory: boolean
  pendingWindowKey: string | null
}

type ChunkedNetPositionSeriesState = {
  series: NetPositionSeries | null
  earliestLoadedDate: string | null
  hasMoreHistory: boolean
  pendingWindowKey: string | null
}

function formatDateOnly(value: Date): string {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function monthsAgo(months: number): string {
  const value = new Date()
  value.setMonth(value.getMonth() - months)
  return formatDateOnly(value)
}

function shiftMonths(value: string, months: number): string {
  const date = new Date(`${value}T00:00:00`)
  date.setMonth(date.getMonth() + months)
  return formatDateOnly(date)
}

function shiftDays(value: string, days: number): string {
  const date = new Date(`${value}T00:00:00`)
  date.setDate(date.getDate() + days)
  return formatDateOnly(date)
}

function buildIdempotencyKey(tsCode: string): string {
  return `collect:${tsCode}:${new Date().toISOString().slice(0, 10)}`
}

function mergeCandles(existing: KlineCandle[], incoming: KlineCandle[]) {
  const byDate = new Map<string, KlineCandle>()
  for (const item of [...existing, ...incoming]) {
    byDate.set(item.trade_date, item)
  }
  return [...byDate.values()].sort((left, right) => left.trade_date.localeCompare(right.trade_date))
}

function mergeIndexEmotionPoints(existing: IndexEmotionPoint[], incoming: IndexEmotionPoint[]) {
  const byDateAndIndex = new Map<string, IndexEmotionPoint>()
  for (const item of [...existing, ...incoming]) {
    byDateAndIndex.set(`${item.emotion_date}:${item.index_name}`, item)
  }
  return [...byDateAndIndex.values()].sort(
    (left, right) =>
      left.emotion_date.localeCompare(right.emotion_date) || left.index_name.localeCompare(right.index_name),
  )
}

function buildChunkState(
  candles: KlineCandle[],
  hasMoreHistory = true,
  pendingWindowKey: string | null = null,
): ChunkedHistoryState {
  return {
    candles,
    earliestLoadedDate: candles[0]?.trade_date ?? null,
    hasMoreHistory: candles.length > 0 ? hasMoreHistory : false,
    pendingWindowKey,
  }
}

function mergeNetPositionGroup(
  existing: NetPositionSeriesGroup | undefined,
  incoming: NetPositionSeriesGroup | undefined,
): NetPositionSeriesGroup {
  const memberLabel = incoming?.member_label ?? existing?.member_label ?? ''
  const keys = ['OVERALL', 'IF', 'IH', 'IC', 'IM'] as const
  const series = Object.fromEntries(
    keys.map((key) => {
      const byDate = new Map<string, { trade_date: string; net_position: number }>()
      for (const item of [...(existing?.series?.[key] ?? []), ...(incoming?.series?.[key] ?? [])]) {
        byDate.set(item.trade_date, item)
      }
      return [key, [...byDate.values()].sort((left, right) => left.trade_date.localeCompare(right.trade_date))]
    }),
  ) as NetPositionSeriesGroup['series']

  return {
    member_label: memberLabel,
    series,
  }
}

function mergeNetPositionSeries(
  existing: NetPositionSeries | null,
  incoming: NetPositionSeries | null,
): NetPositionSeries | null {
  if (!existing) return incoming
  if (!incoming) return existing
  return {
    citic_customer: mergeNetPositionGroup(existing.citic_customer, incoming.citic_customer),
    guotai_customer: mergeNetPositionGroup(existing.guotai_customer, incoming.guotai_customer),
    top20_institutions: mergeNetPositionGroup(existing.top20_institutions, incoming.top20_institutions),
  }
}

function extractEarliestNetPositionTradeDate(series: NetPositionSeries | null): string | null {
  if (!series) return null
  const tradeDates = [
    ...Object.values(series.citic_customer?.series ?? {}).flatMap((items) => items.map((item) => item.trade_date)),
    ...Object.values(series.guotai_customer?.series ?? {}).flatMap((items) => items.map((item) => item.trade_date)),
    ...Object.values(series.top20_institutions?.series ?? {}).flatMap((items) => items.map((item) => item.trade_date)),
  ]
    .filter(Boolean)
    .sort((left, right) => left.localeCompare(right))

  return tradeDates[0] ?? null
}

function buildNetPositionSeriesState(
  series: NetPositionSeries | null,
  hasMoreHistory = true,
  pendingWindowKey: string | null = null,
): ChunkedNetPositionSeriesState {
  const earliestLoadedDate = extractEarliestNetPositionTradeDate(series)
  return {
    series,
    earliestLoadedDate,
    hasMoreHistory: Boolean(earliestLoadedDate) && hasMoreHistory,
    pendingWindowKey,
  }
}

export const useStockStore = defineStore('stock', {
  state: () => ({
    tsCode: '002594',
    searchKeyword: '',
    netPositionDate: '' as string,
    symbols: [] as StockSymbol[],
    candles: [] as KlineCandle[],
    indexEmotionPoints: [] as IndexEmotionPoint[],
    netPositionTables: null as NetPositionTables | null,
    netPositionSeries: null as NetPositionSeries | null,
    netPositionSeriesHasMoreHistory: false,
    netPositionSeriesLoadingMore: false,
    netPositionSeriesHistory: null as ChunkedNetPositionSeriesState | null,
    indexCode: '',
    indexOptions: [] as MarketOption[],
    indexCandles: [] as KlineCandle[],
    indexHasMoreHistory: false,
    indexHistoryLoadingMore: false,
    forexCode: '',
    forexOptions: [] as MarketOption[],
    forexCandles: [] as KlineCandle[],
    forexHasMoreHistory: false,
    forexHistoryLoadingMore: false,
    indexHistoryByCode: {} as Record<string, ChunkedHistoryState>,
    forexHistoryByCode: {} as Record<string, ChunkedHistoryState>,
    loading: false,
    indexEmotionLoading: false,
    indexEmotionHasMoreHistory: false,
    indexEmotionLoadingMore: false,
    netPositionLoading: false,
    netPositionSeriesLoading: false,
    indexLoading: false,
    forexLoading: false,
    forexCollecting: false,
    collectTaskId: '' as string,
    collectState: '' as string,
    error: '' as string,
  }),
  getters: {
    selectedSymbolName(state): string {
      return state.symbols.find((item) => item.ts_code === state.tsCode)?.stock_name ?? ''
    },
    selectedIndexName(state): string {
      return state.indexOptions.find((item) => item.code === state.indexCode)?.name ?? ''
    },
    selectedForexName(state): string {
      return state.forexOptions.find((item) => item.code === state.forexCode)?.name ?? ''
    },
  },
  actions: {
    ensureDefaultStockSelection() {
      if (!this.symbols.find((item) => item.ts_code === this.tsCode) && this.symbols.length > 0) {
        this.tsCode = this.symbols[0].ts_code
      }
    },
    ensureDefaultIndexSelection() {
      if (!this.indexOptions.find((item) => item.code === this.indexCode) && this.indexOptions.length > 0) {
        this.indexCode = this.indexOptions[0].code
      }
    },
    ensureDefaultForexSelection() {
      const preferredOption =
        this.forexOptions.find((item) => item.code.toUpperCase() === DEFAULT_FOREX_CODE) ??
        this.forexOptions.find((item) => item.name === DEFAULT_FOREX_NAME) ??
        this.forexOptions[0]

      if (!this.forexOptions.find((item) => item.code === this.forexCode) && preferredOption) {
        this.forexCode = preferredOption.code
      }
    },
    showQuoteHistory(kind: QuoteKind, code: string, state: ChunkedHistoryState | null) {
      if (this[`${kind}Code`] !== code) return
      this[`${kind}Candles`] = state?.candles ?? []
      this[`${kind}HasMoreHistory`] = state?.hasMoreHistory ?? false
      this[`${kind}HistoryLoadingMore`] = Boolean(state?.pendingWindowKey)
    },
    applyNetPositionSeriesState(state: ChunkedNetPositionSeriesState | null) {
      this.netPositionSeries = state?.series ?? null
      this.netPositionSeriesHasMoreHistory = state?.hasMoreHistory ?? false
      this.netPositionSeriesLoadingMore = Boolean(state?.pendingWindowKey)
      this.netPositionSeriesHistory = state
    },
    async loadSymbols() {
      this.symbols = await fetchSymbols()
      this.ensureDefaultStockSelection()
    },
    async initializeOverview() {
      this.error = ''
      try {
        const [indexOptions, forexOptions] = await Promise.all([fetchIndexOptions(), fetchForexOptions()])
        this.indexOptions = indexOptions
        this.forexOptions = forexOptions

        this.ensureDefaultIndexSelection()
        this.ensureDefaultForexSelection()

        await Promise.allSettled([this.loadIndexKline(), this.loadForexKline(), this.loadNetPositionTables()])
        void this.loadIndexEmotionPoints()
        void this.loadNetPositionSeries()
      } catch (error) {
        this.error = `初始化失败：${String(error)}`
      }
    },
    async initializeStocksPage() {
      this.error = ''
      try {
        await this.loadKline()
      } catch (error) {
        this.error = `初始化失败：${String(error)}`
      }
    },
    async loadKline() {
      if (!this.tsCode) return
      this.loading = true
      this.error = ''
      try {
        this.candles = await fetchKline(this.tsCode)
      } catch (error) {
        this.error = `加载股票 K 线失败：${String(error)}`
      } finally {
        this.loading = false
      }
    },
    async loadIndexEmotionPoints() {
      this.indexEmotionLoading = true
      try {
        this.indexEmotionPoints = await fetchIndexEmotions(monthsAgo(EMOTION_RECENT_MONTHS))
        this.indexEmotionHasMoreHistory = this.indexEmotionPoints.length > 0
      } catch (error) {
        this.error = `加载指数情绪图失败：${String(error)}`
      } finally {
        this.indexEmotionLoading = false
      }
    },
    async loadMoreIndexEmotionHistory() {
      if (
        this.indexEmotionLoading ||
        this.indexEmotionLoadingMore ||
        !this.indexEmotionHasMoreHistory ||
        !this.indexEmotionPoints.length
      ) {
        return
      }

      this.indexEmotionLoadingMore = true
      try {
        const allPoints = await fetchIndexEmotions()
        this.indexEmotionPoints = mergeIndexEmotionPoints(this.indexEmotionPoints, allPoints)
        this.indexEmotionHasMoreHistory = false
      } catch (error) {
        this.error = `加载更早指数情绪历史失败：${String(error)}`
      } finally {
        this.indexEmotionLoadingMore = false
      }
    },
    async loadNetPositionTables(tradeDate?: string) {
      this.netPositionLoading = true
      try {
        this.netPositionTables = await fetchCffexNetPositions(tradeDate)
        this.netPositionDate = this.netPositionTables?.citic_customer?.trade_date ?? tradeDate ?? ''
        return { ok: true as const }
      } catch (error: any) {
        const status = error?.response?.status
        if (status === 404) {
          return {
            ok: false as const,
            message: error?.response?.data?.detail ?? `${tradeDate ?? '所选日期'} 暂无中金所净持仓数据`,
          }
        }
        this.error = `加载中金所净持仓表失败：${String(error)}`
        return {
          ok: false as const,
          message: '加载中金所净持仓表失败，请稍后重试。',
        }
      } finally {
        this.netPositionLoading = false
      }
    },
    async loadNetPositionSeries() {
      this.netPositionSeriesLoading = true
      try {
        const recentSeries = await fetchCffexNetPositionSeries(monthsAgo(NET_POSITION_SERIES_RECENT_MONTHS))
        const cached = this.netPositionSeriesHistory
        const mergedSeries = mergeNetPositionSeries(cached?.series ?? null, recentSeries)
        this.applyNetPositionSeriesState(
          buildNetPositionSeriesState(mergedSeries, cached?.hasMoreHistory ?? Boolean(mergedSeries)),
        )
      } catch (error) {
        this.error = `加载中金所净空单折线图失败：${String(error)}`
      } finally {
        this.netPositionSeriesLoading = false
      }
    },
    async loadMoreNetPositionSeries() {
      const currentState = this.netPositionSeriesHistory
      if (!currentState?.earliestLoadedDate || !currentState.hasMoreHistory || currentState.pendingWindowKey) {
        return
      }

      const endDate = shiftDays(currentState.earliestLoadedDate, -1)
      const startDate = shiftMonths(endDate, -NET_POSITION_SERIES_RECENT_MONTHS)
      const windowKey = `${startDate}:${endDate}`
      this.applyNetPositionSeriesState({
        ...currentState,
        pendingWindowKey: windowKey,
      })

      try {
        const series = await fetchCffexNetPositionSeries(startDate, endDate)
        const mergedSeries = mergeNetPositionSeries(currentState.series, series)
        const nextEarliestTradeDate = extractEarliestNetPositionTradeDate(mergedSeries)
        const hasOlderHistory = Boolean(
          nextEarliestTradeDate && nextEarliestTradeDate < currentState.earliestLoadedDate,
        )
        this.applyNetPositionSeriesState(buildNetPositionSeriesState(mergedSeries, hasOlderHistory))
      } catch (error) {
        this.error = `加载更早中金所净空单折线图失败：${String(error)}`
        this.applyNetPositionSeriesState({
          ...currentState,
          pendingWindowKey: null,
        })
      }
    },
    loadIndexKline() {
      return this.loadQuoteKline('index')
    },
    loadForexKline() {
      return this.loadQuoteKline('forex')
    },
    loadMoreIndexHistory() {
      return this.loadMoreQuoteHistory('index')
    },
    loadMoreForexHistory() {
      return this.loadMoreQuoteHistory('forex')
    },
    async loadQuoteKline(kind: QuoteKind) {
      const code = this[`${kind}Code`]
      const signal = beginQuoteRequest(this, kind)
      const cache = this[`${kind}HistoryByCode`]
      const cached = cache[code]
      this.error = ''
      this[`${kind}Loading`] = false
      this.showQuoteHistory(kind, code, cached ?? null)
      if (!code || cached?.candles.length) return

      const isCurrent = () => !signal.aborted && this[`${kind}Code`] === code
      this[`${kind}Loading`] = true
      try {
        const months = kind === 'index' ? INDEX_RECENT_MONTHS : FOREX_RECENT_MONTHS
        const candles = await fetchQuoteCandles(kind, code, signal, monthsAgo(months))
        if (!isCurrent()) return
        cache[code] = buildChunkState(candles)
        this.showQuoteHistory(kind, code, cache[code])
      } catch (error) {
        if (isCurrent()) this.error = `加载${kind === 'index' ? '指数' : '汇率'} K 线失败：${String(error)}`
      } finally {
        if (isCurrent()) this[`${kind}Loading`] = false
      }
    },
    async loadMoreQuoteHistory(kind: QuoteKind) {
      const code = this[`${kind}Code`]
      const cache = this[`${kind}HistoryByCode`]
      const current = cache[code]
      if (!code || !current?.earliestLoadedDate || !current.hasMoreHistory || current.pendingWindowKey) return

      const signal = beginQuoteRequest(this, kind)
      this.error = ''
      const earliest = current.earliestLoadedDate
      const end = shiftDays(earliest, -1)
      const start = shiftMonths(end, -(kind === 'index' ? INDEX_RECENT_MONTHS : FOREX_RECENT_MONTHS))
      try {
        await loadHistoryWindow({
          cache,
          key: code,
          windowKey: `${start}:${end}`,
          signal,
          apply: (state) => this.showQuoteHistory(kind, code, state),
          fetch: async () => {
            const candles = await fetchQuoteCandles(kind, code, signal, start, end)
            const merged = mergeCandles(current.candles, candles)
            return buildChunkState(merged, candles.length > 0 && merged[0]?.trade_date < earliest)
          },
        })
      } catch (error) {
        if (!signal.aborted && this[`${kind}Code`] === code) {
          this.error = `加载更早${kind === 'index' ? '指数' : '汇率'} K 线失败：${String(error)}`
        }
      }
    },
    async collectCurrentForex() {
      const requestedCode = this.forexCode
      if (!requestedCode || this.forexCollecting) return null

      this.forexCollecting = true
      this.error = ''
      try {
        const result = await collectForexSymbol(requestedCode)
        delete this.forexHistoryByCode[requestedCode]
        if (this.forexCode === requestedCode) {
          await this.loadForexKline()
        }
        return result
      } catch (error) {
        this.error = `采集汇率失败：${String(error)}`
        return null
      } finally {
        this.forexCollecting = false
      }
    },
    async triggerCollect() {
      if (!this.tsCode) return
      const result = await submitCollectTask(this.tsCode, buildIdempotencyKey(this.tsCode))
      this.collectTaskId = result.task_id
      this.collectState = result.status
    },
    async refreshTaskStatus() {
      if (!this.collectTaskId) return
      const result = await fetchTaskStatus(this.collectTaskId)
      this.collectState = String(result.state ?? '')
    },
  },
})
