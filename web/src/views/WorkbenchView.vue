<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import TicketDetailDrawer from '@/components/manager/TicketDetailDrawer.vue'
import { message } from 'ant-design-vue'
import { AudioOutlined, StopOutlined, ThunderboltOutlined } from '@ant-design/icons-vue'
import { useVoiceInput } from '@/composables/useVoiceInput'
import {
  buildStatusTabs,
  filterTicketsByStatus,
  statusTagColor,
  type StatusFilterKey,
} from '@/utils/ticketGroups'
import {
  clearStoredActor,
  DEPT_OPTIONS,
  loadDesk,
  logoutSession,
  reassignTicket,
  submitGuestRequest,
  transferInquiry,
  switchActor,
  ticketAction,
  type DeskPage,
  type TicketView,
} from '@/api/desk'
import { ApiError } from '@/api/v1'

const props = defineProps<{ role: string }>()
const router = useRouter()

const loading = ref(false)
const page = ref<DeskPage>({ actors: [], tickets: [] })
const chatLog = ref<HTMLElement | null>(null)
const detailId = ref<string | null>(null)
const detailOpen = ref(false)
const now = ref(Date.now())
const clock = new Intl.DateTimeFormat('zh-CN', { timeZone:'Asia/Shanghai', hour:'2-digit', minute:'2-digit',hourCycle:'h23' })
const day = new Intl.DateTimeFormat('sv-SE', { timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit' })
function displayTime(value: string) {
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return '时间未知'
  const minutes = Math.floor((now.value-timestamp)/60000)
  const days = (Date.parse(day.format(now.value))-Date.parse(day.format(timestamp)))/86400000
  if (minutes >= 0 && minutes < 60) return minutes ? minutes+' 分钟前' : '刚刚'
  const time = clock.format(timestamp)
  if (days===0) return time
  if (days===1) return '昨天 '+time
  if (days>1 && days<=5) return days+' 天前 '+time
  return day.format(timestamp)+' '+time
}

const updates = ref<{id:string;text:string}[]>([])
const unread = ref(false)
watch(page,(next,prev)=>{
  if (!next.actor || next.actor.id!==prev.actor?.id || next.actor.role!=='guest') {
    updates.value=[]; unread.value=false; return
  }
  const old = new Map(prev.tickets.map(t=>[t.id,t.statusLabel]))
  const changes=next.tickets.filter(t=>old.has(t.id) && old.get(t.id)!==t.statusLabel)
  if (changes.length) {
    updates.value=[...changes.map(t=>({id:t.id,text:t.id+' · '+t.statusLabel})),...updates.value].slice(0,30)
    unread.value=true
  }
})
let timer: number
let polling=false
onMounted(()=>{timer=window.setInterval(async()=>{
  now.value=Date.now()
  if(document.hidden || polling || loading.value || props.role!=='guest' || !page.value.actor) return
  const prior=page.value
  polling=true
  try {
    const fresh=await loadDesk()
    if(page.value===prior && !loading.value && fresh.actor?.id===prior.actor?.id) page.value=fresh
  } catch { /* 下次轮询重试，手动刷新可查看错误。 */ }
  finally {polling=false}
},15000)})
onUnmounted(()=>window.clearInterval(timer))

function openDetail(id: string) {
  detailId.value = id
  detailOpen.value = true
}

async function handoff(id: string) {
  if (loading.value) return
  loading.value = true
  try {
    page.value = await transferInquiry(id, page.value.actors)
    message.success("已申请转人工，前台工单已登记")
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

watch(() => page.value.messages?.[page.value.messages.length - 1]?.id, async () => {
  await nextTick()
  if (chatLog.value) chatLog.value.scrollTop = chatLog.value.scrollHeight
})

const deliveryNotes = ref<Record<string, string>>({})
const guestMessage = ref('')
const requestKey = ref(crypto.randomUUID().replace(/-/g, '').slice(0, 16))
const noteMap = ref<Record<string, string>>({})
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
  set: (value: string) => {
    ticketStatusFilter.value = value as StatusFilterKey
  },
})
const visibleTickets = computed(() =>
  filterTicketsByStatus(page.value.tickets, ticketStatusFilter.value),
)
const hasAnyTickets = computed(() => page.value.tickets.length > 0)
const activeStatusLabel = computed(() => {
  if (ticketStatusFilter.value === 'all') return '全部'
  return ticketStatusTabs.value.find((tab) => tab.key === ticketStatusFilter.value)?.label ?? '当前状态'
})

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
      message.warning('会话已失效，请重新选择身份')
      await logoutSession().catch(() => clearStoredActor())
      router.replace('/')
      return
    }
    if (page.value.actor.role === 'manager') {
      await router.replace({ name: 'manager-dashboard' })
      return
    }
    if (page.value.actor.role !== props.role) {
      await router.replace({ name: 'workbench', params: { role: page.value.actor.role } })
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      clearStoredActor()
      message.warning('会话已失效，请重新选择身份')
      await router.replace('/')
      return
    }
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

onMounted(refresh)
watch(
  () => props.role,
  () => refresh(),
)

async function logout() {
  loading.value = true
  try {
    await logoutSession()
    message.success('已退出，请重新选择身份')
    await router.push('/')
  } catch (e) {
    clearStoredActor()
    message.error((e as Error).message)
    await router.push('/')
  } finally {
    loading.value = false
  }
}

function openBill() {
  void router.push({ name: 'bill' })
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
    const existing = new Set(page.value.tickets.map(ticket => ticket.id))
    const key = requestKey.value
    page.value = await submitGuestRequest(key, guestMessage.value.trim())
    const turn = page.value.messages?.find(item => item.id === key)
    const created = page.value.tickets.filter(ticket => !existing.has(ticket.id) && turn?.reply?.includes(ticket.id))
    if (turn?.front_ticket) message.success('已申请转人工，前台工单已登记')
    else if (created.length) message.success(`已创建 ${created.length} 张服务工单`)
    guestMessage.value = ''
    requestKey.value = crypto.randomUUID().replace(/-/g, '').slice(0, 16)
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
  const need = props.role === 'staff' ? staffNoteRequired(ticket, action) : ticket.needsNote && ['退回', '拒绝', '交付'].includes(action)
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

async function quickSwitch(actorId: string) {
  loading.value = true
  try {
    const p = await switchActor(actorId)
    if (p.actor) router.push({ name: 'workbench', params: { role: p.actor.role } })
    page.value = p
  } catch (e) {
    message.error((e as Error).message)
  } finally {
    loading.value = false
  }
}

const TOPBAR = 72
const MAIN_V_PAD = 32
const TICKETS_HEAD = 57
const STACK_GAP = 16
const viewportH = ref(typeof window !== 'undefined' ? window.innerHeight : 800)
const guestBlockH = ref(220)
const staffSwitchH = ref(0)
const guestBlockRef = ref<HTMLElement | null>(null)
const staffSwitchRef = ref<HTMLElement | null>(null)
const ticketsTabsRef = ref<HTMLElement | null>(null)
const ticketsTabsH = ref(44)

let guestRo: ResizeObserver | undefined
let staffRo: ResizeObserver | undefined
let ticketsRo: ResizeObserver | undefined

function measureGuestBlock() {
  guestBlockH.value = guestBlockRef.value?.offsetHeight ?? 220
}

function measureStaffSwitch() {
  staffSwitchH.value = staffSwitchRef.value
    ? staffSwitchRef.value.offsetHeight + STACK_GAP
    : 0
}

function measureTicketTabs() {
  ticketsTabsH.value = ticketsTabsRef.value?.offsetHeight ?? 0
}

function bindResizeObservers() {
  if (typeof ResizeObserver === 'undefined') return
  if (guestBlockRef.value && !guestRo) {
    guestRo = new ResizeObserver(() => measureGuestBlock())
    guestRo.observe(guestBlockRef.value)
  }
  if (staffSwitchRef.value && !staffRo) {
    staffRo = new ResizeObserver(() => measureStaffSwitch())
    staffRo.observe(staffSwitchRef.value)
  }
  if (ticketsTabsRef.value && !ticketsRo) {
    ticketsRo = new ResizeObserver(() => measureTicketTabs())
    ticketsRo.observe(ticketsTabsRef.value)
  }
}

function onViewportResize() {
  viewportH.value = window.innerHeight
  measureGuestBlock()
  measureTicketTabs()
  if (props.role !== 'guest') measureStaffSwitch()
}

const ticketScrollStyle = computed(() => {
  const guest =
    props.role === 'guest' ? guestBlockH.value + STACK_GAP : 0
  const staffFoot = props.role === 'staff' ? staffSwitchH.value : 0
  const h =
    viewportH.value -
    TOPBAR -
    MAIN_V_PAD -
    guest -
    TICKETS_HEAD -
    ticketsTabsH.value -
    staffFoot -
    STACK_GAP
  const height = Math.max(200, Math.floor(h))
  return { height: `${height}px`, maxHeight: `${height}px` }
})

onMounted(() => {
  window.addEventListener('resize', onViewportResize)
  nextTick(() => {
    measureGuestBlock()
    measureStaffSwitch()
    measureTicketTabs()
    bindResizeObservers()
  })
})

onUnmounted(() => {
  window.removeEventListener('resize', onViewportResize)
  guestRo?.disconnect()
  staffRo?.disconnect()
  ticketsRo?.disconnect()
  guestRo = undefined
  staffRo = undefined
  ticketsRo = undefined
})

watch(
  () => props.role,
  () => {
    ticketStatusFilter.value = 'all'
    nextTick(() => {
      measureGuestBlock()
      measureStaffSwitch()
      measureTicketTabs()
      bindResizeObservers()
    })
  },
)

watch(ticketStatusTabs, () => nextTick(measureTicketTabs))

watch(
  () => page.value.lastReply,
  () => nextTick(measureGuestBlock),
)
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
        <a-space>
          <template v-if="role==='guest'">
            <time>{{ clock.format(now) }}</time>
            <a-popover trigger="click" title="工单动态" @open-change="(open:boolean)=>{if(open) unread=false}">
              <template #content>
                <span v-if="!updates.length">暂无新动态</span>
                <div v-for="(update,i) in updates" :key="i"><a-button type="link" @click="openDetail(update.id)">{{ update.text }}</a-button></div>
              </template>
              <a-badge :dot="unread"><a-button ghost>工单动态</a-button></a-badge>
            </a-popover>
          </template>
          <a-button v-if="role === 'guest'" ghost @click="openBill">我的账单</a-button>
          <a-button ghost @click="logout">切换身份</a-button>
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
                  <div v-if="turn.reply || turn.front_ticket || ['no_answer','handoff'].includes(turn.outcome)" class="assistant-line">
                    <small>酒店助手 <time v-if="turn.replied_at">{{ displayTime(turn.replied_at) }}</time></small>
                    <p v-if="turn.reply">{{ turn.reply }}</p>
                    <a-button v-if="turn.front_ticket" size="small" @click="openDetail(turn.front_ticket)">查看前台工单</a-button>
                    <a-button v-else-if="['no_answer','handoff'].includes(turn.outcome)" size="small" @click="handoff(turn.id)">转人工前台</a-button>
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
            <a-button type="primary" style="margin-top: 12px" @click="onSubmitRequest">发送</a-button>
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

          <a-card
            class="hotel-card block tickets-panel"
            :title="`服务工单 · ${page.tickets.length}`"
          >
            <div ref="ticketsTabsRef" class="ticket-tabs-wrap">
              <a-tabs
                v-model:activeKey="ticketTabKey"
                size="small"
                :animated="false"
                class="ticket-status-tabs"
              >
                <a-tab-pane
                  v-for="tab in ticketStatusTabs"
                  :key="tab.key"
                  :tab="`${tab.label} ${tab.count}`"
                />
              </a-tabs>
            </div>
            <div class="tickets-scroll" :style="ticketScrollStyle">
              <a-empty v-if="!hasAnyTickets" description="当前没有工单" />
              <a-empty
                v-else-if="!visibleTickets.length"
                :description="`「${activeStatusLabel}」下暂无工单`"
              >
                <a-button type="link" @click="ticketStatusFilter = 'all'">查看全部</a-button>
              </a-empty>
              <a-list v-else :data-source="visibleTickets" class="ticket-list" :split="false">
                <template #renderItem="{ item }">
                  <a-list-item class="ticket-item">
                <div class="ticket-row">
                  <div class="ticket-main">
                    <div class="ticket-title-line">
                      <span class="ticket-desc">{{ item.description }}</span>
                      <a-tooltip
                        v-if="role === 'guest' && item.canExpedite"
                        title="加急：提升优先级并缩短等待"
                      >
                        <a-button
                          type="text"
                          size="small"
                          class="expedite-btn"
                          :loading="expediteId === item.id"
                          aria-label="加急需求"
                          @click="onExpedite(item)"
                        >
                          <ThunderboltOutlined />
                        </a-button>
                      </a-tooltip>
                      <a-tag
                        class="ticket-tag"
                        :color="item.priority === 'urgent' ? 'red' : 'default'"
                      >
                        {{ item.priority === 'urgent' ? '紧急' : '普通' }}
                      </a-tag>
                      <a-tag class="ticket-tag" :color="statusTagColor(item)">{{ item.statusLabel }}</a-tag>
                    </div>
                    <div class="ticket-meta">
                      {{ item.room }} 房 · {{ item.dept }} · {{ item.id }}
                      <span v-if="role === 'staff' && item.assigneeName">
                        · 接单人 {{ item.assigneeName }}
                      </span>
                      <span v-if="item.alert"> · {{ item.alert }}</span>
                    </div>
                    <div
                      v-if="role === 'staff' && item.profileHints?.length"
                      class="ticket-profile-hints"
                      role="note"
                    >
                      <span class="ticket-profile-hints-label">住客画像</span>
                      {{ item.profileHints.join('；') }}
                    </div>
                  </div>

                  <div
                    v-if="item.actions.length"
                    class="ticket-side"
                  >
                    <a-input
                      v-if="role === 'staff' && item.status === 'dispatched'"
                      v-model:value="noteMap[item.id]"
                      size="small"
                      allow-clear
                      placeholder="拒绝理由（选填）"
                      class="action-note"
                    />
                    <a-input
                      v-else-if="role === 'guest' && item.needsNote"
                      v-model:value="noteMap[item.id]"
                      size="small"
                      placeholder="退回说明"
                      class="action-note"
                    />
                    <a-input
                      v-else-if="role === 'staff' && item.actions.includes('交付')"
                      :value="deliveryNotes[item.id] ?? '已完成'"
                      @update:value="deliveryNotes[item.id] = $event"
                      size="small"
                      aria-label="交付说明"
                      placeholder="交付说明"
                      class="action-note"
                    />
                    <a-space :size="6" wrap class="ticket-btns">
                      <a-button
                        v-for="act in item.actions"
                        :key="act"
                        size="small"
                        :type="act === '接单' ? 'primary' : act === '拒绝' ? 'default' : 'primary'"
                        :danger="act === '拒绝'"
                        :ghost="act !== '接单'"
                        @click="runAction(item, act)"
                      >
                        {{ act }}
                      </a-button>
                    </a-space>
                  </div>
                </div>

                <div v-if="item.canReassign" class="reassign">
                  <a-select
                    v-model:value="reassignDept[item.id]"
                    size="small"
                    placeholder="目标部门"
                    style="width: 128px"
                    :options="DEPT_OPTIONS"
                  />
                  <a-input
                    v-model:value="reassignNote[item.id]"
                    size="small"
                    placeholder="改派原因"
                    style="width: 160px"
                  />
                  <a-button type="primary" size="small" @click="onReassign(item)">改派</a-button>
                </div>
              </a-list-item>
                </template>
              </a-list>
            </div>
          </a-card>

          <div v-if="role !== 'guest'" ref="staffSwitchRef" class="account-switch-wrap">
            <a-card class="hotel-card block account-switch-card" title="切换账号">
            <a-select
              style="width: 100%"
              placeholder="切换为其他账号"
              :options="page.actors.map((a) => ({ value: a.id, label: `${a.name}（${a.id}）` }))"
              @change="(v: string) => v && quickSwitch(v)"
            />
            </a-card>
          </div>
        </div>
      </a-spin>
    </main>
  </div>
</template>

<style scoped>
.layout {
  min-height: 100vh;
}
.topbar {
  padding: 16px 24px;
  min-height: var(--app-topbar-height);
  box-sizing: border-box;
}
.expedite-btn {
  color: #f59e0b !important;
  font-size: 18px;
  padding: 0 6px;
  height: 28px;
}
.expedite-btn:hover {
  color: #ea580c !important;
  background: rgba(245, 158, 11, 0.12) !important;
}
.bar-inner {
  max-width: 960px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.bar-title {
  font-size: 20px;
  font-weight: 600;
}
.bar-user {
  font-size: 14px;
  opacity: 0.9;
  margin-top: 4px;
}
.main {
  max-width: 960px;
  width: 100%;
  margin: 0 auto;
  padding: 16px 20px;
  background: transparent;
  box-sizing: border-box;
}
.workbench-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.guest-request-wrap {
  flex-shrink: 0;
}
.block :deep(.ant-card-head) {
  border-bottom-color: var(--blue-100);
}
.block :deep(.ant-card-head-title) {
  color: var(--text);
}
.block {
  margin-bottom: 0;
}
.tickets-panel :deep(.ant-card-body) {
  padding-top: 12px;
  padding-bottom: 12px;
}
.tickets-scroll {
  overflow-x: hidden;
  overflow-y: scroll;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior: contain;
  padding-right: 2px;
  touch-action: pan-y;
}
.tickets-scroll::-webkit-scrollbar {
  width: 6px;
}
.tickets-scroll::-webkit-scrollbar-thumb {
  background: var(--border, #cbd5e1);
  border-radius: 3px;
}
.account-switch-wrap {
  flex-shrink: 0;
}
.reply {
  margin-top: 16px;
}
.ticket-profile-hints {
  margin-top: 8px;
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.45;
  color: #713f12;
  background: #fefce8;
  border: 1px solid #fde68a;
  border-radius: 8px;
}
.ticket-profile-hints-label {
  display: inline-block;
  margin-right: 6px;
  font-weight: 600;
  color: #a16207;
}
.ticket-list :deep(.ant-list-item) {
  padding: 10px 0;
}
.ticket-item {
  border-bottom: 1px solid var(--border, #e2e8f0);
  display: block;
}
.ticket-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.ticket-main {
  flex: 1;
  min-width: 0;
}
.ticket-title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  line-height: 1.35;
}
.ticket-desc {
  font-weight: 500;
  font-size: 14px;
  color: var(--text, #0f172a);
}
.ticket-meta {
  font-size: 12px;
  color: var(--text-muted, #64748b);
  margin-top: 2px;
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ticket-tag {
  margin: 0 !important;
  line-height: 18px;
  font-size: 12px;
}
.ticket-side {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 6px;
  flex-shrink: 0;
  max-width: min(100%, 420px);
}
.ticket-btns {
  justify-content: flex-end;
}
.reassign {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--border, #e2e8f0);
}
.action-note {
  width: 148px;
  flex-shrink: 0;
}
@media (max-width: 640px) {
  .ticket-side {
    width: 100%;
    max-width: none;
    justify-content: flex-start;
  }
  .action-note {
    flex: 1;
    min-width: 120px;
  }
}
</style>
<style scoped>
.guest-layout{background:#f3f8ff}
.guest-request-card{background:#f9fcff;border-color:#d4e5f6}
.send-hint{margin-left:10px;font-size:12px;color:#48627d}
.conversation{max-height:32vh;overflow:auto;padding:12px;background:#eaf3fd;border-radius:12px;margin-bottom:10px}
.turn + .turn{margin-top:14px}
.guest-line,.assistant-line{display:flex;flex-direction:column;align-items:flex-start;gap:4px}
.guest-line{align-items:flex-end}
.assistant-line{margin-top:8px}
.turn small{color:#48627d}
.turn p{max-width:85%;margin:0;padding:8px 12px;border-radius:12px;background:white;white-space:pre-wrap;overflow-wrap:anywhere}
.guest-line p{background:#cde5ff;color:#163752}
.ticket-tabs-wrap{padding-bottom:8px}
.ticket-status-tabs :deep(.ant-tabs-content-holder){display:none}
.ticket-status-tabs :deep(.ant-tabs-nav){margin-bottom:0}
.voice-row{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top:10px}
.recording-indicator{width:8px;height:8px;border-radius:50%;background:#dc2626;animation:voice-pulse 1s ease-in-out infinite}
.voice-timer{font-size:12px;color:#48627d;font-variant-numeric:tabular-nums}
.voice-error{font-size:12px}
@keyframes voice-pulse{0%,100%{opacity:1}50%{opacity:.35}}
</style>
