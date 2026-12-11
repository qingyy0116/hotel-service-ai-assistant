# Linux 服务器部署要点（演示用途）

以下以阿里云 ECS + nginx + systemd 为例。README 中的 PowerShell 命令是本地 Windows 开发用的，服务器上请用这里的 Linux 写法。

## 1. 准备

```bash
sudo useradd -r -m -d /srv/hotel hotel
cd /srv/hotel
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd web && npm ci && npm run build && cd ..
```

把合成数据包 ZIP 放到 `/srv/hotel/` 根目录（**不要提交到 git**），密钥写入 `/srv/hotel/.env` 并设为 `600` 权限。数据库建议用 `--db /var/lib/hotel/hotel.sqlite3` 放到仓库目录之外，并做定时备份。

## 2. systemd 服务

`/etc/systemd/system/hotel.service`：

```ini
[Unit]
Description=Hotel Service AI Assistant
After=network.target

[Service]
Type=simple
User=hotel
WorkingDirectory=/srv/hotel
EnvironmentFile=/srv/hotel/.env
ExecStart=/srv/hotel/.venv/bin/python app.py \
  --rules-only \
  --db /var/lib/hotel/hotel.sqlite3 \
  --host 127.0.0.1 --port 8765 \
  --allowed-origin https://your-domain.com \
  --no-asr-warmup
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

`--rules-only` 避免把住客原话发往第三方模型；不配置语音密钥时语音接口返回 503，前端已有提示。后端只绑回环地址，由 nginx 对外提供服务。

## 3. nginx

```nginx
server {
    listen 443 ssl http2;
    server_name your-domain.com;
    root /srv/hotel/web/dist;
    index index.html;
    ssl_certificate     /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;
    client_max_body_size 16m;

    # 演示期访问控制，二选一：
    # allow 1.2.3.4; deny all;
    # auth_basic "Demo"; auth_basic_user_file /etc/nginx/.htpasswd;

    location /desk/ {
        proxy_pass http://127.0.0.1:8765/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

要点：

- 前端请求前缀是 `/desk/api/v1`，`proxy_pass` 末尾的 `/` 会去掉 `/desk` 前缀，转发成 `/api/v1/...`。
- 后端 `check_origin` 默认只放行 `127.0.0.1/localhost` 与 5173/5174/5175 开发端口，**必须**用 `--allowed-origin https://your-domain.com` 配上真实域名，否则所有写操作返回 403。
- 站点根目录**只能**是 `web/dist`，绝不能指向仓库根目录，否则数据库和数据包 ZIP 会被直接下载。
- 生产环境不要跑 `npm run dev`：Vite 开发代理会监听所有网卡并主动删除 Origin 头。
- 安全组只放行 80/443，SSH 限制来源 IP。

## 4. 自检

```bash
curl -i https://your-domain.com/desk/api/v1/actors   # 应被访问控制拦截
sudo systemctl status hotel
sudo journalctl -u hotel -n 50
```

更多风险说明与上线前检查项见项目评估报告（仓库外文档）与 `SECURITY.md`。
