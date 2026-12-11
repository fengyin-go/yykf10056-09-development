import { request, fetchJson } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, string | number> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

/** 带地段范围的跨模块查询：续办待办与田块台账 */
export type RelayPendingItem = {
  id: number
  接续联编号: string
  田块编号: string
  原作业编号: string
  原驾驶员: string
  备机驾驶员: string
  状态: string
  约定范围: string
  可开工范围: string
  可开工亩数: number
  可开工起亩: number | string
  可开工止亩: number | string
}

export type LedgerSegment = {
  记录id: number
  登记编号: string
  作业范围: string
  实际驾驶员: string
  农机编号: string
  记录类型: string
  核定亩数: number
  是否冲突: boolean
  计亩说明: string
}

export type LedgerResult = {
  ok: boolean
  field_code: string
  total: number
  segments: LedgerSegment[]
  conflict_count: number
}

export async function loadRelayPending(fieldCode = ''): Promise<{ count: number; items: RelayPendingItem[]; message: string }> {
  const query = fieldCode ? `?field_code=${encodeURIComponent(fieldCode)}` : ''
  return fetchJson(`/api/business/relay-pending${query}`)
}

export async function loadTillageLedger(fieldCode: string): Promise<LedgerResult> {
  return fetchJson(`/api/business/tillage-ledger?field_code=${encodeURIComponent(fieldCode)}`)
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 跨模块业务 API */
export async function fetchBusinessApi(endpoint: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/business/${endpoint}`)
  if (!response.ok) throw new Error('跨模块数据加载失败')
  return response.json()
}

/** 跨模块路由映射：当前页面关联哪些跨模块接口 */
export const CROSS_MODULE_MAP: Record<string, Array<{ label: string; endpoint: string }>> = {
  field: [
    { label: '土壤检测匹配', endpoint: 'field-soil' },
    { label: '灌溉水源匹配', endpoint: 'field-water' },
  ],
  seed: [
    { label: '种植计划关联', endpoint: 'seed-seaplan' },
  ],
  fertilize: [
    { label: '肥力质检建议', endpoint: 'fertilize-quality' },
  ],
  pesticide: [
    { label: '药残检测建议', endpoint: 'pesticide-quality' },
  ],
  harvest: [
    { label: '仓储入库建议', endpoint: 'harvest-storage' },
  ],
  drying: [
    { label: '水分质检建议', endpoint: 'drying-quality' },
  ],
  task: [
    { label: '农机调配匹配', endpoint: 'task-machine' },
  ],
  tillage: [
    { label: '续办待办范围', endpoint: 'relay-pending' },
  ],
  relay: [
    { label: '续办待办范围', endpoint: 'relay-pending' },
  ],
  change: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  progress: [
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
  handover: [
    { label: '未完成项冻结', endpoint: 'handover-freeze' },
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  seasonplan: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
}
