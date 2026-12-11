#!/usr/bin/env bash
# 阿里云 ECS 一键部署脚本（幂等，可重复执行）
#
# 由服务器上的部署 agent 执行。做的事：
#   1. 检查环境 → 2. 装系统依赖 → 3. 建用户/目录 → 4. 拉代码
#   5. Python venv + 依赖 → 6. 构建前端 → 7. 生成合成数据包
#   8. 写配置/systemd/nginx → 9. 申请证书（可选）→ 10. 启动 + 自动验收
#
# 用法（在服务器上，root 执行）：
#   export DOMAIN=hotel.example.com
#   bash deploy/setup.sh
#
# 可覆盖的环境变量：
#   DOMAIN          必填。已解析到本机公网 IP 的域名
#   REPO_URL        默认 https://github.com/qingyy0116/hotel-service-ai-assistant.git
#   BRANCH          默认 main
#   APP_DIR         默认 /srv/hotel/app
#   STATE_DIR       默认 /var/lib/hotel
#   VENV_DIR        默认 /srv/hotel/venv
#   PORT            默认 8765
#   PYPI_MIRROR     默认 https://pypi.tuna.tsinghua.edu.cn/simple
#   NPM_MIRROR      默认 https://registry.npmmirror.com
#   SKIP_CERT       设为 1 则跳过 certbot（用阿里云证书/SLB 时自己准备好证书）
#   CERT_PATH       证书路径，默认 letsencrypt live 路径（配合 SKIP_CERT 用）
#   KEY_PATH        私钥路径，默认 letsencrypt live 路径（配合 SKIP_CERT 用）
#   SKIP_BUILD      设为 1 则跳过前端构建（已有 dist 时）
#   NODE_BIN        node/npm 所在目录，默认自动探测
#
# 幂等保证：已存在的数据包、config、env、凭据都不会被覆盖；重复执行只会
#           更新代码、重建前端、重启服务，不会重置用户已改的口令。
set -Eeuo pipefail
trap 'echo "❌ 部署在第 ${LINENO} 行失败（命令：${BASH_COMMAND}）" >&2' ERR

log()  { echo ""; echo "── $*"; }
ok()   { echo "  ✅ $*"; }
die()  { echo "  ❌ $*" >&2; exit 1; }

# ── 0. 前置检查 ──────────────────────────────────────────────────────────
log "0. 前置检查"
[[ $EUID -eq 0 ]] || die "请用 root 执行（sudo -E bash deploy/setup.sh）"
: "${DOMAIN:?请设置 DOMAIN，例如 export DOMAIN=hotel.example.com}"
[[ "$DOMAIN" != *"your-domain"* && "$DOMAIN" != *"example.com"* ]] \
  || echo "  ⚠️  DOMAIN=$DOMAIN 看起来像占位符，证书申请可能失败。请确认已改成真实域名。"

REPO_URL=${REPO_URL:-https://github.com/qingyy0116/hotel-service-ai-assistant.git}
BRANCH=${BRANCH:-main}
APP_DIR=${APP_DIR:-/srv/hotel/app}
STATE_DIR=${STATE_DIR:-/var/lib/hotel}
VENV_DIR=${VENV_DIR:-/srv/hotel/venv}
CONFIG_DIR=${CONFIG_DIR:-/etc/hotel}
PORT=${PORT:-8765}
PYPI_MIRROR=${PYPI_MIRROR:-https://pypi.tuna.tsinghua.edu.cn/simple}
NPM_MIRROR=${NPM_MIRROR:-https://registry.npmmirror.com}
SKIP_CERT=${SKIP_CERT:-0}
SKIP_BUILD=${SKIP_BUILD:-0}
CERT_PATH=${CERT_PATH:-/etc/letsencrypt/live/$DOMAIN/fullchain.pem}
KEY_PATH=${KEY_PATH:-/etc/letsencrypt/live/$DOMAIN/privkey.pem}
PACK_DIR="$STATE_DIR/demo-pack"
DB_PATH="$STATE_DIR/hotel.sqlite3"
CREDS_FILE="$STATE_DIR/initial-credentials.txt"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

command -v git   >/dev/null || die "缺少 git"
command -v curl  >/dev/null || die "缺少 curl"
ok "DOMAIN=$DOMAIN  APP_DIR=$APP_DIR  PORT=$PORT"

# ── 1. 系统依赖 ──────────────────────────────────────────────────────────
log "1. 安装系统依赖"
if command -v apt-get >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv python3-pip nginx git curl certbot python3-certbot-nginx >/dev/null
  NGINX_SITES=/etc/nginx/sites-enabled
  NGINX_AVAIL=/etc/nginx/sites-available
elif command -v dnf >/dev/null || command -v yum >/dev/null; then
  PKG=$(command -v dnf >/dev/null && echo dnf || echo yum)
  $PKG install -y python3 python3-pip nginx git curl certbot python3-certbot-nginx >/dev/null
  NGINX_SITES=/etc/nginx/conf.d
  NGINX_AVAIL=/etc/nginx/conf.d
else
  die "未识别的包管理器（需要 apt / dnf / yum）"
fi
ok "系统依赖就绪（nginx sites: $NGINX_AVAIL）"

# Node：优先用已有的，缺失则给出明确指引（不擅自装系统级 Node）
NPM=""
if [[ -n "${NODE_BIN:-}" && -x "$NODE_BIN/npm" ]]; then
  NPM="$NODE_BIN/npm"
elif command -v npm >/dev/null; then
  NPM=$(command -v npm)
fi
if [[ -z "$NPM" && "$SKIP_BUILD" != "1" ]]; then
  die "未找到 npm。请安装 Node 20+ 后重试（或用 NODE_BIN 指定）；也可设 SKIP_BUILD=1 使用已有 dist。"
fi
[[ -z "$NPM" ]] || ok "npm: $NPM ($($NPM -v))"

# ── 2. 用户与目录 ────────────────────────────────────────────────────────
log "2. 创建运行用户与目录"
id -u hotel >/dev/null 2>&1 || useradd --system --home "$STATE_DIR" --shell /usr/sbin/nologin hotel
mkdir -p "$APP_DIR" "$STATE_DIR" "$CONFIG_DIR" /var/www/html
chown -R hotel:hotel "$STATE_DIR"
chmod 750 "$STATE_DIR"
ok "用户 hotel、目录 $STATE_DIR 就绪"

# ── 3. 代码 ──────────────────────────────────────────────────────────────
log "3. 获取代码"
if [[ -d "$APP_DIR/.git" ]]; then
  git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
  git -C "$APP_DIR" checkout --quiet "$BRANCH"
  git -C "$APP_DIR" reset --quiet --hard "origin/$BRANCH"
  ok "已更新到 origin/$BRANCH"
else
  [[ -z "$(ls -A "$APP_DIR")" ]] || die "$APP_DIR 非空但不是 git 仓库，请手动清理"
  git clone --quiet -b "$BRANCH" "$REPO_URL" "$APP_DIR"
  ok "已克隆 $REPO_URL"
fi
chown -R root:root "$APP_DIR"
# 说明：git clone 出来的文件默认 644/755、属主 root，运行用户 hotel 属于
# others，天然只读，无需再 chmod a-w（那样反而会破坏后续 npm ci 与 git 重跑）。
ok "代码属主 root，运行用户只读"

# ── 4. Python 环境 ───────────────────────────────────────────────────────
log "4. 安装后端依赖"
[[ -x "$VENV_DIR/bin/python" ]] || python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/pip" install --quiet --disable-pip-version-check -i "$PYPI_MIRROR" \
  -r "$APP_DIR/backend/requirements.txt"
"$VENV_DIR/bin/python" -c "import fastapi, uvicorn, yaml, dotenv, pydantic; print('  fastapi', fastapi.__version__)"
ok "后端依赖就绪"

# ── 5. 前端构建 ──────────────────────────────────────────────────────────
log "5. 构建前端"
if [[ "$SKIP_BUILD" == "1" && -f "$APP_DIR/web/dist/index.html" ]]; then
  ok "跳过构建（使用已有 dist）"
else
  ( cd "$APP_DIR/web" && "$NPM" ci --no-audit --no-fund --registry "$NPM_MIRROR" \
      && "$NPM" run build )
  [[ -f "$APP_DIR/web/dist/index.html" ]] || die "前端构建完成但缺少 dist/index.html"
  ok "前端构建完成 → $APP_DIR/web/dist"
fi

# ── 6. 合成数据包 ────────────────────────────────────────────────────────
log "6. 准备数据包（幂等：已存在则不覆盖）"
if [[ -f "$PACK_DIR/data/stays.jsonl" ]]; then
  ok "已有数据包 $PACK_DIR，跳过生成"
else
  sudo -u hotel "$VENV_DIR/bin/python" "$APP_DIR/scripts/make_demo_pack.py" --out "$PACK_DIR"
fi
sudo -u hotel "$VENV_DIR/bin/python" "$APP_DIR/scripts/validate_pack.py" "$PACK_DIR" || die "数据包校验失败"
ok "数据包可用：$PACK_DIR"

# ── 7. 配置文件 ──────────────────────────────────────────────────────────
log "7. 写配置（幂等：已存在则不覆盖）"
if [[ -f "$CONFIG_DIR/config.yaml" ]]; then
  ok "已有 $CONFIG_DIR/config.yaml，保留不改"
else
  sed -e "s#/var/lib/hotel/demo-pack#$PACK_DIR#g" \
      -e "s#/var/lib/hotel/hotel.sqlite3#$DB_PATH#g" \
      -e "s#https://your-domain.com#https://$DOMAIN#g" \
      -e "s#port: 8765#port: $PORT#g" \
      "$REPO_ROOT/config.prod.example.yaml" > "$CONFIG_DIR/config.yaml"
  ok "已生成 $CONFIG_DIR/config.yaml（allowed_origins=https://$DOMAIN）"
fi
chmod 640 "$CONFIG_DIR/config.yaml"
chown root:hotel "$CONFIG_DIR/config.yaml"

if [[ -f "$CONFIG_DIR/hotel.env" ]]; then
  ok "已有 $CONFIG_DIR/hotel.env，保留不改"
else
  sed -e "s#/var/lib/hotel#$STATE_DIR#g" "$REPO_ROOT/deploy/hotel.env.example" > "$CONFIG_DIR/hotel.env"
  ok "已生成 $CONFIG_DIR/hotel.env（口令留空 → 首次启动随机生成）"
fi
chmod 600 "$CONFIG_DIR/hotel.env"
chown root:hotel "$CONFIG_DIR/hotel.env"

# 单进程校验：config 的 port 与 systemd/nginx 必须一致
grep -q "port: $PORT" "$CONFIG_DIR/config.yaml" || die "config.yaml 的 port 不是 $PORT，请手动对齐"

# ── 8. systemd ───────────────────────────────────────────────────────────
log "8. 安装 systemd 服务"
sed -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__VENV__#$VENV_DIR#g" \
    "$REPO_ROOT/deploy/hotel.service" > /etc/systemd/system/hotel.service
systemctl daemon-reload
systemctl enable hotel --quiet
ok "hotel.service 已安装并设为开机自启"

# ── 9. nginx 引导配置 + 启动服务 ─────────────────────────────────────────
log "9. 首次启动后端"
systemctl restart hotel
for i in $(seq 1 30); do
  curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null || die "后端未就绪，查看：journalctl -u hotel -n 50"
ok "后端 healthz 正常"

log "10. 安装 nginx 引导配置（HTTP，用于申请证书）"
sed -e "s#__DOMAIN__#$DOMAIN#g" -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__PORT__#$PORT#g" \
    "$REPO_ROOT/deploy/nginx.bootstrap.conf" > "$NGINX_AVAIL/hotel.conf"
if [[ "$NGINX_SITES" != "$NGINX_AVAIL" ]]; then
  ln -sfn "$NGINX_AVAIL/hotel.conf" "$NGINX_SITES/hotel.conf"
fi
rm -f /etc/nginx/sites-enabled/default
nginx -t || die "nginx 配置校验失败"
systemctl enable --now nginx --quiet || true
systemctl reload nginx
ok "nginx 引导配置生效"

# ── 11. 证书 ─────────────────────────────────────────────────────────────
if [[ "$SKIP_CERT" == "1" ]]; then
  log "11. 跳过证书申请（SKIP_CERT=1）"
  [[ -f "$CERT_PATH" && -f "$KEY_PATH" ]] || die "SKIP_CERT=1 但证书不存在：$CERT_PATH / $KEY_PATH"
  ok "使用已有证书"
else
  log "11. 申请 Let's Encrypt 证书"
  echo "  ⚠️  前提：$DOMAIN 已解析到本机公网 IP，且安全组放行 80/443。"
  # 用 webroot 插件：certbot 只写证书文件，不改写我们的 nginx 配置，
  # 避免它自动生成的 server 块与 nginx.conf.template 冲突。
  certbot certonly --webroot -w /var/www/html -d "$DOMAIN" \
    --non-interactive --agree-tos -m "admin@$DOMAIN" \
    || die "证书申请失败；可设 SKIP_CERT=1 改用阿里云证书/SLB 证书"
  systemctl enable --now certbot.timer --quiet 2>/dev/null || true
  ok "证书已申请，自动续期已启用"
fi

# ── 12. 切换正式 HTTPS 配置 ──────────────────────────────────────────────
log "12. 安装正式 HTTPS 配置"
sed -e "s#__DOMAIN__#$DOMAIN#g" -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__PORT__#$PORT#g" \
    -e "s#__CERT_PATH__#$CERT_PATH#g" -e "s#__KEY_PATH__#$KEY_PATH#g" \
    "$REPO_ROOT/deploy/nginx.conf.template" > "$NGINX_AVAIL/hotel.conf"
nginx -t || die "正式 nginx 配置校验失败"
systemctl reload nginx
ok "HTTPS 配置生效"

# ── 13. 自动验收 ─────────────────────────────────────────────────────────
log "13. 自动验收"
# 走 127.0.0.1 直连后端，避免 ECS 访问自身公网域名被 hairpin/NAT 挡住；
# 但带上与 config.yaml 一致的 --origin，以通过生产严格 Origin 校验。
if [[ -f "$CREDS_FILE" ]]; then
  chmod 600 "$CREDS_FILE"
  "$VENV_DIR/bin/python" "$APP_DIR/scripts/smoke_test.py" \
    --api "http://127.0.0.1:$PORT/api/v1" --origin "https://$DOMAIN" \
    --credentials "$CREDS_FILE" --read-only \
    && ok "验收通过（只读模式，直连后端）" \
    || die "验收有失败项，请根据上方输出排查"
  # 再单独确认公网 HTTPS 入口可达（不依赖登录）
  if curl -fsS --max-time 10 "https://$DOMAIN/healthz" >/dev/null 2>&1; then
    ok "公网 HTTPS 入口可达"
  else
    echo "  ⚠️  https://$DOMAIN/healthz 暂不可达。若域名已在外部解析，这通常是"
    echo "      ECS 访问自身公网 IP 的 hairpin 限制，不代表外网用户访问不了；"
    echo "      请用手机/外部网络打开 https://$DOMAIN/ 复核。"
  fi
else
  echo "  ⚠️  凭据文件 $CREDS_FILE 尚未生成，跳过登录验收。"
  echo "     稍后执行：$VENV_DIR/bin/python $APP_DIR/scripts/smoke_test.py --api http://127.0.0.1:$PORT/api/v1 --origin https://$DOMAIN --credentials $CREDS_FILE"
fi

# ── 完成 ─────────────────────────────────────────────────────────────────
echo ""
echo "=========================================================="
echo " 部署完成"
echo "=========================================================="
echo " 住客端：  https://$DOMAIN/          → /login"
echo " 后台端：  https://$DOMAIN/admin/login"
echo " 初始口令： $CREDS_FILE （权限 600，SSH 上查看）"
echo " 服务日志： journalctl -u hotel -f"
echo " 数据库：   $DB_PATH"
echo " 数据包：   $PACK_DIR"
echo ""
echo " 提醒：登录后立刻改掉初始口令；凭据文件用完后可删除或移出服务器。"
echo "       完整测试： $VENV_DIR/bin/python $APP_DIR/scripts/smoke_test.py --api https://$DOMAIN/desk/api/v1 --origin https://$DOMAIN --credentials $CREDS_FILE --full"
echo "=========================================================="
