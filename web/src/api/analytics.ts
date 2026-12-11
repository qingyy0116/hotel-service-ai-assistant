import { fetchJson } from '@/api/v1'

export type MetricKey = 'requests' | 'tickets' | 'delivered_pct' | 'response_minutes' | 'timeouts'
export type Source = 'all' | 'archive' | 'live'
export type OverviewQuery = {
  start?: string
  end?: string
  period?: 'archive'
  source: Source
  dept?: string
  profile_tag_id?: string
}
type Metric = {
  value: number | null; unit: string; numerator: number | null; denominator: number | null
  previous: number | null; evidence_key: string; definition: string
}
export type Category = { key: string; label: string; count: number; share: number; guests: number; guest_share: number | null }
export type TrendPoint = { date: string; requests: number; tickets: number }
type Profile = {
  status: 'available' | 'unavailable' | 'no_history'
  tags: { id: string; label: string; definition: string; dimension: string; behavior_derived: boolean }[]
  coverage: number | null; matched_guests: number; total_guests: number; group_guests: number | null; reason: string
}
export type Overview = {
  snapshot_id: string; as_of: string
  filters: { start: string; end: string; source: Source; dept: string | null; profile_tag_id: string | null }
  metrics: Record<MetricKey, Metric>
  categories: Category[]; baseline_categories: Category[]; trend: TrendPoint[]
  departments: { key: string; label: string; count: number; statuses: Record<string, number>; timeouts: number; response_minutes: number | null; response_samples: number }[]
  unfulfilled: { key: string; count: number }[]
  data_quality: { missing_request_time: number; missing_ticket_time: number; response_exclusions: Record<string, number> }
  profile: Profile
}
export type EvidenceLink = { metric: MetricKey; label: string; category?: string; day?: string; dept?: string }
type EvidenceRow = {
  id: string; kind: 'request' | 'ticket'; request_id: string; ticket_ids: string[]; category: string | null
  dept: string | null; status: string; at: string | null; source: string; response_minutes: number | null
}
export type EvidencePage = { items: EvidenceRow[]; total: number; page: number; page_size: number }
export type Report = {
  snapshot_id: string; as_of: string; generated_at: string; model: string; mode: 'ai' | 'summary'; notice: string
  findings: { observation: string; interpretation: string; recommendation: string; evidence: EvidenceLink[] }[]
}

function queryString(query: Record<string, string | number | undefined>): string {
  const params = new URLSearchParams()
  for (const [name, value] of Object.entries(query)) {
    if (value !== undefined && value !== '') params.set(name, String(value))
  }
  return params.toString()
}

export function getOverview(filters: OverviewQuery): Promise<Overview> {
  return fetchJson('/analytics/overview?' + queryString(filters))
}

export function getEvidence(snapshotId: string, link: EvidenceLink, page: number): Promise<EvidencePage> {
  const { metric, category, day, dept } = link
  return fetchJson('/analytics/evidence?' + queryString({ snapshot_id: snapshotId, metric, category, day, dept, page, page_size: 10 }))
}

export function generateReport(snapshotId: string): Promise<Report> {
  return fetchJson('/analytics/reports', { method: 'POST', body: JSON.stringify({ snapshot_id: snapshotId }) })
}

export const metricLabels: Record<MetricKey, string> = {
  requests: '住客请求数', tickets: '生成工单数', delivered_pct: '已交付占比', response_minutes: '首次响应中位数', timeouts: '曾超时工单',
}
export const statusLabels: Record<string,string> = {
  dispatched:'待接单', accepted:'已接单', in_progress:'处理中', completed:'已交付', timeout:'超时', rejected:'拒绝', cancelled:'取消',
  answered:'已答复', no_answer:'资料不足', clarify:'追问', handoff:'转人工', destination:'待确认目的地', no_action:'无需执行', ticket:'已建单',
  cancel_intent:'申请取消服务', preference_update:'更新服务偏好', preference_withdraw:'撤回服务偏好', unknown:'未记录',
}
export const sourceLabels: Record<string, string> = { archive: '历史包', live: '运行新增', unknown: '来源未知', all: '全部来源' }
const formatter = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
export const number = (n: number | null | undefined) => n == null ? '—' : formatter.format(n)
export const timeText = (iso: string | null) => iso ? new Date(iso).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : '时间缺失'
