import { clearSessionToken, fetchJson, setSessionToken } from '@/api/v1'

export type Portal = 'guest' | 'admin'
export type ActorRole = 'guest' | 'staff' | 'manager'

export type AuthActor = {
  id: string
  name: string
  role: ActorRole
}

export type LoginPayload = {
  account: string
  password: string
  portal: Portal
}

export type LoginResult = {
  token: string
  actor: AuthActor
  portal: Portal
  expires_at: number
}

export type MeResult = {
  actor: AuthActor | null
  portal: Portal
  expires_at: number
}

/** 账号密码登录；成功后立即保存 token，后续请求才会带上 X-Session-Token。 */
export async function login(payload: LoginPayload): Promise<LoginResult> {
  const data = await fetchJson<LoginResult>('/auth/login', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  setSessionToken(data.token)
  return data
}

export async function logout(): Promise<void> {
  try {
    await fetchJson<{ ok: boolean }>('/auth/logout', { method: 'POST' })
  } finally {
    // 无论后端是否可达，都清掉本地会话。
    clearSessionToken()
  }
}

export function fetchMe(): Promise<MeResult> {
  return fetchJson<MeResult>('/auth/me')
}

export function changePassword(oldPassword: string, newPassword: string): Promise<{ ok: boolean }> {
  return fetchJson<{ ok: boolean }>('/auth/password', {
    method: 'POST',
    body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
  })
}
