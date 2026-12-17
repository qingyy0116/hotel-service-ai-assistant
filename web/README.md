# 星栈酒店前端（Vue 3 + Ant Design Vue）

基于 Vite 的单页应用，通过 `/desk/*` 代理调用后端 JSON API（`/api/v1/*`）。
提供住客端（`/`、`/login`、`/app`）与后台端（`/admin/login`、`/admin/*`）两个入口。

## 启动

1. 在项目根目录启动后端（默认 `8765`）：

   ```bash
   python app.py
   ```

2. 安装并启动前端：

   ```bash
   cd web
   npm install
   npm run dev
   ```

3. 浏览器打开终端里显示的地址（默认 http://127.0.0.1:5173）。开发时请以终端显示的地址为准。

4. 自检：访问 `http://127.0.0.1:5173/desk/api/v1/actors` 应返回 JSON（未登录返回 401 属正常）；若连接失败，确认后端已在 8765 启动，并重启 `npm run dev`。

## 登录与会话

- 住客端：`/login` → 住客账号 → `/app`；后台端：`/admin/login` → 员工或经理账号 → `/admin/*`。
- 身份通过响应中的会话 token 传递，前端存放在当前标签页的 `sessionStorage`，请求时以 `X-Session-Token` 头发送；不用跨标签页共享 Cookie，避免多标签串号。
- 路由守卫按「是否登录 + 入口（guest/admin）+ 角色」校验并缓存 `/auth/me`（30 秒）；401 会清 token 并跳转对应登录页。

## 配色

按入口分为两套主题，`App.vue` 根据路由自动切换，互不干扰：

- **住客端**（`/`、`/login`、`/app/*`）：墨绿 + 暖米白 + 金色点缀的克制风格，主色 `#2F4A3C`、背景 `#F7F5EF`。主题 token 在 `src/guestTheme.ts`，CSS 变量由 `global.css` 的 `.guest-scope` 覆盖，头图在 `src/assets/hero-mountain.webp`。
- **后台端**（`/admin/*`）：蓝白 Cobalt 主题，主色 `#1D4ED8`。主题 token 在 `src/theme.ts`。

后台登录页 `/admin/login` 保持蓝色极简风格（见 `LoginView.vue` 的 `.login-admin` 样式）。

## 代理说明

开发时请求走 `/desk/*` → `http://127.0.0.1:8765/*` 并去掉 `/desk` 前缀与 `Origin` 头，以符合后端来源校验。生产由 nginx 做同样的反代（见 `docs/deployment.md`）。构建时可用 `VITE_API_BASE` 覆盖默认 API 前缀 `/desk/api/v1`。

## 质量与测试

```bash
npm run typecheck     # TypeScript 类型检查
npm run test          # Vitest 单元测试（uuid 降级 / 工单分组 / 路由守卫）
npm run lint          # ESLint 检查
npm run format:check  # Prettier 格式检查
npm run build         # 类型检查 + 生产构建
```

测试位于 `tests/`，Vitest 使用 jsdom 环境。

## 目录结构

- `src/api/`：请求层，`v1.ts` 统一封装 fetch（token 注入、401 跳转、错误解析），`asr.ts` 复用它。
- `src/composables/`：组合式逻辑，含 `useWorkbenchPolling`（住客轮询）、`useWorkbenchLayout`（滚动高度）、`useVoiceInput`、`useManagerDesk`。
- `src/components/workbench/TicketItemCard.vue`：住客/员工共用的工单卡片。
- `src/utils/ticketGroups.ts`：工单状态分组与部门枚举（部门常量 `DEPT_OPTIONS` 的唯一数据源）。
- `src/views/`、`src/layouts/`：页面与管理台布局，已做移动端/平板/桌面多端适配。
