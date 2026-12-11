const SESSION_KEY = 'hotel-desk-actor'

import {
  clearSessionToken,
  fetchActors,
  postHandoff,
  type ChatTurn,
  fetchDesk,
  fetchSession,
  postGuestRequest as postGuestRequestV1,
  postReassign as postReassignV1,
  postSession,
  postTicketAction,
  deleteSession as deleteSessionV1,
  type V1Desk,
  type V1Ticket,
} from '@/api/v1'

function storeActor(actor: ActorOption) {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(actor))
}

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

function actorsToOptions(list: { id: string; name: string; role: string }[]): ActorOption[] {
  return list.map((a) => ({
    id: a.id,
    name: a.name,
    role: (a.role === 'guest' || a.role === 'manager' ? a.role : 'staff') as ActorOption['role'],
  }))
}

export async function loadDesk(query = ''): Promise<DeskPage> {
  const receipt = query.match(/receipt=([^&]+)/)?.[1]
  const [actorList, session] = await Promise.all([fetchActors(), fetchSession()])
  const actors = actorsToOptions(actorList)
  if (!session.actor) {
    return { actors, tickets: [] }
  }
  const desk = await fetchDesk(receipt)
  return mapV1Desk(desk, actors)
}

export async function logoutSession(): Promise<void> {
  await deleteSessionV1()
  clearStoredActor()
}

export async function switchActor(actorId: string, hint?: ActorOption): Promise<DeskPage> {
  const actor = await postSession(actorId)
  const page = await loadDesk()
  if (page.actor?.id !== actor.id) {
    throw new Error(`无法以「${hint?.name || actorId}」登录，请重试`)
  }
  storeActor(page.actor)
  return page
}

export async function submitGuestRequest(key: string, message: string): Promise<DeskPage> {
  const actors = actorsToOptions(await fetchActors())
  const desk = await postGuestRequestV1(key, message)
  return mapV1Desk(desk, actors)
}

export async function transferInquiry(key: string, actors: ActorOption[]): Promise<DeskPage> {
  return mapV1Desk(await postHandoff(key), actors)
}

export async function ticketAction(ticketId: string, action: string, note = ''): Promise<DeskPage> {
  const actors = actorsToOptions(await fetchActors())
  const desk = await postTicketAction(ticketId, action, note)
  return mapV1Desk(desk, actors)
}

export async function reassignTicket(ticketId: string, dept: string, note: string): Promise<DeskPage> {
  const actors = actorsToOptions(await fetchActors())
  const desk = await postReassignV1(ticketId, dept, note)
  return mapV1Desk(desk, actors)
}

export const DEPT_OPTIONS = [
  { value: 'clean', label: '客房' },
  { value: 'maintain', label: '工程' },
  { value: 'front', label: '前台' },
  { value: 'food', label: '餐饮' },
  { value: 'security', label: '安保' },
]