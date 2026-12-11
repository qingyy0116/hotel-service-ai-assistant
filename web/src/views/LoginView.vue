<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { LockOutlined, UserOutlined } from '@ant-design/icons-vue'
import { login, type ActorRole, type Portal } from '@/api/auth'

const props = defineProps<{ portal: Portal }>()
const route = useRoute()
const router = useRouter()

const account = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

const title = computed(() => (props.portal === 'admin' ? '后台管理登录' : '住客登录'))
const hint = computed(() =>
  props.portal === 'admin' ? '请使用员工或经理账号登录' : '请使用您的在住账号登录',
)
const otherPortal = computed(() =>
  props.portal === 'admin' ? { path: '/login', label: '前往住客登录' } : { path: '/admin/login', label: '前往后台管理登录' },
)

function defaultHome(role: ActorRole, portal: Portal): string {
  if (portal === 'guest') return '/app'
  return role === 'manager' ? '/admin/dashboard' : '/admin/tickets'
}

async function submit() {
  if (loading.value) return
  if (!account.value.trim() || !password.value) {
    error.value = '请输入账号和密码'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const result = await login({
      account: account.value.trim(),
      password: password.value,
      portal: props.portal,
    })
    message.success(`欢迎回来，${result.actor.name}`)
    const raw = route.query.redirect
    const redirect =
      typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//') ? raw : ''
    await router.replace(redirect || defaultHome(result.actor.role, result.portal))
  } catch (e) {
    error.value = (e as Error).message || '登录失败，请稍后重试'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="page">
    <header class="hotel-brand-bar hero app-fixed-topbar app-home-hero">
      <div class="hero-deco" aria-hidden="true">
        <span class="deco deco-a" />
        <span class="deco deco-b" />
        <span class="deco deco-c" />
      </div>
      <div class="inner">
        <p class="eyebrow">XINGZHAN HOTEL</p>
        <h1>星栈酒店 · 服务协同平台</h1>
      </div>
    </header>

    <main class="content app-home-body">
      <a-card class="hotel-card login-card" :loading="loading">
        <div class="login-strip" :class="`login-strip--${portal}`" />
        <h2 class="login-title">{{ title }}</h2>
        <p class="login-hint">{{ hint }}</p>

        <a-alert
          v-if="error"
          class="login-error"
          type="error"
          :message="error"
          show-icon
          closable
          @close="error = ''"
        />

        <a-form layout="vertical" class="login-form" @submit.prevent="submit">
          <a-form-item label="账号">
            <a-input
              v-model:value="account"
              size="large"
              autocomplete="username"
              placeholder="请输入账号"
              :disabled="loading"
            >
              <template #prefix><UserOutlined /></template>
            </a-input>
          </a-form-item>
          <a-form-item label="密码">
            <a-input-password
              v-model:value="password"
              size="large"
              autocomplete="current-password"
              placeholder="请输入密码"
              :disabled="loading"
            >
              <template #prefix><LockOutlined /></template>
            </a-input-password>
          </a-form-item>
          <a-button type="primary" html-type="submit" size="large" block :loading="loading">
            登录
          </a-button>
        </a-form>

        <div class="login-links">
          <router-link :to="otherPortal.path">{{ otherPortal.label }}</router-link>
          <router-link to="/">返回首页</router-link>
        </div>
      </a-card>
    </main>
  </div>
</template>

<style scoped>
.page {
  min-height: 100vh;
}
.hero {
  padding: 20px 24px 16px;
  position: relative;
}
.app-home-hero {
  min-height: auto;
}
.app-home-body {
  padding-top: 120px;
}
.hero-deco {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
}
.deco {
  position: absolute;
  border-radius: 16px;
  opacity: 0.55;
}
.deco-a {
  width: 140px;
  height: 140px;
  right: 8%;
  top: 18%;
  background: rgba(96, 165, 250, 0.35);
  transform: rotate(12deg);
}
.deco-b {
  width: 220px;
  height: 72px;
  right: 14%;
  bottom: 22%;
  background: rgba(255, 255, 255, 0.12);
}
.deco-c {
  width: 64px;
  height: 64px;
  left: 12%;
  bottom: 28%;
  background: rgba(147, 197, 253, 0.4);
  border-radius: 50%;
}
.inner {
  max-width: 720px;
  margin: 0 auto;
}
.eyebrow {
  letter-spacing: 0.35em;
  font-size: 12px;
  opacity: 0.85;
  margin: 0 0 8px;
}
h1 {
  margin: 0 0 12px;
  font-size: 28px;
  font-weight: 600;
}
.content {
  max-width: 440px;
  margin: 0 auto 56px;
  padding: 28px 20px 0;
}
.login-card {
  position: relative;
  overflow: hidden;
}
.login-strip {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 4px;
  background: var(--primary, #1d4ed8);
}
.login-strip--guest {
  background: #38bdf8;
}
.login-strip--admin {
  background: #1e3a8a;
}
.login-title {
  margin: 4px 0 4px;
  font-size: 22px;
  font-weight: 600;
  text-align: center;
}
.login-hint {
  margin: 0 0 20px;
  font-size: 13px;
  color: var(--text-muted, #64748b);
  text-align: center;
}
.login-error {
  margin-bottom: 16px;
}
.login-form {
  margin-top: 8px;
}
.login-links {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-top: 20px;
  font-size: 13px;
}
</style>
