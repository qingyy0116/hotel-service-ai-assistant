<script setup lang="ts">
import { ArrowRightOutlined, SettingOutlined, UserOutlined } from '@ant-design/icons-vue'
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
        <p class="hero-sub">请选择入口，使用账号密码登录后继续</p>
      </div>
    </header>

    <main class="content app-home-body">
      <div class="portal-grid">
        <router-link to="/login" class="portal-link">
          <a-card class="hotel-card portal-card" hoverable>
            <div class="portal-icon portal-icon--guest"><UserOutlined /></div>
            <h2>住客端</h2>
            <p class="portal-desc">提交服务需求、查看工单进度与本次入住账单</p>
            <div class="portal-action">住客登录 <ArrowRightOutlined /></div>
          </a-card>
        </router-link>

        <router-link to="/admin/login" class="portal-link">
          <a-card class="hotel-card portal-card" hoverable>
            <div class="portal-icon portal-icon--admin"><SettingOutlined /></div>
            <h2>后台管理</h2>
            <p class="portal-desc">工单协调、运营分析与住客画像管理</p>
            <div class="portal-action">管理员登录 <ArrowRightOutlined /></div>
          </a-card>
        </router-link>
      </div>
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
.hero-sub {
  margin: 0;
  font-size: 14px;
  opacity: 0.9;
}
.content {
  max-width: 760px;
  margin: 0 auto 56px;
  padding: 28px 20px 0;
}
.portal-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.portal-link {
  display: block;
  color: inherit;
}
.portal-card {
  height: 100%;
  text-align: center;
}
.portal-icon {
  width: 56px;
  height: 56px;
  margin: 4px auto 16px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
  color: #fff;
}
.portal-icon--guest {
  background: #38bdf8;
}
.portal-icon--admin {
  background: #1d4ed8;
}
.portal-card h2 {
  margin: 0 0 8px;
  font-size: 20px;
  font-weight: 600;
}
.portal-desc {
  min-height: 44px;
  margin: 0 0 20px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-muted, #64748b);
}
.portal-action {
  font-size: 14px;
  font-weight: 500;
  color: var(--primary, #1d4ed8);
}
@media (max-width: 640px) {
  .portal-grid {
    grid-template-columns: 1fr;
  }
}
</style>
