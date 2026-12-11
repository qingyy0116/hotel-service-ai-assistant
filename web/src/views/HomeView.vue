<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { clearStoredActor, loadDesk, switchActor, type ActorOption } from '@/api/desk'

const router = useRouter()
const loading = ref(false)
const actors = ref<ActorOption[]>([])
const roleTab = ref<'guest' | 'staff' | 'manager'>('guest')
const selectedId = ref<string>()

const roleTabs = [
  { key: 'guest' as const, title: '住客端' },
  { key: 'staff' as const, title: '员工端' },
  { key: 'manager' as const, title: '管理端' },
]

const filtered = computed(() => actors.value.filter((a) => a.role === roleTab.value))

watch(roleTab, () => {
  selectedId.value = undefined
})

onMounted(async () => {
  loading.value = true
  try {
    const page = await loadDesk()
    actors.value = page.actors
    if (!page.actor) clearStoredActor()
  } catch (e) {
    message.error((e as Error).message || '暂时无法连接服务，请稍后重试')
  } finally {
    loading.value = false
  }
})

async function enter() {
  if (!selectedId.value) {
    message.warning('请选择身份')
    return
  }
  loading.value = true
  try {
    const hint = filtered.value.find((a) => a.id === selectedId.value)
    const page = await switchActor(selectedId.value, hint)
    const actor = page.actor
    if (!actor) {
      message.error('切换身份失败，请重试')
      return
    }
    message.success(`已进入：${actor.name}`)
    if (actor.role === 'manager') {
      await router.push({ name: 'manager-dashboard' })
    } else {
      await router.push({ name: 'workbench', params: { role: actor.role } })
    }
  } catch (e) {
    message.error((e as Error).message)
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
      <a-card class="hotel-card entry-card" :loading="loading">
        <div class="entry-strip" :class="`entry-strip--${roleTab}`" />
        <a-tabs v-model:activeKey="roleTab" centered size="large" class="role-tabs">
          <a-tab-pane v-for="tab in roleTabs" :key="tab.key" :tab="tab.title" />
        </a-tabs>

        <a-form layout="vertical" class="entry-form" @submit.prevent="enter">
          <a-form-item :label="roleTab === 'guest' ? '账号（当前在住）' : '账号'">
            <a-select
              v-model:value="selectedId"
              show-search
              placeholder="请选择账号"
              :options="filtered.map((a) => ({ value: a.id, label: `${a.name}（${a.id}）` }))"
              style="width: 100%"
            />
            <div v-if="roleTab === 'guest'" class="field-hint">
              仅数据包内在住客人可在此登录；经理画像里可查历史住客（如 G005）。
            </div>
          </a-form-item>
          <a-button type="primary" html-type="submit" size="large" block :loading="loading">
            进入工作台
          </a-button>
        </a-form>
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
  max-width: 520px;
  margin: 0 auto 56px;
  padding: 28px 20px 0;
}
.role-tabs {
  margin-bottom: 4px;
}
.entry-form {
  margin-top: 8px;
}
.entry-card {
  position: relative;
  overflow: hidden;
}
.entry-strip {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 4px;
  background: var(--primary, #1d4ed8);
  transition: background 0.25s ease;
}
.entry-strip--guest {
  background: #38bdf8;
}
.entry-strip--staff {
  background: #1d4ed8;
}
.entry-strip--manager {
  background: #1e3a8a;
}
.field-hint {
  margin-top: 8px;
  font-size: 12px;
  color: #64748b;
  line-height: 1.45;
}
</style>