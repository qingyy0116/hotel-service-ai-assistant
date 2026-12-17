<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ConfigProvider } from 'ant-design-vue'
import zhCN from 'ant-design-vue/es/locale/zh_CN'
import { hotelTheme } from '@/theme'
import { guestTheme } from '@/guestTheme'

const route = useRoute()

/**
 * 住客端：首页 / 住客登录 / 工作台 / 账单 → 墨绿米白主题。
 * 后台端（/admin/*）与其它页面继续用原 Cobalt 主题，互不影响。
 */
const isGuest = computed(() => {
  const p = route.path
  return p === '/' || p === '/login' || p.startsWith('/app')
})

const activeTheme = computed(() => (isGuest.value ? guestTheme : hotelTheme))
</script>

<template>
  <ConfigProvider :locale="zhCN" :theme="activeTheme">
    <div :class="isGuest ? 'guest-scope' : 'admin-scope'">
      <router-view />
    </div>
  </ConfigProvider>
</template>
