<script setup lang="ts">
/**
 * 住客 / 员工工作台（共用）。
 * 数据与请求在 api/ 层，轮询与布局测量抽到 composables/，单条工单渲染抽到 TicketItemCard。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import TicketDetailDrawer from '@/components/manager/TicketDetailDrawer.vue'
import TicketItemCard from '@/components/workbench/TicketItemCard.vue'
import { message } from 'ant-design-vue'
import { AudioOutlined, StopOutlined } from '@ant-design/icons-vue'
import { useVoiceInput } from '@/composables/useVoiceInput'
import { useWorkbenchPolling } from '@/composables/useWorkbenchPolling'
import { useWorkbenchLayout } from '@/composables/useWorkbenchLayout'
import { buildStatusTabs, filterTicketsByStatus, type StatusFilterKey } from '@/utils/ticketGroups'
import { shortId } from '@/utils/uuid'
import {
  clearStoredActor,
  loadDesk,
  logoutSession,
  reassignTicket,
  submitGuestRequest,
  transferInquiry,
  ticketAction,
  type DeskPage,
  type TicketView,
} from '@/api/desk'
import { ApiError } from '@/api/v1'

const props = defineProps<{ role: string }>()
const router = useRouter()

const loading = ref(false)
const page = ref<DeskPage>({ actors: [], tickets: [] })
const detailId = ref<string | null>(null)
const detailOpen = ref(false)
const now = ref(Date.now())

const clock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const day = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
})
function displayTime(value: string) {
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return '时间未知'
  const minutes = Math.floor((now.value - timestamp) / 60000)
  const days = (Date.parse(day.format(now.value)) - Date.parse(day.format(timestamp))) / 86400000
  if (minutes >= 0 && minutes < 60) return minutes ? `${minutes} 分钟前` : '刚刚'
  const time = clock.format(timestamp)
  if (days === 0) return time
  if (days === 1) return `昨天 ${time}`
  if (days > 1 && days <= 5) return `${days} 天前 ${time}`
  return `${day.format(timestamp)} ${time}`
}

// 住客轮询 + 工单动态红点
const { updates, unread, markRead } = useWorkbenchPolling({ role: props.role, loading, page, now })

const chatLog = ref<HTMLElement | null>(null)
watch(() => page.value.messages?.[page.value.messages.length - 1]?.id, async () => {
  await nextTick()
  if (chatLog.value) chatLog.value.scrollTop = chatLog.value.scrollHeight
})

const guestMessage = ref('')
const requestKey = ref(shortId())
const noteMap = ref<Record<string, string>>({})
const deliveryNotes = ref<Record<string, string>>({})
const reassignDept = ref<Record<string, string>>({})
const reassignNote = ref<Record<string, string>>({})

const title = computed(() => {
  const map: Record<string, string> = { guest: '住客工作台', staff: '员工工作台', manager: '管理工作台' }
  return map[props.role] || '工作台'
})

const ticketStatusFilter = ref<StatusFilterKey>('all')
const ticketStatusTabs = computed(() => buildStatusTabs(page.value.tickets))
const ticketTabKey = computed({
  get: () => ticketStatusFilter.value as string,
  set: (value: string) => { ticketStatusFilter.value = value as StatusFilterKey },
})
const visibleTickets = computed(() => filterTicketsByStatus(page.value.tickets, ticketStatusFilter.value))
const hasAnyTickets = computed(() => page.value.tickets.length > 0)
const activeStatusLabel = computed(() => {
  if (ticketStatusFilter.value === 'all') return '全部'
  return ticketStatusTabs.value.find((tab) => tab.key === ticketStatusFilter.value)?.label ?? '当前状态'
})

// 语音输入
const {
  state: voiceState,
  error: voiceError,
  supported: voiceSupported,
  recording: voiceRecording,
  busy: voiceBusy,
  timeLabel: voiceTimeLabel,
  start: startVoice,
  stop: stopVoice,
} = useVoiceInput({
  maxDurationSec: 60,
  onResult(text) {
    appendVoiceText(text)
    message.success('已填入语音识别结果，请确认后发送')
  },
  onError(error) {
    if (error === '语音识别暂未启用') message.warning(error)
    else message.error(error)
  },
})

function appendVoiceText(text: string) {
  const current = guestMessage.value
  const separator = current.length > 0 && !/[\s，。！？,.!?]$/.test(current) ? ' ' : ''
  const next = `${current}${separator}${text}`
  if (next.length > 1000) {
    guestMessage.value = next.slice(0, 1000)
    message.info('已达到 1000 字上限，内容已截断')
  } else {
    guestMessage.value = next
  }
}

function onVoiceButtonClick() {
  if (voiceRecording.value) void stopVoice()
  else void startVoice()
}

async function refresh() {
  loading.value = true
  try {
    page.value = await loadDesk()
    if (!page.value.actor) {
      message.warning('会话已失效，请重新登录')
      await logoutSession().catch(() => clearStoredActor())
      await router.replace('/login')
      return
    }
    if (page.value.actor.role === 'manager') {
      await router.replace('/admin/dashboard')
      return
    }
    if (page.value.actor.role !== props.role) await router.replace('/403')
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      clearStoredActor()
      message.warning('会话已失效，请重新登录')
      await router.replace('/login')
      return
    }
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

onMounted(refresh)
watch(() => props.role, () => refresh())

async function logout() {
  loading.value = true
  try {
    await logoutSession()
    message.success('已退出登录')
    await router.push('/login')
  } catch (e) {
    clearStoredActor()
    message.error((e as Error).message)
    await router.push('/login')
  } finally {
    loading.value = false
  }
}

function openDetail(id: string) {
  detailId.value = id
  detailOpen.value = true
}

function openBill() {
  void router.push('/app/bill')
}

async function handoff(id: string) {
  if (loading.value) return
  loading.value = true
  try {
    page.value = await transferInquiry(id, page.value.actors)
    message.success('已申请转人工，前台工单已登记')
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

function onChatKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat && guestMessage.value.trim()) void onSubmitRequest()
}

async function onSubmitRequest() {
  if (loading.value) return
  if (!guestMessage.value.trim()) {
    message.warning('请输入需求')
    return
  }
  loading.value = true
  try {
    const existing = new Set(page.value.tickets.map((ticket) => ticket.id))
    const key = requestKey.value
    page.value = await submitGuestRequest(key, guestMessage.value.trim())
    const turn = page.value.messages?.find((item) => item.id === key)
    // 新增工单即本次受理结果（转人工由 front_ticket 单独标识），不再解析回复文本里的工单号。
    const created = page.value.tickets.filter((ticket) => !existing.has(ticket.id))
    if (turn?.front_ticket) message.success('已申请转人工，前台工单已登记')
    else if (created.length) message.success(`已受理 ${created.length} 项服务`)
    guestMessage.value = ''
    requestKey.value = shortId()
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

function staffNoteRequired(ticket: TicketView, action: string): boolean {
  if (action === '交付') return ticket.needsNote
  if (action === '退回') return true
  return false
}

async function runAction(ticket: TicketView, action: string) {
  const note = action === '交付' ? (deliveryNotes.value[ticket.id] ?? '已完成') : noteMap.value[ticket.id] || ''
  const need = props.role === 'staff'
    ? staffNoteRequired(ticket, action)
    : ticket.needsNote && ['退回', '拒绝', '交付'].includes(action)
  if (need && !note.trim()) {
    message.warning('请填写说明')
    return
  }
  loading.value = true
  try {
    page.value = await ticketAction(ticket.id, action, note.trim())
    message.success(`已${action}`)
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

/** 适配 TicketItemCard 的 action 事件（单个 payload 对象）。 */
function onTicketAction(payload: { ticket: TicketView; action: string }) {
  return runAction(payload.ticket, payload.action)
}

const expediteId = ref<string | null>(null)
async function onExpedite(ticket: TicketView) {
  if (!ticket.canExpedite) return
  expediteId.value = ticket.id
  loading.value = true
  try {
    page.value = await ticketAction(ticket.id, '加急')
    message.success('已申请加急，酒店将优先处理')
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    expediteId.value = null
    loading.value = false
  }
}

async function onReassign(ticket: TicketView) {
  const dept = reassignDept.value[ticket.id]
  const note = reassignNote.value[ticket.id] || ''
  if (!dept || !note.trim()) {
    message.warning('请选择部门并填写改派原因')
    return
  }
  loading.value = true
  try {
    page.value = await reassignTicket(ticket.id, dept, note.trim())
    message.success('已改派')
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

// 工单列表滚动高度（布局测量委托给 composable）
const guestBlockRef = ref<HTMLElement | null>(null)
const staffSwitchRef = ref<HTMLElement | null>(null)
const ticketsTabsRef = ref<HTMLElement | null>(null)
const { ticketScrollStyle, measureGuestBlock, measureTicketTabs } = useWorkbenchLayout({
  role: () => props.role,
  guestBlockRef,
  staffSwitchRef,
  ticketsTabsRef,
})
watch(ticketStatusTabs, () => nextTick(measureTicketTabs))
watch(() => page.value.lastReply, () => nextTick(measureGuestBlock))
</script>

<template>
  <div class="layout" :class="{ 'guest-layout': role === 'guest' }">
    <TicketDetailDrawer v-model:open="detailOpen" :ticket-id="detailId" />
    <header class="hotel-brand-bar topbar app-fixed-topbar">
      <div class="bar-inner">
        <div>
          <div class="bar-title">{{ title }}</div>
          <div v-if="page.actor" class="bar-user">{{ page.actor.name }}</div>
        </div>
        <a-space class="topbar-actions" wrap>
          <template v-if="role === 'guest'">
            <time>{{ clock.format(now) }}</time>
            <a-popover trigger="click" title="工单动态" @open-change="(open: boolean) => { if (open) markRead() }">
              <template #content>
                <span v-if="!updates.length">暂无新动态</span>
                <div v-for="(update, i) in updates" :key="i">
                  <a-button type="link" @click="openDetail(update.id)">{{ update.text }}</a-button>
                </div>
              </template>
              <a-badge :dot="unread"><a-button ghost>工单动态</a-button></a-badge>
            </a-popover>
          </template>
          <a-button v-if="role === 'guest'" ghost @click="openBill">我的账单</a-button>
          <a-button ghost @click="logout">退出登录</a-button>
          <a-button ghost :loading="loading" @click="refresh">刷新</a-button>
        </a-space>
      </div>
    </header>

    <main class="main app-body-below-topbar workbench-main">
      <a-spin class="workbench-spin" :spinning="loading">
        <div class="workbench-stack">
          <div v-if="role === 'guest'" ref="guestBlockRef" class="guest-request-wrap">
            <a-card class="hotel-card block guest-request-card" title="服务对话">
              <div ref="chatLog" class="conversation" role="log" aria-label="本次入住的聊天记录">
                <a-empty v-if="!page.messages?.length" description="还没有消息，可以直接输入服务需求" />
                <div v-for="turn in page.messages" :key="turn.id" class="turn">
                  <div class="guest-line"><small>我 <time v-if="turn.created_at">{{ displayTime(turn.created_at) }}</time></small><p>{{ turn.text }}</p></div>
                  <div v-if="turn.reply || turn.front_ticket || ['no_answer', 'handoff'].includes(turn.outcome)" class="assistant-line">
                    <small>酒店助手 <time v-if="turn.replied_at">{{ displayTime(turn.replied_at) }}</time></small>
                    <p v-if="turn.reply">{{ turn.reply }}</p>
                    <a-button v-if="turn.front_ticket" size="small" @click="openDetail(turn.front_ticket)">查看前台工单</a-button>
                    <a-button v-else-if="['no_answer', 'handoff'].includes(turn.outcome)" size="small" @click="handoff(turn.id)">转人工前台</a-button>
                  </div>
                </div>
              </div>
              <a-textarea
                v-model:value="guestMessage"
                @keydown="onChatKeydown"
                :readonly="loading"
                :rows="3"
                maxlength="1000"
                show-count
                placeholder="例如：请打扫房间，另外空调坏了"
              />
              <a-button type="primary" class="send-btn" @click="onSubmitRequest">发送</a-button>
              <span class="send-hint">Enter 发送，Shift + Enter 换行</span>
              <div class="voice-row">
                <a-tooltip :title="!voiceSupported ? '当前浏览器或环境不支持语音输入' : undefined">
                  <a-button
                    :type="voiceRecording ? 'primary' : 'default'"
                    :danger="voiceRecording"
                    :loading="voiceState === 'requesting' || voiceState === 'processing'"
                    :disabled="loading || voiceBusy || (!voiceSupported && !voiceRecording)"
                    :aria-pressed="voiceRecording"
                    aria-label="语音输入"
                    @click="onVoiceButtonClick"
                  >
                    <template #icon>
                      <StopOutlined v-if="voiceRecording" />
                      <AudioOutlined v-else />
                    </template>
                    {{
                      voiceRecording
                        ? `停止录音 ${voiceTimeLabel}`
                        : voiceState === 'processing'
                          ? '识别中…'
                          : '语音输入'
                    }}
                  </a-button>
                </a-tooltip>
                <span v-if="voiceRecording" class="recording-indicator" aria-hidden="true" />
                <span v-if="voiceRecording" class="voice-timer">{{ voiceTimeLabel }} / 01:00</span>
                <a-typography-text v-if="voiceError" type="danger" class="voice-error">
                  {{ voiceError }}
                </a-typography-text>
              </div>
            </a-card>
          </div>

          <a-card class="hotel-card block tickets-panel" :title="`服务工单 · ${page.tickets.length}`">
            <div ref="ticketsTabsRef" class="ticket-tabs-wrap">
              <a-tabs v-model:activeKey="ticketTabKey" size="small" :animated="false" class="ticket-status-tabs">
                <a-tab-pane
                  v-for="tab in ticketStatusTabs"
                  :key="tab.key"
                  :tab="`${tab.label} ${tab.count}`"
                />
              </a-tabs>
            </div>
            <div class="tickets-scroll" :style="ticketScrollStyle">
              <a-empty v-if="!hasAnyTickets" description="当前没有工单" />
              <a-empty v-else-if="!visibleTickets.length" :description="`「${activeStatusLabel}」下暂无工单`">
                <a-button type="link" @click="ticketStatusFilter = 'all'">查看全部</a-button>
              </a-empty>
              <a-list v-else :data-source="visibleTickets" class="ticket-list" :split="false">
                <template #renderItem="{ item }">
                  <TicketItemCard
                    :ticket="item"
                    :role="role"
                    :note="noteMap[item.id] || ''"
                    :delivery-note="deliveryNotes[item.id] ?? '已完成'"
                    :reassign-dept="reassignDept[item.id] || ''"
                    :reassign-note="reassignNote[item.id] || ''"
                    :expediting="expediteId === item.id"
                    @expedite="onExpedite"
                    @action="onTicketAction"
                    @reassign="onReassign"
                    @update:note="noteMap[item.id] = $event"
                    @update:delivery-note="deliveryNotes[item.id] = $event"
                    @update:reassign-dept="reassignDept[item.id] = $event"
                    @update:reassign-note="reassignNote[item.id] = $event"
                  />
                </template>
              </a-list>
            </div>
          </a-card>
        </div>
      </a-spin>
    </main>
  </div>
</template>

<style scoped>
.layout { min-height: 100vh; background: var(--surface); }
.guest-layout { background: var(--surface); }

/* 顶栏：米白底 + 墨绿文字，替代全局深色渐变 */
.topbar {
  padding: 14px 24px;
  min-height: var(--app-topbar-height);
  box-sizing: border-box;
  background: rgba(255, 255, 255, 0.92) !important;
  backdrop-filter: saturate(180%) blur(18px);
  -webkit-backdrop-filter: saturate(180%) blur(18px);
  border-bottom: 1px solid var(--border);
  box-shadow: 0 1px 0 rgba(31, 51, 41, 0.04);
}
.bar-inner { max-width: 960px; margin: 0 auto; display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.bar-title { font-size: 19px; font-weight: 600; color: var(--navy); letter-spacing: 0.02em; }
.bar-user { font-size: 13px; color: var(--text-muted); margin-top: 3px; }

.main { max-width: 960px; width: 100%; margin: 0 auto; padding: 18px 20px 32px; background: transparent; box-sizing: border-box; }
.workbench-stack { display: flex; flex-direction: column; gap: 16px; }
.guest-request-wrap { flex-shrink: 0; }

.guest-request-card {
  background: #fffdf8;
  border-color: #e9e4d7;
}
.block :deep(.ant-card-head) { border-bottom-color: var(--border); }
.block :deep(.ant-card-head-title) { color: var(--navy); font-weight: 600; }
.block { margin-bottom: 0; }
.tickets-panel :deep(.ant-card-body) { padding-top: 12px; padding-bottom: 12px; }

.tickets-scroll {
  overflow-x: hidden;
  overflow-y: scroll;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior: contain;
  padding-right: 2px;
  touch-action: pan-y;
}
.tickets-scroll::-webkit-scrollbar { width: 6px; }
.tickets-scroll::-webkit-scrollbar-thumb { background: rgba(47,74,60,0.22); border-radius: 3px; }
.ticket-list :deep(.ant-list-item) { padding: 10px 0; }

/* 对话区 */
.conversation {
  max-height: 32vh;
  overflow: auto;
  padding: 14px;
  background: #f4f2ea;
  border-radius: 14px;
  margin-bottom: 10px;
}
.turn + .turn { margin-top: 14px; }
.guest-line, .assistant-line { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; }
.guest-line { align-items: flex-end; }
.assistant-line { margin-top: 8px; }
.turn small { color: var(--text-muted); font-size: 11px; }
.turn p {
  max-width: 85%;
  margin: 0;
  padding: 9px 13px;
  border-radius: 14px;
  background: #fff;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  box-shadow: 0 1px 2px rgba(31,51,41,0.05);
}
.guest-line p {
  background: #dfe9df;
  color: #243a2e;
  border-bottom-right-radius: 4px;
}
.assistant-line p { border-bottom-left-radius: 4px; }

.send-btn { margin-top: 12px; border-radius: 10px; font-weight: 500; }
.send-hint { margin-left: 10px; font-size: 12px; color: var(--text-muted); }
.ticket-tabs-wrap { padding-bottom: 8px; }
.ticket-status-tabs :deep(.ant-tabs-content-holder) { display: none; }
.ticket-status-tabs :deep(.ant-tabs-nav) { margin-bottom: 0; }
.ticket-status-tabs :deep(.ant-tabs-tab-active) { font-weight: 600; }

.voice-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.recording-indicator { width: 8px; height: 8px; border-radius: 50%; background: #b4553f; animation: voice-pulse 1s ease-in-out infinite; }
.voice-timer { font-size: 12px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
.voice-error { font-size: 12px; }
@keyframes voice-pulse { 0%, 100% { opacity: 1 } 50% { opacity: .35 } }

/* 多端适配 */
@media (max-width: 640px) {
  .topbar { padding: 12px 14px; }
  .bar-inner { gap: 8px; }
  .bar-title { font-size: 17px; }
  .topbar-actions { gap: 4px; justify-content: flex-end; }
  .main { padding: 12px 10px 28px; }
  .workbench-stack { gap: 12px; }
  .conversation { max-height: 28vh; padding: 12px; }
  .turn p { max-width: 92%; }
  .send-hint { display: block; margin: 6px 0 0; }
}
@media (min-width: 641px) and (max-width: 1024px) {
  .main { padding: 14px 16px; }
  .bar-title { font-size: 18px; }
}
</style>
