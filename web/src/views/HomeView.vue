<script setup lang="ts">
import { ArrowRightOutlined, UserOutlined, ToolOutlined } from '@ant-design/icons-vue'
import heroMountain from '@/assets/hero-mountain.webp'
</script>

<template>
  <div class="page">
    <header class="hero">
      <img class="hero-img" :src="heroMountain" alt="" aria-hidden="true" />
      <div class="hero-shade" aria-hidden="true" />
      <div class="hero-inner">
        <p class="eyebrow">XINGZHAN HOTEL</p>
        <h1>星栈酒店</h1>
        <p class="hero-sub">服务协同平台 · 让每一次入住都更舒心</p>
      </div>
    </header>

    <main class="content">
      <div class="welcome">
        <span class="welcome-label">欢迎使用</span>
        <span class="welcome-sub">请选择入口，登录后继续</span>
      </div>

      <div class="portal-list">
        <router-link to="/login" class="portal-link">
          <div class="portal-card hotel-card">
            <div class="portal-icon portal-icon--guest"><UserOutlined /></div>
            <div class="portal-body">
              <h2>住客服务</h2>
              <p>提交服务需求、跟进工单与查看账单</p>
            </div>
            <div class="portal-arrow"><ArrowRightOutlined /></div>
          </div>
        </router-link>

        <router-link to="/admin/login" class="portal-link">
          <div class="portal-card hotel-card">
            <div class="portal-icon portal-icon--admin"><ToolOutlined /></div>
            <div class="portal-body">
              <h2>员工 / 管理</h2>
              <p>工单接单、协调处理与运营分析</p>
            </div>
            <div class="portal-arrow"><ArrowRightOutlined /></div>
          </div>
        </router-link>
      </div>

      <div class="footer-note">
        <span class="dot" /> 教学演示系统 · 全部数据均为合成数据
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
  height: 300px;
  overflow: hidden;
  background: #f0ede3;
}
.hero-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 62%;
}
.hero-shade {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(247, 245, 239, 0.1) 0%,
    rgba(247, 245, 239, 0.35) 45%,
    var(--surface) 100%
  );
}
.hero-inner {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 26px;
  max-width: 720px;
  margin: 0 auto;
  padding: 0 24px;
  text-align: center;
}
.eyebrow {
  margin: 0 0 8px;
  font-size: 11px;
  letter-spacing: 0.32em;
  color: var(--primary);
  font-weight: 600;
}
h1 {
  margin: 0 0 8px;
  font-size: 34px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--navy);
}
.hero-sub {
  margin: 0;
  font-size: 14px;
  color: var(--text-muted);
}

.content {
  max-width: 640px;
  margin: 0 auto;
  padding: 8px 20px 48px;
}
.welcome {
  text-align: center;
  margin: 8px 0 22px;
}
.welcome-label {
  display: block;
  font-size: 20px;
  font-weight: 600;
  color: var(--text);
}
.welcome-sub {
  display: block;
  margin-top: 6px;
  font-size: 13px;
  color: var(--text-muted);
}

.portal-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.portal-link {
  display: block;
  color: inherit;
}
.portal-card {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 18px 20px;
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}
.portal-link:hover .portal-card {
  transform: translateY(-2px);
  box-shadow: 0 12px 32px rgba(31, 51, 41, 0.12);
}
.portal-icon {
  flex: 0 0 52px;
  width: 52px;
  height: 52px;
  border-radius: 15px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  color: #fff;
}
.portal-icon--guest {
  background: linear-gradient(145deg, #3b5a48, #2f4a3c);
}
.portal-icon--admin {
  background: linear-gradient(145deg, #b89c62, #9d834e);
}
.portal-body {
  flex: 1;
  min-width: 0;
}
.portal-body h2 {
  margin: 0 0 4px;
  font-size: 17px;
  font-weight: 600;
  color: var(--text);
}
.portal-body p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--text-muted);
}
.portal-arrow {
  flex: 0 0 auto;
  color: var(--primary);
  font-size: 15px;
}

.footer-note {
  margin-top: 28px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}
.footer-note .dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--primary);
  margin-right: 6px;
  vertical-align: middle;
}

@media (max-width: 640px) {
  .hero { height: 250px; }
  h1 { font-size: 29px; }
  .content { padding: 6px 16px 40px; }
  .portal-card { padding: 16px; gap: 13px; }
}
</style>
