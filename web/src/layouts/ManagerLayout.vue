<script setup lang="ts">
import { computed, onMounted, provide, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  AlertOutlined,
  BarChartOutlined,
  DashboardOutlined,
  LogoutOutlined,
  ReloadOutlined,
  UnorderedListOutlined,
  UserOutlined,
} from '@ant-design/icons-vue'
import { clearStoredActor, logoutSession } from '@/api/desk'
import { useManagerDesk } from '@/composables/useManagerDesk'

const router = useRouter()
const route = useRoute()
const { loading, desk, error, refresh } = useManagerDesk()

provide('managerRefresh', refresh)

const selectedKeys = computed(() => {
  const name = route.name as string | undefined
  if (name === 'manager-analytics') return ['analytics']
  if (name === 'manager-tickets') return ['tickets']
  if (name === 'manager-coordination') return ['coordination']
  if (name === 'manager-profile') return ['profile']
  return ['dashboard']
})

const isManager = computed(() => desk.value?.actor?.role === 'manager')

// 员工只能看到「全店工单」「待协调」，经理可见全部菜单。
const menuItems = computed(() => [
  ...(isManager.value ? [{ key: 'dashboard', label: '仪表盘' }] : []),
  ...(isManager.value ? [{ key: 'analytics', label: '运营分析' }] : []),
  { key: 'tickets', label: '全店工单' },
  { key: 'coordination', label: '待协调' },
  ...(isManager.value ? [{ key: 'profile', label: '住客画像' }] : []),
])

async function ensureManager() {
  await refresh()
  if (error.value) {
    message.error(error.value)
    clearStoredActor()
    await router.replace('/admin/login')
    return
  }
  const role = desk.value?.actor?.role
  if (role !== 'manager' && role !== 'staff') {
    message.warning('请使用员工或经理账号登录')
    await router.replace('/admin/login')
  }
}

onMounted(ensureManager)

watch(error, (e) => {
  if (e) message.error(e)
})

async function logout() {
  try {
    await logoutSession()
  } finally {
    clearStoredActor()
    await router.push('/admin/login')
  }
}

function go(key: string) {
  const map: Record<string, string> = {
    dashboard: '/admin/dashboard',
    analytics: '/admin/analytics',
    tickets: '/admin/tickets',
    coordination: '/admin/coordination',
    profile: '/admin/profile',
  }
  router.push(map[key] ?? (isManager.value ? '/admin/dashboard' : '/admin/tickets'))
}

function onMenuClick(info: { key: string | number }) {
  go(String(info.key))
}
</script>

<template>
  <a-layout class="mgr-root">
    <a-layout-sider class="mgr-sider" :width="220" theme="dark">
      <div class="sider-brand">星栈酒店 · 管理台</div>
      <a-menu theme="dark" mode="inline" :selected-keys="selectedKeys" @click="onMenuClick">
        <a-menu-item v-for="item in menuItems" :key="item.key">
          <template #icon>
            <DashboardOutlined v-if="item.key === 'dashboard'" />
            <BarChartOutlined v-else-if="item.key === 'analytics'" />
            <UnorderedListOutlined v-else-if="item.key === 'tickets'" />
            <AlertOutlined v-else-if="item.key === 'coordination'" />
            <UserOutlined v-else />
          </template>
          {{ item.label }}
        </a-menu-item>
      </a-menu>
    </a-layout-sider>
    <a-layout class="mgr-main">
      <a-layout-header class="mgr-header hotel-brand-bar">
        <span class="hdr-title">管理工作台</span>
        <div v-if="desk" class="hdr-user">{{ desk.actor.name }}</div>
        <a-space class="hdr-actions">
          <a-button ghost size="small" :loading="loading" @click="refresh">
            <template #icon><ReloadOutlined /></template>
            刷新
          </a-button>
          <a-button ghost size="small" @click="logout">
            <template #icon><LogoutOutlined /></template>
            退出登录
          </a-button>
        </a-space>
      </a-layout-header>
      <a-layout-content class="mgr-content page-surface">
        <router-view v-slot="{ Component }">
          <a-spin :spinning="loading">
            <component :is="Component" :desk="desk" @refresh="refresh" />
          </a-spin>
        </router-view>
      </a-layout-content>
    </a-layout>
  </a-layout>
</template>

<style scoped>
.mgr-root {
  min-height: 100vh;
}
.mgr-sider {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  height: 100vh;
  z-index: 100;
  overflow: auto;
  background: #0f172a !important;
  border-right: 1px solid rgba(255, 255, 255, 0.06);
}
.mgr-main {
  margin-left: 220px;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.sider-brand {
  padding: 20px 16px;
  font-weight: 600;
  color: #f8fafc;
  font-size: 14px;
  line-height: 1.4;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.mgr-header {
  position: fixed;
  top: 0;
  right: 0;
  left: 220px;
  z-index: 1000;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 24px !important;
  height: 56px;
  line-height: 56px;
  box-shadow: 0 4px 16px rgba(10, 36, 99, 0.18);
}
.hdr-title {
  color: #fff;
  font-weight: 600;
  font-size: 16px;
}
.hdr-user {
  color: #fff;
  flex: 1;
  font-size: 14px;
  opacity: 0.9;
}
.hdr-actions {
  margin-left: auto;
}
.mgr-content {
  flex: 1;
  padding: 24px;
  padding-top: calc(56px + 24px);
  min-height: 0;
}
/* 多端适配：窄屏把侧栏变成顶部横滑菜单，主区占满宽度。
   此前仅对运营分析页生效，现覆盖全部后台页面。 */
@media (max-width: 760px) {
  .mgr-root { display: block }
  .mgr-sider {
    position: static;
    width: 100% !important;
    max-width: none !important;
    height: auto;
    overflow: visible;
  }
  .sider-brand { display: none }
  .mgr-sider :deep(.ant-menu) { display: flex; overflow-x: auto; border-inline-end: none !important }
  .mgr-sider :deep(.ant-menu-item) {
    flex: 1 0 auto;
    width: auto;
    padding-inline: 10px !important;
    text-align: center;
  }
  .mgr-main { margin-left: 0; min-width: 0; width: 100% }
  .mgr-header { position: sticky; left: 0; gap: 8px; padding: 0 10px !important; height: auto; min-height: 52px; line-height: normal; flex-wrap: wrap; padding-block: 8px !important }
  .hdr-title { font-size: 15px }
  .mgr-content { padding: 16px 10px; padding-top: 16px }
}
@media (min-width: 761px) and (max-width: 1100px) {
  .mgr-content { padding: 18px 14px; padding-top: calc(56px + 18px) }
}
</style>
