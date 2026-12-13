import type { KlineCandle } from './stock'

export interface MaParams {
  periods: [number, number, number, number]
}

export interface MacdParams {
  fast: number
  slow: number
  signal: number
}

export interface KdjParams {
  period: number
  kSmoothing: number
  dSmoothing: number
}

export interface WrParams {
  period: number
}

export interface RsiParams {
  period: number
}

export interface BollParams {
  period: number
  multiplier: number
}

export interface QuantIndicatorParams {
  ma: MaParams
  macd: MacdParams
  kdj: KdjParams
  wr: WrParams
  rsi: RsiParams
  boll: BollParams
  risk_strategy?: { key: 'yellow_vulnerability' | 'red_escalation' | 'global_shock' }
}

export interface QuantLinePoint {
  time: string
  value: number | null
}

export interface QuantHistogramPoint {
  time: string
  value: number | null
  color?: string
}

export interface QuantLineSeries {
  key: string
  label: string
  color: string
  data: QuantLinePoint[]
}

export interface QuantChartPayload {
  ma: QuantLineSeries[]
  boll: {
    upper: QuantLineSeries
    middle: QuantLineSeries
    lower: QuantLineSeries
  }
  macd: {
    dif: QuantLineSeries
    dea: QuantLineSeries
    histogram: QuantHistogramPoint[]
  }
  kdj: {
    k: QuantLineSeries
    d: QuantLineSeries
    j: QuantLineSeries
  }
  wr: QuantLineSeries
  rsi: QuantLineSeries
}

export type QuantFilterFieldKey =
  | `csi500-${string}`
  | 'bear-bank-tightness'
  | 'bear-position60-pct'
  | 'bear-return-1d'
  | 'bear-mo-vix-pct'
  | 'bear-citic14-pct'
  | 'emotion'
  | 'cn-market-fear-greed'
  | 'cn-baifenwei-fear-greed'
  | 'cn-baifenwei-volatility'
  | 'cn-baifenwei-relative-turnover'
  | 'cn-baifenwei-margin-trading'
  | 'cn-baifenwei-market-breadth'
  | 'cn-baifenwei-rsi'
  | 'cn-baifenwei-limit-up-down-ratio'
  | 'self-sentiment-score'
  | 'self-sentiment-core-score'
  | 'self-sentiment-derivative-score'
  | 'basis-main'
  | 'basis-main-adjusted'
  | 'basis-month'
  | 'breadth-up-pct'
  | 'vix-open'
  | 'vix-high'
  | 'vix-low'
  | 'vix-close'
  | 'reference-vix-hs300-high'
  | 'reference-vix-csi500-high'
  | 'cn-option-put-call-current'
  | 'cn-option-put-call-next'
  | 'cn-option-put-call-quarter-1'
  | 'cn-option-put-call-quarter-2'
  | 'cn-option-flow-pc-volume'
  | 'cn-option-flow-pc-turnover'
  | 'cn-option-flow-cp-turnover'
  | `cn-option-pc-${'sse' | 'szse'}-${string}-${'current' | 'next' | 'quarter-1' | 'quarter-2'}`
  | `cn-option-flow-${'pc-volume' | 'pc-turnover' | 'cp-turnover'}-${'sse' | 'szse'}-${string}`
  | `cn-option-vix-${'open' | 'close'}-${'cffex' | 'sse' | 'szse'}-${string}`
  | 'basis-main-delta-5d'
  | 'basis-main-delta-7d'
  | 'basis-main-delta-14d'
  | 'basis-main-delta-20d'
  | 'basis-main-delta-30d'
  | 'basis-main-delta-60d'
  | 'basis-main-delta-120d'
  | 'basis-month-delta-5d'
  | 'basis-month-delta-7d'
  | 'basis-month-delta-14d'
  | 'basis-month-delta-20d'
  | 'basis-month-delta-30d'
  | 'basis-month-delta-60d'
  | 'basis-month-delta-120d'
  | 'cffex-net-short-top20-delta-5d'
  | 'cffex-net-short-top20-delta-7d'
  | 'cffex-net-short-top20-delta-14d'
  | 'cffex-net-short-top20-delta-20d'
  | 'cffex-net-short-top20-delta-30d'
  | 'cffex-net-short-top20-delta-60d'
  | 'cffex-net-short-top20-delta-120d'
  | 'cffex-net-short-citic-delta-5d'
  | 'cffex-net-short-citic-delta-7d'
  | 'cffex-net-short-citic-delta-14d'
  | 'cffex-net-short-citic-delta-20d'
  | 'cffex-net-short-citic-delta-30d'
  | 'cffex-net-short-citic-delta-60d'
  | 'cffex-net-short-citic-delta-120d'
  | 'fund-purchase-limit-count'
  | 'fund-purchase-limit-pct'
  | 'margin-financing-balance'
  | 'margin-securities-lending-balance'
  | 'margin-total-balance'
  | 'margin-financing-net-buy'
  | 'margin-leverage-ratio'
  | 'margin-total-market-cap-leverage-ratio'
  | 'margin-financing-net-buy-sum-5d'
  | 'margin-financing-net-buy-sum-7d'
  | 'margin-financing-net-buy-sum-14d'
  | 'margin-financing-net-buy-sum-20d'
  | 'margin-financing-net-buy-sum-30d'
  | 'margin-financing-net-buy-sum-60d'
  | 'margin-financing-net-buy-sum-120d'
  | 'risk-yellow-vulnerability'
  | 'risk-red-escalation'
  | 'risk-global-shock'
  | 'us-vix-open'
  | 'us-vix-high'
  | 'us-vix-low'
  | 'us-vix-close'
  | 'us-fear-greed'
  | 'us-hedge-long'
  | 'us-hedge-short'
  | 'us-hedge-ratio'
  | 'us-put-call-total'
  | 'us-put-call-index'
  | 'us-put-call-equity'
  | 'us-put-call-etf'
  | 'us-put-call-premium'
  | 'us-put-call-price-current'
  | 'us-put-call-price-next'
  | 'us-put-call-price-quarter-1'
  | 'us-put-call-price-quarter-2'
  | 'us-yield-3m'
  | 'us-yield-2y'
  | 'us-yield-10y'
  | 'us-yield-spread-10y-2y'
  | 'us-yield-spread-10y-3m'
  | 'us-hy-oas'
  | 'us-hy-oas-change-5d'
  | 'pct-chg'
  | 'turnover-rate'
  | 'rsi'
  | 'wr'
  | 'macd-dif'
  | 'macd-dea'
  | 'macd-histogram'
  | 'kdj-k'
  | 'kdj-d'
  | 'kdj-j'
  | 'ma-1'
  | 'ma-2'
  | 'ma-3'
  | 'ma-4'
  | 'boll-upper'
  | 'boll-middle'
  | 'boll-lower'

export type QuantFilterGroupKey =
  | 'emotion'
  | 'basis'
  | 'basis-delta'
  | 'breadth'
  | 'vix'
  | 'us-vix'
  | 'fear-greed'
  | 'hedge'
  | 'put-call'
  | 'net-short'
  | 'fund-limit'
  | 'margin-trading'
  | 'treasury'
  | 'credit'
  | 'risk'
  | 'change'
  | 'turnover'
  | 'rsi'
  | 'wr'
  | 'macd'
  | 'kdj'
  | 'ma'
  | 'boll'

export interface QuantFilterFieldMeta {
  key: QuantFilterFieldKey
  group: QuantFilterGroupKey
  label: string
}

export interface QuantFilterValueInput {
  gt: string
  lt: string
}

export type QuantFilterDraft = Record<QuantFilterFieldKey, QuantFilterValueInput>

export interface QuantFilterThreshold {
  gt: number | null
  lt: number | null
}

export type QuantFilterApplied = Partial<Record<QuantFilterFieldKey, QuantFilterThreshold>>

export interface QuantDailyIndicatorSnapshot {
  tradeDate: string
  close: number | null
  high: number | null
  low: number | null
  values: Partial<Record<QuantFilterFieldKey, number | null>>
}

export type QuantHighlightColor = 'blue' | 'red' | 'green' | 'purple' | 'amber'
export type QuantHighlightVariant = 'solid' | 'striped'

export interface QuantHighlightBand {
  tradeDate: string
  color: QuantHighlightColor
  fillColor?: string
  variant?: QuantHighlightVariant
  blueHitGroups?: number[]
  redHitGroups?: number[]
  riskDetails?: QuantRiskStrategyPoint | null
}

export interface QuantRiskComponent {
  label?: string
  value?: number | null
  percentile?: number | null
  absolute_threshold?: number | null
  percentile_threshold?: number | null
  direction?: 'high' | 'low'
  unit?: string
  matched?: boolean | null
  data_date?: string | null
  data_source?: string | null
  missing_reason?: string | null
}

export interface QuantRiskStrategyPoint {
  trade_date: string
  yellow_vulnerability: boolean | null
  yellow_score: number | null
  red_escalation: boolean | null
  red_score: number | null
  global_shock: boolean | null
  global_score: number | null
  global_mode: string | null
  components: Record<string, unknown>
}

export interface QuantChartOverlayLine {
  key: string
  label: string
  color: string
  data: Array<{ time: string; value: number | null }>
}

export interface QuantFilterDataset {
  chart: QuantChartPayload
  emotion: QuantLineSeries | null
  basis: {
    main: QuantLineSeries
    adjusted?: QuantLineSeries
    month: QuantLineSeries
  } | null
  breadth: QuantLineSeries | null
  vix: QuantLineSeries | null
  usVix: QuantLineSeries | null
  usFearGreed: QuantLineSeries | null
  usHedgeProxy: QuantLineSeries | null
  usPutCall: QuantLineSeries | null
  usTreasuryYield: {
    spread10y2y: QuantLineSeries
    spread10y3m: QuantLineSeries
  } | null
  usCreditSpread: QuantLineSeries | null
  fields: QuantFilterFieldMeta[]
  snapshots: QuantDailyIndicatorSnapshot[]
}

export type QuantStrategyType = 'index' | 'stock' | 'etf'
export type QuantStrategyEngine = 'snapshot' | 'sequence' | 'risk'
export type QuantTargetMarket = 'cn' | 'hk' | 'us'
export type QuantExecutionPriceMode = 'next_open' | 'next_close' | 'next_best'
export type QuantConflictMode = 'sell_first' | 'buy_first' | 'skip'
export type QuantSignalColor = 'blue' | 'red'
export type QuantBollFilterKey = 'boll-upper' | 'boll-middle' | 'boll-lower'
export type QuantRuleOperator = 'gt' | 'gte' | 'lt' | 'lte' | 'episode_start'
export type QuantRuleTargetKey = `field:${QuantFilterFieldKey}` | 'boll:close' | 'boll:intraday'

export interface QuantSavedBollFilter {
  gt: QuantBollFilterKey | null
  lt: QuantBollFilterKey | null
  intraday_gt: QuantBollFilterKey | null
  intraday_lt: QuantBollFilterKey | null
}

export interface QuantRuleConditionDraft {
  id: string
  target: QuantRuleTargetKey | ''
  operator: QuantRuleOperator
  value: string
  track: QuantBollFilterKey | ''
}

export interface QuantRuleGroupDraft {
  id: string
  conditions: QuantRuleConditionDraft[]
}

export interface QuantNumericRuleCondition {
  type: 'numeric'
  field: QuantFilterFieldKey
  operator: QuantRuleOperator
  value: number
}

export interface QuantBollRuleCondition {
  type: 'boll'
  mode: 'close' | 'intraday'
  operator: QuantRuleOperator
  track: QuantBollFilterKey
}

export type QuantRuleCondition = QuantNumericRuleCondition | QuantBollRuleCondition

export interface QuantRuleGroup {
  conditions: QuantRuleCondition[]
}

export type QuantFilterGroupSet = QuantRuleGroup[]

export type QuantSequenceSeriesKey =
  | 'market-breadth-up-pct'
  | 'market-emotion'
  | 'market-qvix'
  | 'market-basis-main'
  | 'target-up-pct'
  | 'target-down-pct'
  | 'target-high-new-high'
  | 'target-close-new-high'
  | 'target-ma-bias-1'
  | 'target-ma-bias-2'
  | 'target-ma-bias-3'
  | 'target-ma-bias-4'
export type QuantSequenceOperator = 'gt' | 'gte' | 'lt' | 'lte'
export type QuantSequenceMode = 'single_target' | 'market_scan'
export type QuantScanBoardFilter = 'main' | 'chinext' | 'star' | 'bse'
export type QuantScanPriceBasis = 'open' | 'close'
export type QuantScanSellTriggerTarget =
  | 'ma-1'
  | 'ma-2'
  | 'ma-3'
  | 'ma-4'
  | 'boll-upper'
  | 'boll-middle'
  | 'boll-lower'
export type QuantScanSellReason = 'offset' | 'trigger' | 'fallback_end'

export interface QuantSequenceConditionDraft {
  id: string
  series_key: QuantSequenceSeriesKey | ''
  operator: QuantSequenceOperator
  threshold: string
  consecutive_days: string
}

export interface QuantSequenceGroupDraft {
  id: string
  conditions: QuantSequenceConditionDraft[]
}

export interface QuantSequenceCondition {
  series_key: QuantSequenceSeriesKey
  operator: QuantSequenceOperator
  threshold: number
  consecutive_days: number
}

export interface QuantSequenceGroup {
  conditions: QuantSequenceCondition[]
}

export type QuantSequenceGroupSet = QuantSequenceGroup[]

export interface QuantScanSellTriggerConfig {
  enabled: boolean
  operator: QuantSequenceOperator
  target: QuantScanSellTriggerTarget
}

export interface QuantResearchOptionTemplate {
  enabled: boolean
  report_generated_at?: string | null
  direction_mode: 'dynamic'
  product_code: string
  product_name: string
  exchange: 'SSE' | 'SZSE' | 'CFFEX'
  option_type: 'CALL' | 'PUT'
  strategy_type: 'long_call' | 'long_put'
  expiry_bucket: 'current' | 'next' | 'quarter_1' | 'quarter_2'
  expiry_bucket_label: string
  moneyness: 'itm_1' | 'itm_2' | 'itm_3' | 'atm' | 'otm_1' | 'otm_2' | 'otm_3'
  moneyness_label: string
  holding_days: number
  slippage: number
  initial_capital: number
  contracts_per_trade: number
}

export interface QuantScanTradeConfig {
  initial_capital: number
  buy_amount_per_event: number
  buy_offset_trading_days: number
  sell_offset_trading_days: number
  buy_price_basis: QuantScanPriceBasis
  sell_price_basis: QuantScanPriceBasis
  sell_trigger?: QuantScanSellTriggerConfig | null
  board_filters?: QuantScanBoardFilter[]
}

export interface QuantScanEvent {
  event_id: string
  target_type: QuantStrategyType
  target_code: string
  target_name: string
  signal_date: string
  buy_date: string | null
  sell_date: string | null
  sell_trigger_date?: string | null
  sell_reason?: QuantScanSellReason | null
  hit_buy_groups: number[]
  tradable: boolean
  disabled_reason: string | null
  board: string | null
  lot_rule: string | null
  buy_price: number | null
  sell_price: number | null
  planned_quantity: number | null
  planned_buy_amount: number | null
  selected?: boolean | null
  executed?: boolean | null
  skip_reason?: string | null
  actual_quantity?: number | null
  actual_buy_amount?: number | null
  actual_sell_amount?: number | null
  pnl_amount?: number | null
  return_pct?: number | null
}

export interface QuantSequenceSnapshot {
  tradeDate: string
  values: Partial<Record<QuantSequenceSeriesKey, number | null>>
}

export interface QuantStrategyConfig {
  id: number
  name: string
  notes: string
  strategy_engine: QuantStrategyEngine
  sequence_mode: QuantSequenceMode
  strategy_type: QuantStrategyType
  target_market: QuantTargetMarket
  target_code: string
  target_name: string
  indicator_params: QuantIndicatorParams
  buy_sequence_groups: QuantSequenceGroupSet
  sell_sequence_groups: QuantSequenceGroupSet
  scan_trade_config: QuantScanTradeConfig
  research_option_template: QuantResearchOptionTemplate | null
  blue_filter_groups: QuantFilterGroupSet
  red_filter_groups: QuantFilterGroupSet
  blue_filters: QuantFilterApplied
  red_filters: QuantFilterApplied
  blue_boll_filter: QuantSavedBollFilter
  red_boll_filter: QuantSavedBollFilter
  signal_buy_color: QuantSignalColor
  signal_sell_color: QuantSignalColor
  purple_conflict_mode: QuantConflictMode
  start_date: string | null
  scan_start_date: string | null
  scan_end_date: string | null
  buy_position_pct: number
  sell_position_pct: number
  execution_price_mode: QuantExecutionPriceMode
  created_at: string | null
  updated_at: string | null
}

export interface QuantStrategyPayload {
  name: string
  notes: string
  strategy_engine: QuantStrategyEngine
  sequence_mode: QuantSequenceMode
  strategy_type: QuantStrategyType
  target_market: QuantTargetMarket
  target_code: string
  target_name: string
  indicator_params: QuantIndicatorParams
  buy_sequence_groups: QuantSequenceGroupSet
  sell_sequence_groups: QuantSequenceGroupSet
  scan_trade_config: QuantScanTradeConfig
  research_option_template?: QuantResearchOptionTemplate | null
  blue_filter_groups: QuantFilterGroupSet
  red_filter_groups: QuantFilterGroupSet
  blue_filters: QuantFilterApplied
  red_filters: QuantFilterApplied
  blue_boll_filter: QuantSavedBollFilter
  red_boll_filter: QuantSavedBollFilter
  signal_buy_color: QuantSignalColor
  signal_sell_color: QuantSignalColor
  purple_conflict_mode: QuantConflictMode
  start_date: string | null
  scan_start_date: string | null
  scan_end_date: string | null
  buy_position_pct: number
  sell_position_pct: number
  execution_price_mode: QuantExecutionPriceMode
}

export interface QuantStrategyTargetChartResponse {
  target_type: QuantStrategyType
  target_market: QuantTargetMarket
  target_code: string
  target_name: string
  candles: KlineCandle[]
  highlight_bands: QuantHighlightBand[]
  risk_strategy_points: QuantRiskStrategyPoint[]
  data_coverage?: { start_date: string | null; incomplete_days: number; as_of_time: string } | null
}

export interface QuantEquityCurvePoint {
  trade_date: string
  nav: number
  benchmark_nav: number | null
  signal: string | null
  close_price: number | null
  position_value?: number | null
  position_pct: number
  position_bucket: 'flat' | 'light' | 'medium' | 'heavy' | 'full' | null
}

export type QuantOptionTradeStatus = 'completed' | 'pending' | 'direction_mismatch' | 'not_listed' | 'unavailable'

export interface QuantOptionTrade {
  signal_date: string
  product_code: string
  product_name: string
  exchange: 'SSE' | 'SZSE' | 'CFFEX'
  option_type: 'CALL' | 'PUT'
  expiry_bucket: QuantResearchOptionTemplate['expiry_bucket']
  expiry_bucket_label: string
  moneyness: QuantResearchOptionTemplate['moneyness']
  moneyness_label: string
  holding_days: number
  direction_reason: string
  prior_20d_return_pct: number | null
  prior_40d_return_pct: number | null
  contract_code: string | null
  contract_month: string | null
  contract_month_label: string | null
  strike_price: number | null
  contract_unit: number | null
  contract_quantity: number | null
  buy_date: string | null
  buy_price: number | null
  buy_amount: number | null
  sell_date: string | null
  sell_price: number | null
  sell_amount: number | null
  profit_per_contract: number | null
  return_pct: number | null
  status: QuantOptionTradeStatus
  status_reason: string
}

export interface QuantOptionTradeSummary {
  signal_count: number
  completed_count: number
  pending_count: number
  direction_mismatch_count: number
  not_listed_count: number
  unavailable_count: number
}

export interface QuantPositionPair {
  buy_position_pct: number
  sell_position_pct: number
  cumulative_return_pct?: number | null
}

export interface QuantPositionOptimizationTarget {
  value_pct: number
  combinations: QuantPositionPair[]
}

export interface QuantPositionOptimizationResult {
  max_total_return: QuantPositionOptimizationTarget
  min_drawdown: QuantPositionOptimizationTarget
}

export interface QuantEquityCurveResponse {
  strategy: QuantStrategyConfig
  engine_version?: string | null
  cumulative_return_pct: number
  annualized_return_pct: number
  max_drawdown_pct: number
  points: QuantEquityCurvePoint[]
  position_optimization: QuantPositionOptimizationResult
}

export interface QuantOptionTradeResult {
  template: QuantResearchOptionTemplate
  trades: QuantOptionTrade[]
  summary: QuantOptionTradeSummary
  initial_capital: number
  cumulative_return_pct: number
  annualized_return_pct: number
  max_drawdown_pct: number
  points: QuantEquityCurvePoint[]
}

export interface QuantSequenceScanPreviewResponse {
  scan_result_id: string
  strategy_type: QuantStrategyType
  matched_events: QuantScanEvent[]
  matched_event_count: number
  tradable_event_count: number
  total_event_count: number
  page: number
  page_size: number
}

export interface QuantScanResultRef {
  scan_result_id: string
  strategy_type: QuantStrategyType
}

export interface QuantScanEventPage {
  scan_result_id: string
  strategy_type: QuantStrategyType
  matched_events: QuantScanEvent[]
  matched_event_count: number
  tradable_event_count: number
  total_event_count: number
  page: number
  page_size: number
}

export interface QuantScanTargetHits {
  scan_result_id: string
  target_code: string
  target_name: string
  hit_dates: string[]
  sell_trigger_dates: string[]
}

export interface QuantScanBacktestSelection {
  use_all_events: boolean
  excluded_event_ids: string[]
}

export interface QuantSequenceScanBacktestSummary {
  matched_event_count: number
  tradable_event_count: number
  selected_event_count: number
  executed_event_count: number
  skipped_event_count: number
}

export interface QuantSequenceScanBacktestResponse {
  engine_version?: string
  scan_result_id: string
  strategy_type: QuantStrategyType
  matched_events: QuantScanEvent[]
  total_event_count: number
  page: number
  page_size: number
  cumulative_return_pct: number
  annualized_return_pct: number
  max_drawdown_pct: number
  points: QuantEquityCurvePoint[]
  summary: QuantSequenceScanBacktestSummary
}

export interface QuantTargetOption {
  code: string
  name: string
}
