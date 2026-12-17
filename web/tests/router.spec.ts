import { describe, it, expect, vi, beforeEach } from 'vitest'

// 拦截 token 存储与身份接口，集中测试守卫的跳转决策。
const tokenStore = { value: null as string | null }
vi.mock('@/api/v1', () => ({
  getSessionToken: () => tokenStore.value,
  clearSessionToken: () => { tokenStore.value = null },
  setUnauthorizedHandler: () => {},
}))

const meResult = { value: null as null | { actor: { id: string; role: string; name: string }; portal: string; expires_at: string } }
vi.mock('@/api/auth', () => ({
  fetchMe: async () => {
    if (!meResult.value) throw new Error('401')
    return meResult.value
  },
}))

describe('路由守卫', () => {
  beforeEach(() => {
    tokenStore.value = null
    meResult.value = null
    vi.resetModules()
  })

  async function freshRouter() {
    const mod = await import('@/router')
    return mod.default
  }

  it('无 token 访问住客工作台 → 跳登录页并带 redirect', async () => {
    const router = await freshRouter()
    await router.push('/app')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/app')
  })

  it('无 token 访问后台 → 跳后台登录页', async () => {
    const router = await freshRouter()
    await router.push('/admin/tickets')
    expect(router.currentRoute.value.path).toBe('/admin/login')
  })

  it('住客身份访问后台 → 403', async () => {
    tokenStore.value = 'guest-token'
    meResult.value = {
      actor: { id: 'G301', role: 'guest', name: '住客' },
      portal: 'guest',
      expires_at: '2026-01-01T00:00:00Z',
    }
    const router = await freshRouter()
    await router.push('/admin/tickets')
    expect(router.currentRoute.value.path).toBe('/403')
  })

  it('员工身份访问经理专属页 → 403', async () => {
    tokenStore.value = 'staff-token'
    meResult.value = {
      actor: { id: 'S001', role: 'staff', name: '员工' },
      portal: 'admin',
      expires_at: '2026-01-01T00:00:00Z',
    }
    const router = await freshRouter()
    await router.push('/admin/dashboard')
    expect(router.currentRoute.value.path).toBe('/403')
  })

  it('员工身份访问工单页 → 放行', async () => {
    tokenStore.value = 'staff-token'
    meResult.value = {
      actor: { id: 'S001', role: 'staff', name: '员工' },
      portal: 'admin',
      expires_at: '2026-01-01T00:00:00Z',
    }
    const router = await freshRouter()
    await router.push('/admin/tickets')
    expect(router.currentRoute.value.path).toBe('/admin/tickets')
  })

  it('遗留 /manager 深链 → 重定向到 /admin 对应路径', async () => {
    tokenStore.value = 'staff-token'
    meResult.value = {
      actor: { id: 'S001', role: 'staff', name: '员工' },
      portal: 'admin',
      expires_at: '2026-01-01T00:00:00Z',
    }
    const router = await freshRouter()
    await router.push('/manager/tickets')
    expect(router.currentRoute.value.path).toBe('/admin/tickets')
  })
})
