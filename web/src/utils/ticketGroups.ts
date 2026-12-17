/**
 * 工单状态/房间/部门分组的纯函数工具。
 * 同时兼容住客/员工工作台的 TicketView（statusLabel）与经理端的 V1Ticket（status_label）。
 */

export type TicketStatusInput = {
  status: string
  statusLabel?: string | null
  status_label?: string | null
  alert?: string | null
}

export function ticketStatusLabel(t: TicketStatusInput): string {
  return (t.statusLabel ?? t.status_label ?? '').trim()
}

export const STATUS_GROUP_KEYS = [
  'dispatched',
  'accepted',
  'in_progress',
  'completed',
  'confirmed',
  'coordination',
  'ended',
  'archived',
  'other',
] as const

export type StatusGroupKey = (typeof STATUS_GROUP_KEYS)[number]
export type StatusFilterKey = 'all' | StatusGroupKey

export type StatusGroupDef = {
  key: StatusGroupKey
  label: string
  color: string
}

export const STATUS_GROUPS: readonly StatusGroupDef[] = [
  { key: 'dispatched', label: '待接单', color: 'processing' },
  { key: 'accepted', label: '已接单', color: 'cyan' },
  { key: 'in_progress', label: '处理中', color: 'blue' },
  { key: 'completed', label: '待住客确认', color: 'gold' },
  { key: 'confirmed', label: '已确认', color: 'success' },
  { key: 'coordination', label: '待协调', color: 'error' },
  { key: 'ended', label: '已结束', color: 'default' },
  { key: 'archived', label: '历史归档', color: 'default' },
  { key: 'other', label: '其他', color: 'default' },
]

const STATUS_GROUP_MAP: Record<StatusGroupKey, StatusGroupDef> = Object.fromEntries(
  STATUS_GROUPS.map((g) => [g.key, g]),
) as Record<StatusGroupKey, StatusGroupDef>

/** 服务端 status_label 是组合文案，raw status 不足以区分，按顺序匹配。 */
export function statusGroupKey(t: TicketStatusInput): StatusGroupKey {
  const label = ticketStatusLabel(t)
  if (t.alert === '历史归档' || label.startsWith('历史归档')) return 'archived'
  if (label === '已确认') return 'confirmed'
  if (t.status === 'timeout' || t.status === 'rejected' || label.startsWith('酒店正在协调')) {
    return 'coordination'
  }
  if (t.status === 'cancelled' || label === '已结束') return 'ended'
  if (t.status === 'dispatched' || label === '待接单') return 'dispatched'
  if (t.status === 'accepted' || label === '已接单') return 'accepted'
  if (t.status === 'in_progress' || label === '处理中') return 'in_progress'
  if (t.status === 'completed' || label === '待住客确认') return 'completed'
  return 'other'
}

export function statusTagColor(t: TicketStatusInput): string {
  return STATUS_GROUP_MAP[statusGroupKey(t)].color
}

export function countTicketsByStatus<T extends TicketStatusInput>(
  tickets: T[],
): Record<StatusGroupKey, number> {
  const counts = Object.fromEntries(STATUS_GROUP_KEYS.map((k) => [k, 0])) as Record<
    StatusGroupKey,
    number
  >
  for (const t of tickets) counts[statusGroupKey(t)] += 1
  return counts
}

export function filterTicketsByStatus<T extends TicketStatusInput>(
  tickets: T[],
  key: StatusFilterKey,
): T[] {
  if (key === 'all') return tickets
  return tickets.filter((t) => statusGroupKey(t) === key)
}

export type StatusTab = {
  key: StatusFilterKey
  label: string
  count: number
  color: string
}

export function buildStatusTabs<T extends TicketStatusInput>(
  tickets: T[],
  options: { includeEmpty?: boolean; includeAll?: boolean } = {},
): StatusTab[] {
  const { includeEmpty = true, includeAll = true } = options
  const counts = countTicketsByStatus(tickets)
  const tabs: StatusTab[] = []
  if (includeAll) {
    tabs.push({ key: 'all', label: '全部', count: tickets.length, color: 'default' })
  }
  for (const group of STATUS_GROUPS) {
    // “其他”只在有工单时出现，避免常驻一个空分类。
    if (group.key === 'other' && counts.other === 0) continue
    if (!includeEmpty && counts[group.key] === 0) continue
    tabs.push({ key: group.key, label: group.label, count: counts[group.key], color: group.color })
  }
  return tabs
}

export type TicketGroup<T> = {
  key: string
  label: string
  tickets: T[]
}

function roomSortKey(room: string): [number, string] {
  const m = String(room).match(/\d+/)
  return m ? [Number(m[0]), String(room)] : [Number.POSITIVE_INFINITY, String(room)]
}

export function groupTicketsByRoom<T extends { room: string }>(tickets: T[]): TicketGroup<T>[] {
  const buckets = new Map<string, TicketGroup<T>>()
  for (const t of tickets) {
    const room = String(t.room ?? '').trim()
    const label = room || '未指定房号'
    const key = `room:${room || '_none'}`
    let group = buckets.get(key)
    if (!group) {
      group = { key, label, tickets: [] }
      buckets.set(key, group)
    }
    group.tickets.push(t)
  }
  return [...buckets.values()].sort((a, b) => {
    const rawA = a.key === 'room:_none' ? '' : a.key.slice('room:'.length)
    const rawB = b.key === 'room:_none' ? '' : b.key.slice('room:'.length)
    const [numA, strA] = roomSortKey(rawA)
    const [numB, strB] = roomSortKey(rawB)
    if (numA !== numB) return numA - numB
    return strA.localeCompare(strB, 'zh-CN', { numeric: true })
  })
}

/**
 * 部门枚举的唯一数据源。部门 code 与后端 backend/service/constants.py 的 DEPT 对齐。
 * 其他模块的 DEPT_OPTIONS 均从此处派生，避免多处维护导致不一致。
 */
export const DEPARTMENTS = [
  { code: 'clean', label: '客房' },
  { code: 'maintain', label: '工程' },
  { code: 'front', label: '前台' },
  { code: 'food', label: '餐饮' },
  { code: 'security', label: '安保' },
] as const

export type DeptCode = (typeof DEPARTMENTS)[number]['code']

/** a-select / 筛选下拉用的 { value, label } 形态。 */
export const DEPT_OPTIONS: ReadonlyArray<{ value: DeptCode; label: string }> = DEPARTMENTS.map(
  (d) => ({ value: d.code, label: d.label }),
)

/** 部门分组排序用的 { key, label } 形态。 */
export const DEPT_GROUP_ORDER: ReadonlyArray<{ key: DeptCode; label: string }> = DEPARTMENTS.map(
  (d) => ({ key: d.code, label: d.label }),
)

export function groupTicketsByDept<T extends { dept: string; dept_name?: string | null }>(
  tickets: T[],
): TicketGroup<T>[] {
  const buckets = new Map<string, TicketGroup<T>>()
  for (const t of tickets) {
    const code = String(t.dept ?? '')
    let group = buckets.get(code)
    if (!group) {
      const known = DEPT_GROUP_ORDER.find((d) => d.key === code)
      group = { key: `dept:${code}`, label: known?.label ?? (t.dept_name || code || '未指定部门'), tickets: [] }
      buckets.set(code, group)
    }
    group.tickets.push(t)
  }
  const orderIndex = new Map<string, number>(DEPT_GROUP_ORDER.map((d, i) => [d.key, i]))
  return [...buckets.entries()]
    .sort(([codeA], [codeB]) => {
      const ia = orderIndex.get(codeA) ?? Number.POSITIVE_INFINITY
      const ib = orderIndex.get(codeB) ?? Number.POSITIVE_INFINITY
      if (ia !== ib) return ia - ib
      return codeA.localeCompare(codeB)
    })
    .map(([, group]) => group)
}
