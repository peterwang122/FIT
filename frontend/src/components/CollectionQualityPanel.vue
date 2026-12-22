<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { fetchQualityCheck, fetchQualityHistory, recheckQuality, type QualityCheck } from '../api/quality'

const statuses = { complete: '完整', incomplete: '不完整', missing: '缺失', unverified: '未核验' }
const origins = { run: '运行后核验', recovery: '补采后核验', recheck: '手动复核', replay: '历史回放', close: '盘后复核' }
const kinds = { raw: '原始行情', vix: 'VIX', daily: '日线' }
const runStatuses: Record<string, string> = {
  queued: '等待执行', running: '运行中', success: '成功', partial: '部分完成',
  failed: '失败', skipped: '已跳过', review: '待核查', missed: '漏调度',
}

const expanded = ref(false)
const targetDate = ref('')
const history = ref<QualityCheck[]>([])
const hasMore = ref(false)
const loading = ref(false)
const historyError = ref('')
const selectedId = ref<number | null>(null)
const detail = ref<QualityCheck | null>(null)
const detailError = ref('')
const rechecking = ref<number | null>(null)
const recheckError = ref('')
const search = ref('')
const detailHeading = ref<HTMLElement>()
const listHeading = ref<HTMLElement>()
let listRequest: AbortController | undefined
let detailRequest: AbortController | undefined
let filterVersion = 0

const summary = computed(() => {
  const items = history.value
  if (!items.length) {
    if (loading.value) return '正在加载核验记录…'
    return historyError.value || '暂无核验记录'
  }
  const complete = items.filter(item => item.status === 'complete').length
  const unknown = items.filter(item => item.status === 'unverified').length
  return `已加载 ${items.length} 条 · 完整 ${complete} · 不完整或缺失 ${items.length - complete - unknown} · 未核验 ${unknown}`
})

const sources = computed(() => {
  const items = detail.value?.sources ?? []
  const query = search.value.trim().toLowerCase()
  if (!query) return items
  return items.flatMap(item => {
    if (`${item.label} ${item.key} ${kinds[item.kind]}`.toLowerCase().includes(query)) return [item]
    const gaps = item.gaps.filter(gap => gap.contract.toLowerCase().includes(query))
    return gaps.length ? [{ ...item, gaps }] : []
  })
})

function timestamp(value: string | null | undefined) {
  return value?.replace('T', ' ').replace(/\.\d+/, '') || '未确认'
}

function showDetail(check: QualityCheck) {
  selectedId.value = check.id
  detail.value = check
  search.value = ''
  detailError.value = recheckError.value = ''
}

async function selectCheck(id: number, moveFocus = true) {
  detailRequest?.abort()
  const request = new AbortController()
  detailRequest = request
  selectedId.value = id
  detail.value = null
  detailError.value = recheckError.value = ''
  if (moveFocus) void nextTick(() => detailHeading.value?.focus())
  try {
    const check = await fetchQualityCheck(id, request.signal)
    if (!request.signal.aborted) showDetail(check)
  } catch {
    if (!request.signal.aborted) detailError.value = '无法加载这条核验记录。'
  }
}

async function loadHistory(append = false) {
  if (append && (loading.value || !hasMore.value)) return
  listRequest?.abort()
  const request = new AbortController()
  listRequest = request
  if (!append) {
    filterVersion++
    detailRequest?.abort()
    selectedId.value = detail.value = null
    history.value = []
    hasMore.value = false
  }
  historyError.value = ''
  loading.value = true
  try {
    const cursor = history.value[history.value.length - 1]?.id
    const page = await fetchQualityHistory(targetDate.value, cursor, request.signal)
    if (request.signal.aborted) return
    history.value = [...history.value, ...page.items]
    hasMore.value = page.has_more && page.items.length > 0
    if (expanded.value && selectedId.value == null && history.value.length) {
      await selectCheck(history.value[0].id, false)
    }
  } catch {
    if (!request.signal.aborted) historyError.value = '核验记录加载失败，请重试。'
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

function togglePanel() {
  expanded.value = !expanded.value
  if (expanded.value && history.value.length && selectedId.value == null) {
    void selectCheck(history.value[0].id, false)
  }
}

async function recheck() {
  const original = detail.value
  if (!original || rechecking.value != null) return
  const version = filterVersion
  rechecking.value = original.id
  recheckError.value = ''
  try {
    const result = await recheckQuality(original.id)
    if (version !== filterVersion) return
    // Preserve the historical snapshot and the user's selection if they moved on.
    history.value.unshift(result)
    if (detail.value === original) showDetail(result)
  } catch {
    if (detail.value === original) recheckError.value = '未收到复核结果，请先刷新记录确认。'
  } finally {
    rechecking.value = null
  }
}

onMounted(() => loadHistory())
onBeforeUnmount(() => {
  filterVersion++
  listRequest?.abort()
  detailRequest?.abort()
})
</script>

<template>
  <section class="card quality" aria-label="采集质量中心">
    <h3>
      <button class="toggle" type="button" :aria-expanded="expanded" aria-controls="quality-body" @click="togglePanel">
        <span>采集质量中心</span>
        <span class="muted" aria-live="polite">{{ targetDate || '全部目标日' }} · {{ summary }}</span>
        <span class="link">{{ expanded ? '收起' : '查看记录' }} {{ expanded ? '−' : '+' }}</span>
      </button>
    </h3>
    <div v-if="expanded" id="quality-body">
      <div class="compact-toolbar filters">
        <label>目标日 <input v-model="targetDate" type="date" @change="loadHistory()" /></label>
        <button type="button" class="link" :disabled="!targetDate" @click="targetDate = ''; loadHistory()">全部日期</button>
        <button type="button" class="btn" :disabled="loading" @click="loadHistory()">刷新记录</button>
        <span class="muted">复核只读取已入库数据，保留原执行结果。</span>
      </div>
      <div class="columns">
        <section class="history">
          <h4 ref="listHeading" tabindex="-1">核验历史</h4>
          <div class="history-list" :aria-busy="loading">
            <button v-for="item in history" :key="item.id" class="record" type="button"
                    :aria-pressed="selectedId === item.id" @click="selectCheck(item.id)">
              <span class="row"><strong>{{ item.task_name }}</strong>
                <span class="badge" :class="item.status">{{ statuses[item.status] }}</span>
              </span>
              <span>目标日 {{ item.target_date }} · {{ origins[item.origin] }}</span>
              <span class="muted">#{{ item.id }} · {{ timestamp(item.checked_at) }}
                <template v-if="item.resolved_by_id"> · 已补齐</template>
              </span>
            </button>
            <p v-if="loading" role="status" class="muted">加载中…</p>
            <p v-else-if="historyError" role="alert" class="banner-error">
              {{ historyError }} <button type="button" class="link" @click="loadHistory(hasMore)">重试</button>
            </p>
            <button v-else-if="hasMore" type="button" class="btn" @click="loadHistory(true)">加载更早记录</button>
            <p v-else-if="!history.length" class="muted">暂无核验记录。</p>
          </div>
        </section>
        <section v-if="selectedId != null" class="detail">
          <div class="row">
            <h4 ref="detailHeading" tabindex="-1">核验 #{{ selectedId }} · {{ detail?.task_name || '详情' }}</h4>
            <button class="link back" type="button" @click="listHeading?.focus()">返回历史</button>
          </div>
          <p v-if="detailError" role="alert" class="banner-error">
            {{ detailError }} <button type="button" class="link" @click="selectCheck(selectedId)">重试</button>
          </p>
          <p v-else-if="!detail" class="muted" role="status">正在查看数据源…</p>
          <template v-else>
            <div class="compact-toolbar" aria-live="polite">
              <strong>目标日 {{ detail.target_date }}</strong>
              <span class="badge" :class="detail.status">质量{{ statuses[detail.status] }}</span>
              <span>完整来源 {{ detail.complete_sources }}/{{ detail.source_count }} · 缺口 {{ detail.gap_count }}</span>
            </div>
            <p>
              执行{{ detail.run_id != null ? ` #${detail.run_id}` : '' }} ·
              {{ detail.run_status ? runStatuses[detail.run_status] || detail.run_status : '无执行状态' }}
              <span v-if="detail.recovery_of_id"> · 原执行 #{{ detail.recovery_of_id }}</span>
              <strong v-if="detail.upstream_partial" class="warning"> · 上游返回部分数据</strong>
            </p>
            <p class="muted">
              {{ origins[detail.origin] }} · {{ timestamp(detail.checked_at) }} · 规则 {{ detail.rule_version }}
              <button v-if="detail.recheck_of_id" class="link" type="button" @click="selectCheck(detail.recheck_of_id)">
                原核验 #{{ detail.recheck_of_id }}
              </button>
              <button v-if="detail.resolved_by_id" class="link" type="button" @click="selectCheck(detail.resolved_by_id)">
                补齐记录 #{{ detail.resolved_by_id }}
              </button>
            </p>
            <div class="compact-toolbar">
              <button class="btn primary" type="button" :disabled="rechecking != null" @click="recheck">
                {{ rechecking === detail.id ? '复核中…' : '复核入库数据' }}
              </button>
              <span class="muted">只查库，不触发补采。</span>
            </div>
            <p v-if="recheckError" class="banner-error" role="alert">{{ recheckError }}</p>
            <input v-if="detail.sources?.length" v-model="search" type="search" aria-label="筛选来源或合约"
                   placeholder="筛选来源或合约代码" />
            <div :key="detail.id" class="sources" tabindex="0" role="region" aria-label="来源与缺口">
              <p v-if="!sources.length" class="muted">{{ search ? '没有匹配的来源或合约。' : '暂无来源明细。' }}</p>
              <article v-for="source in sources" :key="source.key">
                <div class="row">
                  <strong>{{ source.label }} · {{ kinds[source.kind] }}</strong>
                  <span class="badge" :class="source.status">{{ statuses[source.status] }}</span>
                </div>
                <p>实际日期 {{ source.actual_date || '未确认' }}
                  <template v-if="source.kind !== 'daily'"> · 行情覆盖至 {{ timestamp(source.available_at) }}</template>
                  · 库内最后更新 {{ timestamp(source.updated_at) }}
                </p>
                <p>实有 {{ source.actual }}<template v-if="source.expected != null"> / 应有 {{ source.expected }}</template>
                  <template v-if="source.expected"> · 完整率 {{ (100 * source.actual / source.expected).toFixed(2) }}%</template>
                  <template v-if="source.expected_contracts != null || source.complete_contracts != null">
                    · 完整合约 {{ source.complete_contracts ?? '未知' }}/{{ source.expected_contracts ?? '未知' }}
                  </template>
                </p>
                <p v-if="source.note" class="muted">{{ source.note }}</p>
                <button v-if="source.resolved_by_id" type="button" class="link" @click="selectCheck(source.resolved_by_id)">
                  查看来源补齐记录 #{{ source.resolved_by_id }}
                </button>
                <details v-if="source.gaps.length" :open="!!search">
                  <summary>查看缺口（{{ source.gaps.length }} 条）</summary>
                  <ul>
                    <li v-for="(gap, index) in source.gaps" :key="index">
                      <strong>{{ gap.contract || '来源' }}</strong>
                      <template v-if="gap.missing != null">
                        · 缺 {{ gap.missing }}{{ source.kind === 'daily' ? ' 项' : ' 分钟' }}
                        <template v-if="source.expected && source.expected_contracts">
                          · 合约完整率 {{ (100 * (1 - gap.missing * source.expected_contracts / source.expected)).toFixed(2) }}%
                        </template>
                      </template>
                      {{ gap.reason }}
                      <p v-if="gap.ranges.length">{{ gap.ranges.join('、') }}</p>
                    </li>
                  </ul>
                </details>
              </article>
            </div>
          </template>
        </section>
      </div>
    </div>
  </section>
</template>

<style scoped>
.quality { container-type: inline-size; min-width: 0; font-size: 13px; line-height: 1.55; overflow-wrap: anywhere; }
h3, h4, p { margin: 0; }
h4 { font-size: 15px; }
.toggle, .row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 12px; }
button, input { color: inherit; font: inherit; }
button, summary { cursor: pointer; }
button:disabled { opacity: .55; cursor: default; }
button:focus-visible, input:focus-visible, summary:focus-visible, [tabindex]:focus-visible {
  outline: 2px solid #2563eb; outline-offset: -2px;
}
.toggle, .link { border: 0; background: none; padding: 0; }
.toggle { width: 100%; text-align: left; font-size: 18px; min-height: 36px; }
.toggle .muted { flex: 1 1 300px; font-weight: 400; }
.link, summary { color: #1d4ed8; font-size: 13px; min-height: 32px; padding: 6px 3px; font-weight: 600; }
.link:hover:not(:disabled), summary:hover { text-decoration: underline; }
.back { display: none; }
.btn, input { padding: 8px 12px; min-height: 38px; border-radius: 12px; }
input { border: 1px solid #cbd5e1; min-width: 0; max-width: 100%; background: white; }
.filters { border-top: 1px solid var(--card-border); margin: 12px 0; padding-top: 12px; }
.columns { display: grid; grid-template-columns: minmax(235px, .85fr) minmax(0, 1.65fr); gap: 16px; }
.history, .detail, .history-list, .sources, .record { display: grid; gap: 8px; min-width: 0; align-content: start; }
.history-list, .sources { max-height: min(460px, 55vh); overflow: auto; padding: 2px; }
.record, article { padding: 10px 12px; border: 1px solid var(--card-border); background: #f8fafc; border-radius: 14px; }
.record { text-align: left; gap: 2px; }
.record:hover, .record[aria-pressed=true] { border-color: #93b7ee; background: #eff6ff; }
.badge { padding: 2px 8px; border-radius: 12px; color: #475569; background: #e2e8f0; font-weight: 600; }
.complete { background: #dcfce7; color: #166534; }
.incomplete, .missing { background: #fef3c7; color: #92400e; }
.warning { color: #a23f10; }
ul { padding-left: 18px; margin: 0; }
li + li, article p { margin-top: 5px; }
@container (max-width: 720px) {
  .columns { grid-template-columns: minmax(0, 1fr); }
  .history-list { max-height: 230px; }
  .back { display: block; }
  .toggle .muted { order: 1; flex-basis: 100%; }
}
</style>
