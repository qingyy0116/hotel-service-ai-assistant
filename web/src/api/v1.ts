const PREFIX = '/desk/api/v1'

export type V1Actor = { id: string; name: string; role: string }

export type V1Ticket = {
  id: string
  description: string
  status: string
  status_label: string
  room: string
  dept: string
  dept_name: string
  priority: string
  alert: string | null
  assignee_id?: string | null
  assignee_name?: string | null
  actions: string[]
  needs_note: boolean
  can_reassign: boolean
  can_expedite?: boolean
  params: Record<string, unknown>
  /** 建单时间（北京时间 ISO，秒级），来自后端 tickets.created_at */
  created_at?: string | null
  profile_hints?: string[]
}

export type ChatTurn = {
  id: string; text: string; reply: string; outcome: string
  created_at: string | null; replied_at: string | null; front_ticket: string | null
}

export type V1Desk = {
  messages?: ChatTurn[]
  actor: V1Actor
  tickets: V1Ticket[]
  last_reply?: string
}

export type V1Event = {
  at: string
  actor: string
  actor_name: string
  action: string
  note: string
}

export type V1TicketDetail = {
  ticket: V1Ticket
  events: V1Event[]
}

/** 账单明细项：金额以整数分为准，amount 为格式化后的元 */
export type V1BillItem = {
  id: string
  kind: string
  kind_name: string
  title: string
  amount_cents: number
  amount: string
  occurred_at: string
}

export type V1Bill = {
  has_data: boolean
  message?: string
  guest: string
  stay: string | null
  room: string | null
  items: V1BillItem[]
  total_cents: number
  total: string
}

const TOKEN_KEY = 'hotel-desk-token'

/** 读取本标签页的会话 token（sessionStorage 按标签页隔离）。 */
export function getSessionToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setSessionToken(token: string): void {
  try {
    sessionStorage.setItem(TOKEN_KEY, token)
  } catch {
    /* sessionStorage 不可用时忽略 */
  }
}

export function clearSessionToken(): void {
  try {
    sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 忽略 */
  }
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'ApiError'
  }
}

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json()
    if (typeof data?.detail === 'string') return data.detail
  } catch {
  }
  return `请求失败 (${res.status})`
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const token = getSessionToken()
  if (token) headers.set('X-Session-Token', token)
  const res = await fetch(`${PREFIX}${path}`, {
    // 身份走 X-Session-Token 请求头（按标签页隔离）。不要改回 'include'：
    // 共享 Cookie 会让不同标签页互相覆盖身份，刷新时串号。
    credentials: 'omit',
    cache: 'no-store',
    ...init,
    headers,
  })
  if (!res.ok) {
    const detail = await parseError(res)
    if (res.status === 401) clearSessionToken()
    throw new ApiError(detail, res.status)
  }
  return res.json() as Promise<T>
}

export async function fetchActors(): Promise<V1Actor[]> {
  const data = await fetchJson<{ actors: V1Actor[] }>('/actors')
  return data.actors
}

export async function fetchSession(): Promise<{ actor: V1Actor | null }> {
  return fetchJson('/session')
}

export async function fetchDesk(receipt?: string): Promise<V1Desk> {
  const q = receipt ? `?receipt=${encodeURIComponent(receipt)}` : ''
  return fetchJson(`/desk${q}`)
}

/** 本人本次入住的账单；无数据时 has_data=false 并返回转人工提示 */
export async function fetchCurrentBill(): Promise<V1Bill> {
  return fetchJson('/bills/current')
}

export async function postSession(actor: string): Promise<V1Actor> {
  const data = await fetchJson<{ actor: V1Actor; token?: string }>('/session', {
    method: 'POST',
    body: JSON.stringify({ actor }),
  })
  // 必须先保存 token：switchActor 随后会立即调用 loadDesk() 读取身份。
  if (data.token) setSessionToken(data.token)
  return data.actor
}

export async function postGuestRequest(key: string, message: string): Promise<V1Desk> {
  const data = await fetchJson<{ key: string; desk: V1Desk }>('/requests', {
    method: 'POST',
    body: JSON.stringify({ key, message }),
  })
  return data.desk
}

export async function postHandoff(key: string): Promise<V1Desk> {
  const data = await fetchJson<{ desk: V1Desk }>(`/requests/${encodeURIComponent(key)}/handoff`, { method: 'POST' })
  return data.desk
}

export async function postTicketAction(ticketId: string, action: string, note = ''): Promise<V1Desk> {
  const data = await fetchJson<{ desk: V1Desk }>(
    `/tickets/${encodeURIComponent(ticketId)}/actions`,
    { method: 'POST', body: JSON.stringify({ action, note }) },
  )
  return data.desk
}

export async function fetchTicketDetail(ticketId: string): Promise<V1TicketDetail> {
  return fetchJson(`/tickets/${encodeURIComponent(ticketId)}`)
}

export type V1StaffOption = {
  id: string
  name: string
  dept: string
  dept_name: string
  busy: boolean
}

export async function fetchStaff(dept?: string): Promise<V1StaffOption[]> {
  const q = dept ? `?dept=${encodeURIComponent(dept)}` : ''
  const data = await fetchJson<{ staff: V1StaffOption[] }>(`/staff${q}`)
  return data.staff
}

export async function postReassign(
  ticketId: string,
  dept: string,
  note: string,
  assignee?: string,
): Promise<V1Desk> {
  const body: { dept: string; note: string; assignee?: string } = { dept, note }
  if (assignee) body.assignee = assignee
  const data = await fetchJson<{ desk: V1Desk }>(
    `/tickets/${encodeURIComponent(ticketId)}/reassign`,
    { method: 'POST', body: JSON.stringify(body) },
  )
  return data.desk
}

export async function deleteSession(): Promise<void> {
  try {
    await fetchJson('/session', { method: 'DELETE' })
  } finally {
    // 无论请求成败都清掉本地 token，避免残留失效会话。
    clearSessionToken()
  }
}

export type GuestProfilePreference = {
  type: string
  value: string
  status: string
  source_event_ids?: string[]
}

export type GuestProfile = {
  guest_id: string
  as_of: string
  preferences: GuestProfilePreference[]
  request_count?: number
  ticket_count?: number
  excluded_ticket_ids?: string[]
  own_ticket_ids?: string[]
  /** 为何暂无偏好或统计不全（如截止时点过早、送水未完成） */
  notices?: string[]
}

export type GuestDirectoryEntry = { id: string; label: string }

/** 经理检索住客（含历史），供画像页输入 G005 等 */
export async function searchGuestDirectory(q?: string): Promise<GuestDirectoryEntry[]> {
  const params = new URLSearchParams()
  if (q?.trim()) params.set('q', q.trim())
  const qs = params.toString()
  const data = await fetchJson<{ guests: GuestDirectoryEntry[] }>(`/guests${qs ? `?${qs}` : ''}`)
  return data.guests
}

/** 经理查看住客画像（对应后端 GET /guests/{id}/profile） */
export async function fetchGuestProfile(guestId: string, asOf: string): Promise<GuestProfile> {
  const q = `?as_of=${encodeURIComponent(asOf)}`
  return fetchJson(`/guests/${encodeURIComponent(guestId)}/profile${q}`)
}

/** 经理/授权员工修正画像（PATCH，写入 preference_edits） */
export async function patchGuestProfile(
  guestId: string,
  body: { pref_type: string; value: string | null; reason: string },
): Promise<GuestProfile> {
  return fetchJson(`/guests/${encodeURIComponent(guestId)}/profile`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  })
}

export const DEPT_OPTIONS = [
  { value: 'clean', label: '客房' },
  { value: 'maintain', label: '工程' },
  { value: 'front', label: '前台' },
  { value: 'food', label: '餐饮' },
  { value: 'security', label: '安保' },
]