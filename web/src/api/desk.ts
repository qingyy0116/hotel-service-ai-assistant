const SESSION_KEY = 'hotel-desk-actor'

import {
  ApiError,
  clearSessionToken,
  fetchDesk,
  postHandoff,
  postGuestRequest as postGuestRequestV1,
  postReassign as postReassignV1,
  postTicketAction,
  type ChatTurn,
  type V1Desk,
  type V1Ticket,
} from '@/api/v1'
import {
  fetchMe,
  logout as authLogout,
  type AuthActor,
  type MeResult,
} from '@/api/auth'

export function clearStoredActor() {
  sessionStorage.removeItem(SESSION_KEY)
  clearSessionToken()
}

export type ActorOption = { id: string; name: string; role: 'guest' | 'staff' | 'manager' }

export type TicketView = {
  id: string
  description: string
  status: string
  statusLabel: string
  room: string
  dept: string
  priority: string
  alert?: string
  actions: string[]
  needsNote: boolean
  canReassign: boolean
  canExpedite: boolean
  assigneeId?: string
  assigneeName?: string
  profileHints?: string[]
}

export type DeskPage = {
  actor?: ActorOption
  actors: ActorOption[]
  tickets: TicketView[]
  messages?: ChatTurn[]
  lastReply?: string
}

function mapTicket(t: V1Ticket): TicketView {
  return {
    id: t.id,
    description: t.description,
    status: t.status,
    statusLabel: t.status_label,
    room: t.room,
    dept: t.dept_name,
    priority: t.priority,
    alert: t.alert ?? undefined,
    actions: t.actions,
    needsNote: t.needs_note,
    canReassign: t.can_reassign,
    canExpedite: Boolean(t.can_expedite),
    assigneeId: t.assignee_id ?? undefined,
    assigneeName: t.assignee_name ?? undefined,
    profileHints: t.profile_hints?.length ? t.profile_hints : undefined,
  }
}

function mapV1Desk(desk: V1Desk, actors: ActorOption[]): DeskPage {
  return {
    actor: {
      id: desk.actor.id,
      name: desk.actor.name,
      role: desk.actor.role as ActorOption['role'],
    },
    actors,
    tickets: desk.tickets.map(mapTicket),
    messages: desk.messages,
    lastReply: desk.last_reply,
  }
}

function toActorOption(actor: AuthActor): ActorOption {
  return { id: actor.id, name: actor.name, role: actor.role }
}

/** 会话身份来自 /auth/me；账号列表接口不再参与前端登录。 */
export async function loadDesk(query = ''): Promise<DeskPage> {
  const receipt = query.match(/receipt=([^&]+)/)?.[1]
  const me = await fetchMe().catch((e: unknown): MeResult | null => {
    if (e instanceof ApiError && e.status === 401) return null
    throw e
  })
  if (!me?.actor) return { actors: [], tickets: [] }
  // actors 只含当前登录身份，不再拉取全量账号列表。
  const actors = [toActorOption(me.actor)]
  const desk = await fetchDesk(receipt)
  return mapV1Desk(desk, actors)
}

export async function logoutSession(): Promise<void> {
  try {
    await authLogout()
  } finally {
    clearStoredActor()
  }
}

export async function submitGuestRequest(key: string, message: string): Promise<DeskPage> {
  const desk = await postGuestRequestV1(key, message)
  return mapV1Desk(desk, [])
}

export async function transferInquiry(key: string, actors: ActorOption[]): Promise<DeskPage> {
  return mapV1Desk(await postHandoff(key), actors)
}

export async function ticketAction(ticketId: string, action: string, note = ''): Promise<DeskPage> {
  const desk = await postTicketAction(ticketId, action, note)
  return mapV1Desk(desk, [])
}

export async function reassignTicket(ticketId: string, dept: string, note: string): Promise<DeskPage> {
  const desk = await postReassignV1(ticketId, dept, note)
  return mapV1Desk(desk, [])
}

export const DEPT_OPTIONS = [
  { value: 'clean', label: '客房' },
  { value: 'maintain', label: '工程' },
  { value: 'front', label: '前台' },
  { value: 'food', label: '餐饮' },
  { value: 'security', label: '安保' },
]
