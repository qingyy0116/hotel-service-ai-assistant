import { computed, ref } from 'vue'

import { fetchDesk, type V1Desk, type V1Ticket } from '@/api/v1'



const TZ = 'Asia/Shanghai'



export function useManagerDesk() {

  const loading = ref(false)

  const desk = ref<V1Desk | null>(null)

  const error = ref<string | null>(null)



  async function refresh() {

    loading.value = true

    error.value = null

    try {

      desk.value = await fetchDesk()

    } catch (e) {

      error.value = (e as Error).message

      desk.value = null

    } finally {

      loading.value = false

    }

  }



  const tickets = computed(() => desk.value?.tickets ?? [])



  const stats = computed(() => {

    const list = tickets.value

    const urgent = list.filter((t) => t.priority === 'urgent').length

    const dispatched = list.filter((t) => t.status === 'dispatched').length

    const needCoord = list.filter(needsCoordination).length

    const active = list.filter((t) => !['cancelled', 'completed'].includes(t.status) || !t.status).length

    return {

      total: list.length,

      urgent,

      dispatched,

      needCoord,

      active: active || list.length,

    }

  })



  return { loading, desk, error, tickets, stats, refresh }

}



/** 数据包导入的历史工单（非本次会话）。 */

export function isLiveTicket(t: V1Ticket): boolean {

  return t.alert !== '历史归档'

}



/** 工单建单日（上海时区 YYYY-MM-DD）。 */

export function ticketDateKey(t: V1Ticket): string {

  if (!t.created_at) return ''

  return new Intl.DateTimeFormat('en-CA', {

    timeZone: TZ,

    year: 'numeric',

    month: '2-digit',

    day: '2-digit',

  }).format(new Date(t.created_at))

}



export function todayDateKey(): string {

  return new Intl.DateTimeFormat('en-CA', {

    timeZone: TZ,

    year: 'numeric',

    month: '2-digit',

    day: '2-digit',

  }).format(new Date())

}



export function isTodayTicket(t: V1Ticket): boolean {

  const key = ticketDateKey(t)

  return Boolean(key) && key === todayDateKey()

}



/** 某日工单数量（用于日历角标）。 */

export function ticketsOnDate(tickets: V1Ticket[], dateKey: string): number {

  return tickets.filter((t) => ticketDateKey(t) === dateKey).length

}



export function formatTicketTime(iso: string | null | undefined): string {

  if (!iso) return '—'

  try {

    return new Date(iso).toLocaleString('zh-CN', {

      timeZone: TZ,

      month: '2-digit',

      day: '2-digit',

      hour: '2-digit',

      minute: '2-digit',

    })

  } catch {

    return '—'

  }

}



export function formatDateLabel(dateKey: string): string {

  const [y, m, d] = dateKey.split('-')

  if (!y || !m || !d) return dateKey

  return `${y}年${Number(m)}月${Number(d)}日`

}



/** 待协调：仅异常/卡住，不含正常待接单。 */

export function needsCoordination(t: V1Ticket): boolean {

  if (t.alert === '历史归档' || t.alert === '已转后续单') return false

  if (t.status === 'cancelled') return false

  if (['timeout', 'rejected'].includes(t.status)) return true

  return Boolean(t.alert)

}



/** 全店工单：经理对仍可流转的单改派（与后端 can_reassign 一致）。 */

export function canReassignTicket(t: V1Ticket): boolean {

  return t.can_reassign

}



export function priorityColor(p: string) {

  return p === 'urgent' ? 'red' : 'default'

}



export function statusColor(status: string) {

  if (status === 'timeout' || status === 'rejected') return 'error'

  if (status === 'dispatched') return 'processing'

  if (status === 'completed') return 'success'

  return 'default'

}


