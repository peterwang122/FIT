import { http } from './client'

type QualityStatus = 'complete' | 'incomplete' | 'unverified' | 'missing'

export interface QualitySource {
  key: string
  label: string
  kind: 'raw' | 'vix' | 'daily'
  status: QualityStatus
  actual_date: string | null
  available_at: string | null
  updated_at: string | null
  expected: number | null
  actual: number
  expected_contracts: number | null
  complete_contracts: number | null
  gaps: { contract: string; missing: number | null; ranges: string[]; reason: string }[]
  note: string
  resolved_by_id: number | null
}

export interface QualityCheck {
  id: number
  task_id: number
  task_name: string
  collector_key: string
  run_id: number | null
  run_status: string | null
  recovery_of_id: number | null
  recheck_of_id: number | null
  target_date: string
  checked_at: string
  origin: 'run' | 'recovery' | 'recheck' | 'replay' | 'close'
  rule_version: string
  status: QualityStatus
  upstream_partial: boolean
  source_count: number
  complete_sources: number
  gap_count: number
  resolved_by_id: number | null
  sources?: QualitySource[] | null
}

interface ApiResponse<T> {
  code: number
  message: string
  data: T
}

export async function fetchQualityHistory(targetDate: string, beforeId?: number, signal?: AbortSignal) {
  const { data } = await http.get<ApiResponse<{ items: QualityCheck[]; has_more: boolean }>>('/tasks/quality', {
    params: { limit: 20, target_date: targetDate || undefined, before_id: beforeId },
    signal,
  })
  return data.data
}

export async function fetchQualityCheck(id: number, signal?: AbortSignal) {
  const { data } = await http.get<ApiResponse<QualityCheck>>(`/tasks/quality/${id}`, { signal })
  return data.data
}

export async function recheckQuality(id: number) {
  const { data } = await http.post<ApiResponse<QualityCheck>>(`/tasks/quality/${id}/recheck`)
  return data.data
}
