import { http } from './client'

import type { QualityCheck, QualityHistory } from '../types/api.generated'

export type { QualityCheck, QualitySource } from '../types/api.generated'

interface ApiResponse<T> {
  code: number
  message: string
  data: T
}

export async function fetchQualityHistory(targetDate: string, beforeId?: number, signal?: AbortSignal) {
  const { data } = await http.get<ApiResponse<QualityHistory>>('/tasks/quality', {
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
