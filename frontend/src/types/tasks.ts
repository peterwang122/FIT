import type { QuantStrategyType } from './quant'

export type ScheduledTaskType = 'collection' | 'notification'
export type ScheduledTaskRunStatus = 'queued' | 'running' | 'success' | 'partial' | 'failed' | 'skipped' | 'missed' | 'review'
export type ScheduledTaskTriggerType = 'schedule' | 'manual' | 'recovery' | 'missed'
export type TaskDeliveryState = 'pending' | 'publishing' | 'published' | 'running' | 'waiting' | 'finished' | 'review'
export type TaskMarketScope = 'cn_stock' | 'hk_index' | 'us_index'
export type RootVisibleStrategyTypeFilter = QuantStrategyType | 'all'

export interface CollectionOption {
  collector_key: string
  aliases: string[]
  label: string
  description: string
  group: string
  creatable: boolean
  market_scope: TaskMarketScope
  target_type: 'stock' | 'index' | null
  requires_target: boolean
  fixed_target_code: string | null
  fixed_target_name: string | null
  schedule_kind: 'manual' | 'calendar' | 'weekday' | 'trading_day'
  poll_end_time: string | null
  poll_interval_minutes: number | null
  poll_inside_run: boolean
  manual_emotions: boolean
}

export interface ScheduledTask {
  id: number
  owner_user_id: number
  task_type: ScheduledTaskType
  market_scope: TaskMarketScope
  // Older or newer servers may return keys that this client cannot edit.
  collector_key: string | null
  collection_label: string | null
  manual_only: boolean
  name: string
  enabled: boolean
  schedule_time: string
  target_type: 'stock' | 'index' | null
  target_code: string | null
  target_name: string | null
  stock_code: string | null
  stock_name: string | null
  strategy_ids: number[]
  strategy_names: string[]
  target_email: string | null
  next_run_at: string | null
  last_run_at: string | null
  last_run_status: string
  last_run_summary: string
  last_error_message: string
  delivery_anomaly?: {
    count: number
    oldest_run_id: number
    oldest_queued_at: string
  } | null
  created_at: string | null
  updated_at: string | null
}

export interface ScheduledTaskRun {
  id: number
  scheduled_task_id: number
  trigger_type: ScheduledTaskTriggerType
  status: ScheduledTaskRunStatus
  celery_task_id: string | null
  scheduled_for: string
  target_date?: string | null
  queue_name?: string | null
  delivery_state?: TaskDeliveryState | null
  attempt_count?: number | null
  next_attempt_at?: string | null
  recovery_of_id?: number | null
  mail_state?: string | null
  wechat_state?: string | null
  started_at: string | null
  finished_at: string | null
  summary: string
  error_message: string
  created_at: string | null
}

export interface TaskPayload {
  name: string
  task_type: ScheduledTaskType
  market_scope?: TaskMarketScope
  schedule_time: string
  enabled: boolean
  collector_key?: string | null
  target_type?: 'stock' | 'index' | null
  target_code?: string | null
  target_name?: string | null
  stock_code?: string | null
  strategy_ids?: number[]
}

export interface TaskTogglePayload {
  enabled: boolean
}

export interface ManualDouyinEmotionPayload {
  emotion_date: string
  sz50_emotion: number
  hs300_emotion: number
  zz500_emotion: number
  zz1000_emotion: number
}

export interface ManualDouyinEmotionResult {
  emotion_date: string
  values: Omit<ManualDouyinEmotionPayload, 'emotion_date'>
  run: ScheduledTaskRun
  summary: string
}

export interface RootVisibleStrategy {
  id: number
  name: string
  notes: string
  strategy_type: QuantStrategyType
  target_code: string
  target_name: string
  start_date: string | null
  updated_at: string | null
  owner_user_id: number
  owner_username: string
  owner_nickname: string
  owner_role: 'user'
}

export interface RootVisibleStrategyQuery {
  keyword?: string
  user_id?: number | null
  username?: string
  strategy_type?: RootVisibleStrategyTypeFilter
}
