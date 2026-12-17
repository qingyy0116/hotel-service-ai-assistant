<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { LockOutlined, UserOutlined, ArrowLeftOutlined } from '@ant-design/icons-vue'
import { login, type ActorRole, type Portal } from '@/api/auth'
import heroMountain from '@/assets/hero-mountain.webp'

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
  props.portal === 'admin'
    ? { path: '/login', label: '前往住客登录' }
    : { path: '/admin/login', label: '员工 / 管理入口' },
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
  <div class="page" :class="{ 'login-admin': portal === 'admin' }">
    <header class="hero">
      <img v-if="portal === 'guest'" class="hero-img" :src="heroMountain" alt="" aria-hidden="true" />
      <div class="hero-shade" aria-hidden="true" />
      <div class="hero-inner">
        <p class="eyebrow">XINGZHAN HOTEL</p>
        <h1>{{ title }}</h1>
      </div>
    </header>

    <main class="content">
      <div class="login-card hotel-card">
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
          <router-link :to="otherPortal.path">
            <ArrowLeftOutlined v-if="portal === 'admin'" /> {{ otherPortal.label }}
          </router-link>
          <router-link to="/">返回首页</router-link>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped>
.page {
  min-height: 100vh;
  background: var(--surface);
}

.hero {
  position: relative;
  height: 230px;
  overflow: hidden;
  background: #f0ede3;
}
.hero-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 60%;
}
.hero-shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgba(247,245,239,0.15) 0%, rgba(247,245,239,0.5) 55%, var(--surface) 100%);
}
.hero-inner {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 20px;
  max-width: 440px;
  margin: 0 auto;
  padding: 0 24px;
  text-align: center;
}
.eyebrow {
  margin: 0 0 8px;
  font-size: 11px;
  letter-spacing: 0.3em;
  color: var(--primary);
  font-weight: 600;
}
h1 {
  margin: 0;
  font-size: 26px;
  font-weight: 600;
  color: var(--navy);
}

.content {
  max-width: 440px;
  margin: -18px auto 48px;
  padding: 0 20px;
  position: relative;
  z-index: 1;
}
.login-card {
  padding: 28px 26px 24px;
  border-radius: 18px;
}
.login-hint {
  margin: 0 0 22px;
  font-size: 13px;
  color: var(--text-muted);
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
  margin-top: 22px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
  font-size: 13px;
  color: var(--primary);
}

@media (max-width: 640px) {
  .hero { height: 200px; }
  .content { padding: 0 16px; }
  .login-card { padding: 24px 20px 20px; }
}

/* 后台登录保持原有蓝色极简风格，不跟随住客端改造 */
.login-admin .hero {
  height: auto;
  padding: 26px 24px 22px;
  background: linear-gradient(180deg, #0f172a 0%, #1e3a8a 100%);
}
.login-admin .hero-shade { display: none; }
.login-admin .hero-inner {
  position: static;
  max-width: 440px;
  text-align: left;
}
.login-admin .eyebrow { color: rgba(255,255,255,0.75); }
.login-admin h1 { color: #fff; font-size: 24px; }
.login-admin .content { margin: 28px auto 48px; z-index: 0; }
.login-admin .login-card { border-radius: 12px; }
.login-admin .login-links { color: #1d4ed8; }
</style>
