// Generated from FIT OpenAPI. Run python -m app.schemas.generate_types in backend.

export type AshareOutlookReport = {
  "version": string
  "title": string
  "as_of_at": string
  "market_date": string
  "research_only": true
  "live": false
  "indexes": Array<Record<string, unknown>>
  "sections": Array<Record<string, unknown>>
  "summary": Array<Record<string, unknown>>
  "sources": Array<Record<string, unknown>>
  "provenance": Record<string, unknown>
  [key: string]: unknown
}

export type BankLiquidityDashboard = {
  "start_date": string
  "end_date": string
  "latest": Record<string, unknown> | null
  "daily_points": Array<Record<string, unknown>>
  "monthly_tool_points": Array<Record<string, unknown>>
  "coverage": Record<string, string | null>
  "methodology": Record<string, string>
}

export type CollectionOption = {
  "collector_key": string
  "aliases": Array<string>
  "label": string
  "description": string
  "group": string
  "creatable": boolean
  "market_scope": "cn_stock" | "hk_index" | "us_index"
  "target_type": "stock" | "index" | null
  "requires_target": boolean
  "fixed_target_code": string | null
  "fixed_target_name": string | null
  "schedule_kind": "manual" | "calendar" | "weekday" | "trading_day"
  "poll_end_time": string | null
  "poll_interval_minutes": number | null
  "poll_inside_run": boolean
  "manual_emotions": boolean
}

export type Csi1000FuturesReport = {
  "waves": Array<Record<string, unknown>>
  "generated_at"?: string
  "title"?: string
  "data_range"?: FuturesRange
  "methodology"?: Record<string, unknown>
  "sample"?: Record<string, unknown>
  "index_candles"?: Array<Record<string, unknown>>
  [key: string]: unknown
}

export type DeletedResult = {
  "id": number
  "status": "deleted"
}

export type DouyinEmotionValues = {
  "sz50_emotion": number
  "hs300_emotion": number
  "zz500_emotion": number
  "zz1000_emotion": number
}

export type ForexCollectResult = {
  "status": string
  "requested_at": string
  "message"?: string
  "symbol_code"?: string
  "symbol_name"?: string | null
  "refresh_mode"?: string
  "rows_fetched"?: number
  "upserted_rows"?: number
  "earliest_trade_date"?: string | null
  "latest_trade_date"?: string | null
  "upstream_response"?: Record<string, unknown>
  [key: string]: unknown
}

export type FuturesRange = {
  "start": string
  "end": string
  [key: string]: unknown
}

export type MacroDashboard = {
  "start_date": string
  "end_date": string
  "latest": Record<string, unknown> | null
  "points": Array<Record<string, unknown>>
  "methodology": Record<string, string>
}

export type MacroEvidenceResponse = {
  "as_of_at": string
  "timezone": "Asia/Shanghai"
  "research_only": true
  "model_approved": false
  "macro_evidence": Array<Record<string, unknown>>
  "derived_evidence": Array<Record<string, unknown>>
  "archive_macro_evidence": Array<Record<string, unknown>>
  "missing_macro": Array<string>
  "stale_macro": Array<string>
  "macro_complete": boolean
}

export type ManualDouyinEmotionPayload = {
  "sz50_emotion": number
  "hs300_emotion": number
  "zz500_emotion": number
  "zz1000_emotion": number
  "emotion_date": string
}

export type ManualDouyinEmotionResult = {
  "emotion_date": string
  "values": DouyinEmotionValues
  "run": ScheduledTaskRunResponse
  "summary": string
}

export type QualityCheck = {
  "id": number
  "task_id": number
  "task_name": string
  "collector_key": string
  "run_id": number | null
  "run_status": string | null
  "recovery_of_id": number | null
  "recheck_of_id": number | null
  "target_date": string
  "checked_at": string
  "origin": "run" | "recovery" | "recheck" | "replay" | "close"
  "rule_version": string
  "status": "complete" | "incomplete" | "missing" | "unverified"
  "upstream_partial": boolean
  "source_count": number
  "complete_sources": number
  "gap_count": number
  "resolved_by_id": number | null
  "sources"?: Array<QualitySource> | null
}

export type QualityGap = {
  "contract": string
  "missing": number | null
  "ranges": Array<string>
  "reason": string
}

export type QualityHistory = {
  "items": Array<QualityCheck>
  "has_more": boolean
}

export type QualitySource = {
  "key": string
  "label": string
  "kind": "raw" | "vix" | "daily"
  "status": "complete" | "incomplete" | "missing" | "unverified"
  "actual_date": string | null
  "available_at"?: string | null
  "updated_at"?: string | null
  "expected": number | null
  "actual": number
  "expected_contracts": number | null
  "complete_contracts": number | null
  "gaps": Array<QualityGap>
  "note": string
  "resolved_by_id"?: number | null
}

export type ScheduledTaskRunResponse = {
  "id": number
  "scheduled_task_id": number
  "trigger_type": string
  "status": string
  "celery_task_id"?: string | null
  "scheduled_for": string
  "started_at"?: string | null
  "finished_at"?: string | null
  "summary"?: string
  "error_message"?: string
  "created_at"?: string | null
  "target_date"?: string | null
  "queue_name"?: string | null
  "delivery_state"?: string | null
  "attempt_count"?: number | null
  "next_attempt_at"?: string | null
  "recovery_of_id"?: number | null
  "mail_state"?: string | null
  "wechat_state"?: string | null
}

export type TaskStatusResult = {
  "task_id": string
  "state": string
  "result": unknown
  "traceback": string | null
}

export type TaskSubmitResult = {
  "task_id": string
  "status": "submitted" | "deduplicated"
}

export type VixOptionAnalysisReport = {
  "generated_at"?: string
  "methodology"?: Record<string, unknown>
  "index_summaries": Array<Record<string, unknown>>
  "events"?: Array<Record<string, unknown>>
  "top_combinations"?: Array<Record<string, unknown>>
  [key: string]: unknown
}

export type VixOptionContractCandle = {
  "trade_date": string
  "open": number
  "high": number
  "low": number
  "close": number
  "volume": number | null
  "turnover": number | null
  "open_interest": number | null
}

export type VixOptionContractKline = {
  "exchange": string
  "contract_code": string
  "underlying_code": string | null
  "candles": Array<VixOptionContractCandle>
}
