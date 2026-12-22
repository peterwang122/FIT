import type { CollectionOption, ScheduledTask, TaskMarketScope } from '../types/tasks'

// Aliases only describe old records. Editing always requires an exact public
// key, and the client must understand its target picker and scheduling policy.
export function editableOptions(catalog: CollectionOption[]) {
  return catalog.filter(option =>
    option.creatable === true &&
    ['manual', 'calendar', 'weekday', 'trading_day'].includes(option.schedule_kind) &&
    ['cn_stock', 'hk_index', 'us_index'].includes(option.market_scope) &&
    (option.requires_target
      ? option.target_type === 'stock'
      : option.requires_target === false && (option.target_type === null ||
        (option.target_type === 'index' && option.fixed_target_code))),
  )
}

export function groupCollectionOptions(options: CollectionOption[]) {
  const groups = new Map<string, CollectionOption[]>()
  for (const item of options) {
    if (!groups.has(item.group)) groups.set(item.group, [])
    groups.get(item.group)!.push(item)
  }
  return Array.from(groups, ([group, options]) => ({ group, options }))
}

export function findCollection(catalog: CollectionOption[], key: string | null) {
  if (!key) return undefined
  return catalog.find(option => option.collector_key === key)
    ?? catalog.find(option => option.aliases?.includes(key))
}

function formatMarketScope(scope: TaskMarketScope) {
  if (scope === 'hk_index') return '港股交易日'
  if (scope === 'us_index') return '美股交易日'
  return 'A股交易日'
}

export function formatCollectionSchedule(option?: CollectionOption) {
  if (option?.schedule_kind === 'manual') return '仅手动'
  if (option?.schedule_kind === 'calendar') return '自然日'
  if (option?.schedule_kind === 'weekday') return '周一至周五'
  if (option?.schedule_kind === 'trading_day') return formatMarketScope(option.market_scope)
  return '调度规则未知'
}

export function formatTaskScheduleScope(task: ScheduledTask, catalog: CollectionOption[]) {
  if (task.manual_only) return '仅手动'
  return task.task_type === 'collection'
    ? formatCollectionSchedule(findCollection(catalog, task.collector_key))
    : formatMarketScope(task.market_scope)
}
