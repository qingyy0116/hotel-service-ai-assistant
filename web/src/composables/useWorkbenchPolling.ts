/**
 * 住客工作台的轻轮询：每 15 秒拉一次工作台数据，仅在页面可见且无其他请求在飞时执行。
 * 同时跟踪工单状态变化，供「工单动态」红点提示。
 */
import { onMounted, onUnmounted, ref, watch, type Ref } from 'vue'
import { loadDesk, type DeskPage } from '@/api/desk'

const POLL_INTERVAL_MS = 15_000
const MAX_UPDATES = 30

export type TicketUpdate = { id: string; text: string }

export function useWorkbenchPolling(options: {
  role: string
  loading: Ref<boolean>
  page: Ref<DeskPage>
  now: Ref<number>
}) {
  const { role, loading, page, now } = options

  const updates = ref<TicketUpdate[]>([])
  const unread = ref(false)

  watch(page, (next, prev) => {
    if (!next.actor || next.actor.id !== prev.actor?.id || next.actor.role !== 'guest') {
      updates.value = []
      unread.value = false
      return
    }
    const old = new Map(prev.tickets.map((t) => [t.id, t.statusLabel]))
    const changes = next.tickets.filter((t) => old.has(t.id) && old.get(t.id) !== t.statusLabel)
    if (changes.length) {
      updates.value = [
        ...changes.map((t) => ({ id: t.id, text: `${t.id} · ${t.statusLabel}` })),
        ...updates.value,
      ].slice(0, MAX_UPDATES)
      unread.value = true
    }
  })

  let timer: number | undefined
  let polling = false

  onMounted(() => {
    timer = window.setInterval(async () => {
      now.value = Date.now()
      if (document.hidden || polling || loading.value || role !== 'guest' || !page.value.actor) return
      const prior = page.value
      polling = true
      try {
        const fresh = await loadDesk()
        if (page.value === prior && !loading.value && fresh.actor?.id === prior.actor?.id) {
          page.value = fresh
        }
      } catch {
        // 下次轮询重试，手动刷新可查看错误。
      } finally {
        polling = false
      }
    }, POLL_INTERVAL_MS)
  })

  onUnmounted(() => {
    if (timer !== undefined) window.clearInterval(timer)
  })

  function markRead() {
    unread.value = false
  }

  return { updates, unread, markRead }
}
