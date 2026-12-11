<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()

function goHome() {
  void router.replace('/')
}
</script>

<template>
  <div class="forbidden-page">
    <a-card class="hotel-card forbidden-card">
      <a-result status="403" title="403" sub-title="抱歉，当前账号无权访问该页面">
        <template #extra>
          <a-button type="primary" @click="goHome">返回首页</a-button>
        </template>
      </a-result>
    </a-card>
  </div>
</template>

<style scoped>
.forbidden-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.forbidden-card {
  width: 100%;
  max-width: 520px;
}
</style>
