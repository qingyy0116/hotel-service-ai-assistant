# 后端（Python）

仓库根目录 `app.py` 转发到本包。默认数据包：根目录 `酒店学生数据包_v1.0_学生用.zip`、同名解压目录，或根目录下任意 `*学生数据包*.zip`（见 `pack_source.resolve_default_pack`）。

```bash
pip install -r requirements.txt
python app.py
```

`hotel.sqlite3` 默认写在仓库根目录。

验收脚本在仓库根目录 [`test/`](../test/)，例如 `python -m test.acceptance`。

## 入口与 HTTP

| 文件 | 作用 |
|------|------|
| `app.py` | 启动：初始化库、导入用户/历史、Uvicorn；导出业务符号供验收 `import app` |
| `api.py` | FastAPI 路由：JSON `/api/v1` |
| `schema.py` | Pydantic 请求体 |
| `service/runtime.py` | 会话、Origin、超时扫描 |
| `service/desk.py` | 工作台 JSON、提交与操作 |
| `service/constants.py` | `ROOT`、部门/状态文案 |

## 数据与持久化

| 文件 | 作用 |
|------|------|
| `db.py` | 建表与迁移 |
| `accounts.py` | 数据包 → `users` |
| `history.py` | 历史工单导入 |
| `pack_source.py` | 读 ZIP/目录 JSONL |
| `service/pack.py` | `load_pack` / `load_cards` |

## 业务核心

| 文件 | 作用 |
|------|------|
| `service/requests.py` | 住客 `submit` |
| `service/tickets.py` | 状态机、改派、超时 |
| `service/presentation.py` | 工单事件写入 `events` |
| `followup.py` | 多轮追问 |
| `request_parser.py` | 规则解析 |
| `language.py` | 领域词典 |

## `jev/` 可选本地模型

| 文件 | 作用 |
|------|------|
| `jev/parser.py` | `LocalJevParser`，接入 `app.py --jev-model` |
| `jev/download.py` | 从 Hugging Face 下载权重 |
| `jev/eval.py` | 规则 vs 模型对照评测 |
```bash
python -m backend.jev.download <输出目录>
python -m backend.jev.eval --local <权重目录>
```

JEV HTTP 联调：`python -m test.jev_web_test --jev-model <权重目录>`（在仓库根目录 `test/`）。

## service/ 子目录

`desk.py` · `tickets.py` · `requests.py` · `runtime.py` · `pack.py` · `presentation.py` · `constants.py`