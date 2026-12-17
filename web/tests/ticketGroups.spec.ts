import { describe, it, expect } from 'vitest'
import {
  statusGroupKey,
  statusTagColor,
  countTicketsByStatus,
  filterTicketsByStatus,
  buildStatusTabs,
  groupTicketsByRoom,
  groupTicketsByDept,
  DEPT_OPTIONS,
  type TicketStatusInput,
} from '@/utils/ticketGroups'

type Ticket = TicketStatusInput & { id: string; room: string; dept: string; dept_name?: string }

// statusLabel 默认留空，让 statusGroupKey 按 raw status 判断；
// 只有显式想测文案优先时才传 statusLabel。
const ticket = (over: Partial<Ticket>): Ticket => ({
  id: 'T1', status: 'dispatched', statusLabel: '', room: '301', dept: 'clean', ...over,
})

describe('statusGroupKey', () => {
  it('识别历史归档（alert 优先）', () => {
    expect(statusGroupKey(ticket({ alert: '历史归档', status: 'completed' }))).toBe('archived')
  })
  it('识别待协调（rejected / timeout / 协调文案）', () => {
    expect(statusGroupKey(ticket({ status: 'rejected' }))).toBe('coordination')
    expect(statusGroupKey(ticket({ status: 'timeout' }))).toBe('coordination')
    expect(statusGroupKey(ticket({ status: '', statusLabel: '酒店正在协调' }))).toBe('coordination')
  })
  it('识别正常状态流转', () => {
    expect(statusGroupKey(ticket({ status: 'accepted' }))).toBe('accepted')
    expect(statusGroupKey(ticket({ status: 'in_progress' }))).toBe('in_progress')
    expect(statusGroupKey(ticket({ status: 'completed', statusLabel: '待住客确认' }))).toBe('completed')
    expect(statusGroupKey(ticket({ status: 'completed', statusLabel: '已确认' }))).toBe('confirmed')
  })
  it('未知状态归入 other', () => {
    expect(statusGroupKey(ticket({ status: 'unknown', statusLabel: '未知' }))).toBe('other')
  })
  it('statusTagColor 返回非空颜色', () => {
    expect(statusTagColor(ticket({ status: 'accepted' }))).toBe('cyan')
  })
})

describe('过滤与计数', () => {
  const tickets = [
    ticket({ id: 'T1', status: 'dispatched' }),
    ticket({ id: 'T2', status: 'accepted' }),
    ticket({ id: 'T3', status: 'rejected' }),
  ]
  it('按状态分组计数', () => {
    const counts = countTicketsByStatus(tickets)
    expect(counts.dispatched).toBe(1)
    expect(counts.accepted).toBe(1)
    expect(counts.coordination).toBe(1)
  })
  it('filterTicketsByStatus 过滤', () => {
    expect(filterTicketsByStatus(tickets, 'accepted').map((t) => t.id)).toEqual(['T2'])
    expect(filterTicketsByStatus(tickets, 'all')).toBe(tickets)
  })
  it('buildStatusTabs 含全部且其他为空时不常驻', () => {
    const tabs = buildStatusTabs(tickets)
    expect(tabs[0].key).toBe('all')
    expect(tabs[0].count).toBe(3)
    expect(tabs.find((t) => t.key === 'other')).toBeUndefined()
  })
})

describe('分组', () => {
  it('按房间分组并按房号数值排序', () => {
    const groups = groupTicketsByRoom([
      ticket({ id: 'T1', room: '302' }),
      ticket({ id: 'T2', room: '301' }),
      ticket({ id: 'T3', room: '' }),
    ])
    expect(groups.map((g) => g.label)).toEqual(['301', '302', '未指定房号'])
  })
  it('按部门分组并按已知部门顺序排列', () => {
    const groups = groupTicketsByDept([
      ticket({ id: 'T1', dept: 'security', dept_name: '安保' }),
      ticket({ id: 'T2', dept: 'clean', dept_name: '客房' }),
    ])
    expect(groups[0].key).toBe('dept:clean')
    expect(groups[1].key).toBe('dept:security')
  })
})

describe('DEPT_OPTIONS', () => {
  it('五个部门且 code 唯一', () => {
    expect(DEPT_OPTIONS).toHaveLength(5)
    expect(new Set(DEPT_OPTIONS.map((d) => d.value)).size).toBe(5)
  })
})
