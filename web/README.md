# 星栈酒店前端（Vue 3 + Ant Design Vue）

通过 Vite 代理调用 `python app.py` 的 JSON API（`/api/v1/*`）。

## 启动

1. 在项目根目录启动后端（默认 `8765`）：

   ```powershell
   py -3 app.py
   ```

2. 安装并启动前端：

   ```powershell
   cd web
   npm install
   npm run dev
   ```

3. 浏览器打开终端里显示的地址（如 http://localhost:5173 或 http://127.0.0.1:5173）。**全程只用一种**（不要 localhost 与 127.0.0.1 混用），否则 Cookie 会话会异常。

4. 自检：浏览器访问 `http://127.0.0.1:5173/desk/api/v1/actors` 应返回 JSON；若失败，确认后端 `py -3 app.py` 在 **8765** 已启动，并 **重启** `npm run dev`。

## 配色

墨绿 `#1B4D3E`（主色）、暖金 `#C4A35A`（强调）、亚麻 `#F5F1E8`（背景），贴合酒店沉稳、待客气质。

## 代理说明

开发时请求走 `/desk/*` → `http://127.0.0.1:8765/*`，并去掉 `Origin` 头，以符合后端 `app.py` 对本机来源的校验，**无需改 Python 代码**。