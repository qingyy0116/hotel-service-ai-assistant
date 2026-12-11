# 阿里云 ECS 部署指南（单域名 · 双端登录）

> 本文面向**在服务器上执行的部署 agent**：有 `deploy/setup.sh` 一键脚本、可直接用的配置模板、可判定成败的验收脚本。
> 照着「快速部署」走即可；「分步说明」「故障处理」用于排错。

## 交付目标（验收口径）

对外提供**两个需登录的界面**，共用一个域名、一张证书、一个后端进程：

| 界面 | 地址 | 可登录角色 | 主要功能 |
|---|---|---|---|
| 住客端 | `https://域名/` → `/login` → `/app` | `guest` | AI 服务对话、提交需求、转人工、我的账单、我的工单 |
| 后台端 | `https://域名/admin/login` → `/admin/dashboard` | `manager` / `staff` | 仪表盘、运营分析、全店工单、待协调、住客画像 |

**必须满足的鉴权语义**（`scripts/smoke_test.py` 会自动逐条验证）：

- 未登录访问任何业务接口 → 401；免密切换 `POST /session` → 403（生产禁用）。
- 住客 token 调后台接口 → 403；后台 token 调住客接口 → 403；住客只能看自己本次入住的工单。
- 员工（`staff`）可看工单/待协调，但看不了运营分析/住客画像（→ 403）。
- 住客会话与后台会话互不串号；退出登录后旧 token 立即失效（401）。

---

## 0. 前置条件（部署 agent 先确认）

- 一台阿里云 ECS：Ubuntu 22.04 / Alibaba Cloud Linux 3，建议 2 vCPU / 4 GiB 起。
- 一个**已解析到本机公网 IP** 的域名 `DOMAIN`；中国大陆地域对外提供 Web 服务需完成 **ICP 备案**。
- 安全组放行：入站 `80`、`443`；`22` 仅你的办公 IP；**不要放行 8765**（后端只监听 127.0.0.1）。
- 以 **root** 执行脚本（`sudo -E` 以保留环境变量）。
- 数据包**无需你准备**：仓库自带 `scripts/make_demo_pack.py`，可生成一份完全合成的演示数据（虚构房号/姓名/账单/工单，不含真实个人信息），直接用于部署。若日后有原始数据包，见文末「换成原始数据包」。

---

## 1. 快速部署（推荐，一条命令）

```bash
# ① 拉代码（公开仓库；私有仓库请配置 deploy key）
git clone https://github.com/qingyy0116/hotel-service-ai-assistant.git /srv/hotel/app

# ② 设置域名并执行一键脚本
export DOMAIN=hotel.example.com      # ← 换成你的真实域名
sudo -E bash /srv/hotel/app/deploy/setup.sh
```

脚本幂等、可重复执行，完成以下 13 步：

1. 检查环境（root / 域名 / 必需命令）
2. 安装系统依赖（python3-venv、nginx、git、certbot；Node 需自备或见故障处理）
3. 创建运行用户 `hotel` 与目录 `/var/lib/hotel`
4. 拉取/更新代码（已存在则 `reset --hard` 到远端分支）
5. 建 Python venv 并安装 `backend/requirements.txt`
6. 安装前端依赖并 `npm run build` → `web/dist`
7. 生成合成数据包（已存在则不覆盖）并校验
8. 写生产配置 `config.yaml` / `hotel.env`（已存在则不覆盖，保护已改口令）
9. 安装并启用 systemd 服务 `hotel.service`
10. 启动后端，等待 `/healthz` 通过
11. 安装 nginx 引导配置（仅 HTTP，供证书校验）
12. 申请 Let's Encrypt 证书（webroot 方式，不改我方 nginx 配置），安装正式 HTTPS 配置
13. **自动验收**：直连后端跑 `smoke_test.py --read-only`，并探测公网 HTTPS 入口

**脚本结束即部署完成**，末尾会打印住客端/后台端地址、凭据文件路径、日志查看命令。

常用可覆盖变量（在 `sudo -E bash ...` 前 `export`）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `DOMAIN` | 必填 | 已解析到本机的域名 |
| `REPO_URL` | 公开仓库地址 | 私有仓库改成你的地址 |
| `BRANCH` | `main` | 部署分支 |
| `PORT` | `8765` | 后端端口（仅本机监听） |
| `SKIP_CERT=1` | 0 | 用阿里云证书/SLB 时跳过 certbot，需自设 `CERT_PATH`/`KEY_PATH` |
| `SKIP_BUILD=1` | 0 | 已有 `web/dist` 时跳过前端构建 |
| `NODE_BIN` | 自动探测 | npm 所在目录（多版本 Node 时指定） |
| `PYPI_MIRROR` / `NPM_MIRROR` | 国内镜像 | 拉依赖慢时可换源 |

---

## 2. 首次登录与口令

服务首次启动会为每个账号生成随机口令，写入 `/var/lib/hotel/initial-credentials.txt`（权限 600）：

```bash
sudo cat /var/lib/hotel/initial-credentials.txt
```

文件中 `[manager]` 是经理、`[staff]` 是员工、`[guest]` 是住客；`account` 即登录名，`password` 即初始口令。

- 住客端用 `[guest]` 账号；后台端用 `[manager]` 或 `[staff]` 账号。
- 后台端**必须有 `role=manager` 的账号**（合成数据包自带 `MANAGER-1`），否则运营分析/画像不可用。
- 账号同步幂等：重启不会重置已改过的口令；新入住住客会自动获得新账号并追加到凭据文件。
- 改口令：`sudo -u hotel /srv/hotel/venv/bin/python /srv/hotel/app/scripts/init_accounts.py --db /var/lib/hotel/hotel.sqlite3 --reset MANAGER-1 '新口令'`
  用户也可登录后调 `POST /api/v1/auth/password` 自行修改。
- **登录后请立刻改掉初始口令**；凭据文件含明文，用完后可删除或移出服务器。

---

## 3. 手动验收（脚本之外再确认一遍）

一键脚本已自动跑只读验收。需要完整验证（含写操作）时：

```bash
# 完整端到端：会写一条测试工单、改口令再改回
# 注意把 --origin 换成你 config.yaml 里 allowed_origins 的真实域名
sudo /srv/hotel/venv/bin/python /srv/hotel/app/scripts/smoke_test.py \
  --api http://127.0.0.1:8765/api/v1 \
  --origin "https://hotel.example.com" \
  --credentials /var/lib/hotel/initial-credentials.txt --full
```

> `--origin` 必须与 `config.yaml` 的 `allowed_origins` **完全一致**（含 scheme、不带尾斜杠）。脚本直连 `127.0.0.1` 是为了避免 ECS 访问自身公网域名被 hairpin/NAT 拦截；带 `--origin` 是为了通过生产的严格 Origin 校验。

浏览器侧再逐项确认：

- [ ] `https://域名/` 门户页两个入口都能点
- [ ] `/login` 用 `[guest]` 账号登录 → `/app`，能对话、提交需求、看账单
- [ ] `/admin/login` 用 `[manager]` 登录 → 仪表盘/分析/工单/画像都能打开
- [ ] 用 `[staff]` 登录 → 只能看工单与待协调，`/admin/analytics` 被挡到 `/403`
- [ ] 未登录直接访问 `/app` 或 `/admin/dashboard` → 跳对应登录页
- [ ] 退出后旧 token 调接口 → 401

---

## 4. 目录与配置（脚本产物，供排错对照）

```
/srv/hotel/
├── app/                       # git clone 的代码（属主 root，运行用户只读）
│   └── web/dist/              # 前端构建产物（nginx root）
├── venv/                      # Python 虚拟环境
/var/lib/hotel/                # 运行时状态（仅 hotel 用户可读写，权限 750）
├── hotel.sqlite3              # 业务 + 账号 + 会话数据库
├── demo-pack/                 # 合成数据包（由 make_demo_pack.py 生成）
└── initial-credentials.txt    # 首次口令（权限 600）
/etc/hotel/
├── config.yaml                # 生产配置（root:hotel 640）
└── hotel.env                  # 运行参数（root:hotel 600）
```

配置要点（模板：`config.prod.example.yaml`、`deploy/hotel.service`、`deploy/nginx.conf.template`、`deploy/hotel.env.example`）：

- `app.pack` → 数据包目录；`app.db` → 数据库；两者都在站点根目录之外。
- `app.allowed_origins` → 填真实域名；配置后自动启用严格模式：写操作必须带匹配的 Origin，Cookie 加 Secure。
- `app.host` 保持 `127.0.0.1`，由 nginx 反代；**只起 1 个 worker**（会话/工单状态依赖单进程内存态）。
- 前端 API 前缀默认 `/desk/api/v1`，nginx 去掉 `/desk` 后转发；改前缀用构建时 `VITE_API_BASE`。
- nginx 站点根必须指向 `web/dist`，**绝不能指向仓库根或 `/var/lib/hotel`**，否则数据库/凭据/配置可能被直接下载。

---

## 5. 换成原始数据包（可选）

合成数据仅用于演示与验收。若日后拿到原始数据包：

```bash
# 放到受保护目录，不进 git、不在站点根
sudo mkdir -p /srv/hotel/packs
sudo cp 酒店学生数据包_v1.0_学生用.zip /srv/hotel/packs/
sudo chown root:hotel /srv/hotel/packs/*.zip && sudo chmod 640 /srv/hotel/packs/*.zip

# 校验结构（缺文件/缺 manager 账号会直接报出来）
sudo -u hotel /srv/hotel/venv/bin/python /srv/hotel/app/scripts/validate_pack.py \
  /srv/hotel/packs/酒店学生数据包_v1.0_学生用.zip

# 改配置指向它，重启
sudo sed -i 's#^  pack:.*#  pack: /srv/hotel/packs/酒店学生数据包_v1.0_学生用.zip#' /etc/hotel/config.yaml
sudo systemctl restart hotel
```

登录账号来自数据包 `users` 表：住客为 `guest_ids`，员工/经理为 `staff_id`。新数据包的账号会在服务启动时自动同步（已有口令不重置）。

---

## 6. 日常运维

```bash
# 状态 / 日志
sudo systemctl status hotel
sudo journalctl -u hotel -n 100 --no-pager

# 重启 / 停止
sudo systemctl restart hotel
sudo systemctl stop hotel

# 升级代码（重新跑一键脚本即可，它会自动更新代码、重建前端、保留配置与口令）
export DOMAIN=hotel.example.com
sudo -E bash /srv/hotel/app/deploy/setup.sh

# 备份数据库（每天一次，保留 7 天）
sudo -u hotel /srv/hotel/venv/bin/python - <<'PY'
import sqlite3, shutil, time
src='/var/lib/hotel/hotel.sqlite3'
dst=f'/var/lib/hotel/backup-{time.strftime("%Y%m%d")}.sqlite3'
with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
    s.backup(d)
print(dst)
PY
```

---

## 7. 故障处理

| 现象 | 原因 / 处理 |
|---|---|
| 脚本报「未找到 npm」 | 安装 Node 20+（nvm 或 nodesource），或设 `NODE_BIN=/path/to/bin`；已有 `dist` 可设 `SKIP_BUILD=1` |
| 启动报「未找到运行必需的数据包」 | 跑 `python scripts/make_demo_pack.py --out /var/lib/hotel/demo-pack`，确认 `config.yaml` 的 `app.pack` 指向它 |
| 所有写操作 403 | `allowed_origins` 没填真实域名，或 nginx 没透传 `Origin`（模板已含 `proxy_set_header Origin $http_origin`）；`--origin` 要与配置一致 |
| certbot 申请失败 | 确认域名已解析到本机、安全组放行 80、域名未备案（大陆地域）；或设 `SKIP_CERT=1` 用阿里云证书 |
| 后台登录「账号或密码错误」 | 该账号是住客角色；后台只接受 `manager`/`staff`。用 `init_accounts.py --list` 查角色 |
| 运营分析空白 | 数据包缺历史事件/工单；合成数据包自带事件，`validate_pack.py` 会提示 |
| 语音识别 503 | 正常：生产未配 `SPEECH_API_KEY`，功能默认关闭（避免住客语音发到第三方） |
| 前端 404 / 刷新白屏 | nginx 缺 `try_files $uri $uri/ /index.html` 的 SPA 回滚（模板已含） |
| `https://域名/healthz` 本机不通 | 多为 ECS 访问自身公网 IP 的 hairpin 限制；用外部网络/手机复核，不要据此改代码 |
| 登录后立刻退出 | 服务器时间异常导致会话过期；校准 NTP |

---

## 8. 安全底线

1. **不要开启 `--demo-mode` / `HOTEL_DEMO_MODE=1`**，那会重新开放免密身份切换。
2. 数据包、数据库、凭据文件、配置、`.env` 全在站点根目录之外；`.gitignore` 已忽略它们。
3. 首次登录后立刻改初始口令；凭据文件含明文，用完删除或移出服务器。
4. 不配置任何外部 AI 密钥（ASR / JEV / 画像 / 简报），避免住客原话发到第三方；统一 `--rules-only`。
5. 本项目是**教学演示系统**：数据为合成、权限模型适合演示与二次开发；承载真实住客信息还需补审计、加密存储、实名核验等能力（见 `SECURITY.md`）。
