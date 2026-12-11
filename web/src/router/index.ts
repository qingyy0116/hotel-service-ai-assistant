import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import HomeView from '@/views/HomeView.vue'
import LoginView from '@/views/LoginView.vue'
import ForbiddenView from '@/views/ForbiddenView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import ManagerLayout from '@/layouts/ManagerLayout.vue'
import ManagerDashboard from '@/views/manager/DashboardView.vue'
import ManagerTickets from '@/views/manager/TicketsView.vue'
import ManagerCoordination from '@/views/manager/CoordinationView.vue'
import ManagerProfile from '@/views/manager/ProfileView.vue'
import AnalyticsView from '@/views/manager/AnalyticsView.vue'
import BillView from '@/views/BillView.vue'
import { clearSessionToken, getSessionToken, setUnauthorizedHandler } from '@/api/v1'
import { fetchMe, type ActorRole, type MeResult, type Portal } from '@/api/auth'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    requiresAuth?: boolean
    portal?: Portal
    roles?: ActorRole[]
  }
}

const routes: RouteRecordRaw[] = [
  { path: '/', name: 'home', component: HomeView, meta: { public: true } },
  {
    path: '/login',
    name: 'guest-login',
    component: LoginView,
    props: { portal: 'guest' },
    meta: { public: true, portal: 'guest' },
  },
  {
    path: '/app',
    name: 'workbench',
    component: WorkbenchView,
    props: { role: 'guest' },
    meta: { requiresAuth: true, portal: 'guest', roles: ['guest'] },
  },
  {
    path: '/app/bill',
    name: 'bill',
    component: BillView,
    meta: { requiresAuth: true, portal: 'guest', roles: ['guest'] },
  },
  {
    path: '/admin/login',
    name: 'admin-login',
    component: LoginView,
    props: { portal: 'admin' },
    meta: { public: true, portal: 'admin' },
  },
  {
    path: '/admin',
    component: ManagerLayout,
    meta: { requiresAuth: true, portal: 'admin', roles: ['manager', 'staff'] },
    children: [
      {
        path: '/admin/dashboard',
        name: 'manager-dashboard',
        component: ManagerDashboard,
        meta: { requiresAuth: true, portal: 'admin', roles: ['manager'] },
      },
      {
        path: '/admin/analytics',
        name: 'manager-analytics',
        component: AnalyticsView,
        meta: { requiresAuth: true, portal: 'admin', roles: ['manager'] },
      },
      {
        path: '/admin/tickets',
        name: 'manager-tickets',
        component: ManagerTickets,
        meta: { requiresAuth: true, portal: 'admin', roles: ['manager', 'staff'] },
      },
      {
        path: '/admin/coordination',
        name: 'manager-coordination',
        component: ManagerCoordination,
        meta: { requiresAuth: true, portal: 'admin', roles: ['manager', 'staff'] },
      },
      {
        path: '/admin/profile',
        name: 'manager-profile',
        component: ManagerProfile,
        meta: { requiresAuth: true, portal: 'admin', roles: ['manager'] },
      },
    ],
  },
  { path: '/403', name: 'forbidden', component: ForbiddenView, meta: { public: true } },
  { path: '/:pathMatch(.*)*', redirect: '/', meta: { public: true } },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

const ME_TTL = 30_000
let meCache: { token: string; me: MeResult; at: number } | null = null
/** 守卫自身在校验 /auth/me 时，401 由守卫处理，避免回调重复跳转。 */
let verifying = false

function forgetMe() {
  meCache = null
  clearSessionToken()
}

/** 缓存以 token 为键：登录换 token 后缓存自然失效，无需额外清理。 */
async function resolveMe(token: string): Promise<MeResult | null> {
  if (meCache && meCache.token === token && Date.now() - meCache.at < ME_TTL) {
    return meCache.me
  }
  verifying = true
  try {
    const me = await fetchMe()
    meCache = { token, me, at: Date.now() }
    return me
  } catch {
    forgetMe()
    return null
  } finally {
    verifying = false
  }
}

function defaultHome(role: ActorRole, portal: Portal): string {
  if (portal === 'guest') return '/app'
  return role === 'manager' ? '/admin/dashboard' : '/admin/tickets'
}

function loginTarget(portal: Portal | undefined, redirect: string) {
  return {
    path: portal === 'admin' ? '/admin/login' : '/login',
    query: { redirect },
  }
}

router.beforeEach(async (to) => {
  // 兼容管理端子视图里遗留的 /manager/* 深链接：catch-all 会先把它重定向到 /，
  // 原始路径保存在 redirectedFrom，这里再导向 /admin/* 交给守卫统一鉴权。
  const legacyPath = to.path === '/' && to.redirectedFrom ? to.redirectedFrom.path : to.path
  if (legacyPath === '/manager' || legacyPath.startsWith('/manager/')) {
    const tail = legacyPath.slice('/manager'.length)
    return {
      path: tail ? `/admin${tail}` : '/admin/dashboard',
      query: to.query,
      hash: to.hash,
      replace: true,
    }
  }

  const meta = to.meta
  const token = getSessionToken()

  // 1. 公开页：已登录且 portal 匹配时直接落到该端首页，否则放行。
  if (meta.public) {
    if (token && meta.portal) {
      const me = await resolveMe(token)
      if (me?.actor && me.portal === meta.portal) {
        return { path: defaultHome(me.actor.role, me.portal), replace: true }
      }
    }
    return true
  }

  if (!meta.requiresAuth) return true

  // 2. 无 token → 对应登录页，带上原始地址。
  if (!token) return loginTarget(meta.portal, to.fullPath)

  // 3. 有 token → 校验 /auth/me（30 秒缓存）；失败清 token 回登录页。
  const me = await resolveMe(token)
  if (!me || !me.actor) return loginTarget(meta.portal, to.fullPath)

  // 4. 会话 portal 与路由 portal 不符 → 403。
  if (me.portal !== meta.portal) return { path: '/403', replace: true }

  // 5. 角色不在允许列表 → 403。
  if (meta.roles && !meta.roles.includes(me.actor.role)) {
    return { path: '/403', replace: true }
  }

  // /admin 只是父路由，按角色落到默认首页，避免出现空的 router-view。
  if (to.path === '/admin' || to.path === '/admin/') {
    return { path: defaultHome(me.actor.role, 'admin'), replace: true }
  }

  return true
})

// 页面内任意请求（轮询、刷新等）返回 401 时，主动把用户送回登录页。
setUnauthorizedHandler(() => {
  if (verifying) return
  const current = router.currentRoute.value
  if (!current.meta.requiresAuth) return
  void router.replace(loginTarget(current.meta.portal, current.fullPath))
})

export default router
