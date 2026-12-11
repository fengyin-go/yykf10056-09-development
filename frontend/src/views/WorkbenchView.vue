<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              :title="actionHint(action)"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <p class="page-desc">{{ createHint }}</p>
        <label v-for="field in createFieldList" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="requiredCreateFields.includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>

    <div v-if="actionForm" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitActionForm">
        <h3>{{ actionForm.action }}：{{ actionForm.rowId }}</h3>
        <p class="page-desc">按实际作业情况填写，留空则沿用记录里的值。</p>
        <label v-for="field in actionForm.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="actionForm.values[field]" :data-testid="`action-input-${field}`" :placeholder="field" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="actionForm = null">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit">提交</button>
        </div>
      </form>
    </div>

    <section v-if="workflowEnabled" class="relay-board" data-testid="relay-board">
      <div class="relay-head">
        <h3>耕耘中断续办</h3>
        <label class="relay-field">
          <span>田块编号</span>
          <input v-model="ledgerField" data-testid="ledger-field" @change="reloadWorkflow" />
        </label>
      </div>
      <p v-if="actionLog" class="relay-log" data-testid="action-log">{{ actionLog }}</p>

      <h4>待办接续联</h4>
      <p v-if="!pendingItems.length" class="page-desc" data-testid="pending-empty">{{ pendingMessage || '没有待办的接续作业联' }}</p>
      <div v-else class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>接续联编号</th><th>原作业</th><th>原驾驶员</th><th>备机驾驶员</th>
            <th>状态</th><th>约定范围</th><th>现在可开工范围</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in pendingItems" :key="item.id" :data-testid="`pending-${item.id}`">
            <td>{{ item.接续联编号 }}</td>
            <td>{{ item.原作业编号 }}</td>
            <td>{{ item.原驾驶员 }}</td>
            <td>{{ item.备机驾驶员 }}</td>
            <td>{{ item.状态 }}</td>
            <td>{{ item.约定范围 }}</td>
            <td data-testid="pending-range">{{ item.可开工范围 }}（{{ item.可开工亩数 }} 亩）</td>
            <td class="row-actions">
              <button class="link" type="button" data-testid="pending-claim" @click="claimPending(item)">
                {{ item.状态 === '待签出' ? '签出接续联' : '凭联开工' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table></div>

      <h4>田块完成台账（按地段）</h4>
      <p v-if="!ledger || !ledger.segments.length" class="page-desc" data-testid="ledger-empty">
        {{ ledgerField }} 暂无已查实的完成地段
      </p>
      <template v-else>
        <p class="page-desc" data-testid="ledger-total">
          累计完成 {{ ledger.total }} 亩，范围冲突 {{ ledger.conflict_count }} 条
        </p>
        <div class="table-scroll"><table class="data-table">
          <thead>
            <tr><th>地段范围</th><th>记录类型</th><th>实际驾驶员</th><th>农机编号</th><th>核定亩数</th><th>计亩说明</th></tr>
          </thead>
          <tbody>
            <tr v-for="segment in ledger.segments" :key="segment.记录id" :data-testid="`segment-${segment.记录id}`">
              <td>{{ segment.作业范围 }}</td>
              <td>{{ segment.记录类型 }}</td>
              <td>{{ segment.实际驾驶员 }}</td>
              <td>{{ segment.农机编号 }}</td>
              <td>{{ segment.核定亩数 }}</td>
              <td><span :class="{ 'error-text': segment.是否冲突 }">{{ segment.计亩说明 }}</span></td>
            </tr>
          </tbody>
        </table></div>
      </template>
    </section>

    <div v-if="crossLinks.length" class="cross-module">
      <h3>跨模块联动</h3>
      <div class="cross-grid">
        <article v-for="link in crossLinks" :key="link.label" class="cross-card">
          <h4>{{ link.label }}</h4>
          <button class="btn small" data-testid="cross-fetch" type="button" @click="fetchCrossData(link.endpoint)">
            加载数据
          </button>
        </article>
      </div>
      <pre v-if="crossResult" class="cross-result" data-testid="cross-result">{{ formattedResult }}</pre>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadRelayPending,
  loadTillageLedger,
  moduleMeta,
  runAction as applyAction,
  CROSS_MODULE_MAP,
} from '@/api/backend-service'
import type { LedgerResult, RelayPendingItem } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const createFieldList = computed(() => [
  ...meta.fields.filter((field) => meta.createFields?.includes(field) || !meta.createFields),
  ...(meta.createFields ?? []).filter((field) => !meta.fields.includes(field)),
])
const requiredCreateFields = computed(() => createFieldList.value.slice(0, 3))
const createHint = computed(() =>
  meta.key === 'relay'
    ? '原作业编号可填耕耘记录的登记编号（如 TILL-0001）或 id；约定亩数不填时沿用原作业范围。'
    : '按字段填写后提交，保存为草稿再确认。',
)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(createFieldList.value.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function actionHint(action: string): string {
  const fields = meta.actionFields?.[action]
  if (!fields?.length) return action
  return `${action}：需填写 ${fields.join('、')}`
}

type ActionForm = {
  action: string
  rowId: number
  fields: string[]
  values: Record<string, string>
}

const actionForm = ref<ActionForm | null>(null)

function runAction(action: string, row: EntryRow) {
  const fields = meta.actionFields?.[action] ?? []
  if (!fields.length) {
    void submitAction(action, Number(row.id), {})
    return
  }
  actionForm.value = {
    action,
    rowId: Number(row.id),
    fields,
    values: Object.fromEntries(fields.map((field) => [field, String(row[field] ?? '')])),
  }
}

async function submitActionForm() {
  const form = actionForm.value
  if (!form) return
  const values = Object.fromEntries(
    Object.entries(form.values).filter(([, value]) => value.trim() !== ''),
  )
  actionForm.value = null
  await submitAction(form.action, form.rowId, values)
}

async function submitAction(action: string, rowId: number, values: Record<string, string>) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, rowId, action, values)
    if (!result.ok) throw new Error(result.message)
    actionLog.value = result.message
    await reload()
    await reloadWorkflow()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  await reload()
  await reloadWorkflow()
})

// ---- 耕耘中断续办 ----
const actionLog = ref('')
const pendingItems = ref<RelayPendingItem[]>([])
const pendingMessage = ref('')
const ledgerField = ref('FIEL-0001')
const ledger = ref<LedgerResult | null>(null)

const workflowEnabled = computed(() => ['tillage', 'relay'].includes(meta.key))

async function reloadWorkflow() {
  if (!workflowEnabled.value) return
  try {
    const pending = await loadRelayPending(ledgerField.value)
    pendingItems.value = pending.items
    pendingMessage.value = pending.message
    ledger.value = await loadTillageLedger(ledgerField.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '续办数据读取失败'
  }
}

async function claimPending(item: RelayPendingItem) {
  if (!item.可开工起亩 && item.可开工起亩 !== 0) return
  errorMessage.value = ''
  try {
    const action = item.状态 === '待签出' ? '签出接续联' : '凭联开工'
    const values: Record<string, string> = action === '凭联开工'
      ? { 实际起亩: String(item.可开工起亩), 实际止亩: String(item.可开工止亩) }
      : {}
    const result = await applyAction('relay', item.id, action, values)
    if (!result.ok) throw new Error(result.message)
    actionLog.value = result.message
    await reload()
    await reloadWorkflow()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '接续联操作失败'
  }
}

// ---- 跨模块联动 ----
import { request } from '@/api/client'

const crossLinks = CROSS_MODULE_MAP[props.moduleKey] || []
const crossResult = ref<Record<string, unknown> | null>(null)

const formattedResult = computed(() => {
  if (!crossResult.value) return ''
  return JSON.stringify(crossResult.value, null, 2)
})

async function fetchCrossData(endpoint: string) {
  errorMessage.value = ''
  try {
    const id = rows.value.length > 0 ? String(rows.value[0].id) : '1'
    let url = `/api/business/${endpoint}`
    if (!endpoint.includes('dashboard') && !endpoint.includes('freeze') && !endpoint.includes('hold-plan')) {
      url = `${url}/${id}`
    }
    const response = await request(url)
    if (!response.ok) throw new Error('跨模块数据加载失败')
    crossResult.value = await response.json()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '跨模块查询失败'
  }
}
</script>
