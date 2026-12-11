# 酒店服务 AI 助手数据库表说明

系统使用 SQLite，默认数据库文件为项目根目录下的 `hotel.sqlite3`。数据库有 7 张表（含用户表 `users` 与账单明细表 `bill_items`）。住客说“请打扫房间，另外空调坏了”时，系统在 `requests` 保存一次原始请求，在 `tickets` 分别建立清洁单和维修单。两张工单各自的派单、接单和交付记录写入 `events`。纯咨询可以只有请求和答复，工单数为零。住客的房费与服务消费记录在 `bill_items`，按入住编号汇总。

| 表名 | 每行代表 | 主键 | 关联 |
| --- | --- | --- | --- |
| `requests` | 一次住客请求 | `id` | 一次请求对应零至多张工单 |
| `tickets` | 一张可独立处理的工单 | `id` | `request` 引用 `requests.id` |
| `events` | 工单的一次操作或状态变化 | `seq` | `ticket` 引用 `tickets.id` |
| `imports` | 一次已完成的历史数据导入标记 | `name` | 独立维护 |
| `clarifications` | 一位住客在本次入住中待续办的需求 | `(guest, stay)` | 支持多张待补齐工单 |

## 1. requests · 住客请求

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `id` | TEXT | 请求主键。在线提交用它识别重试；历史请求沿用数据包的 request_id。 |
| `guest` | TEXT | 请求归属住客的编号，如 G241。 |
| `stay` | TEXT | 本次入住编号。同住者共享入住编号，查询本人服务时同时匹配 guest 和 stay。 |
| `text` | TEXT | 住客提交的完整原话，保留拆单前的表达。 |
| `reply` | TEXT | 系统当次回复。同一笔提交重试可返回原回复；导入的历史请求此字段为空字符串。 |
| `source` | TEXT | 运营分析来源。原始包导入为 archive，在线提交为 live。旧库按包内请求身份与历史记录回填，无法确认的保留 NULL。 |
| `created_at` | TEXT | 服务器收到请求的带时区时间；归档请求采用原事件时间。 |
| `replied_at` | TEXT | 生成答复的带时区时间；不可恢复的旧时间保留为空。 |
| `outcome` | TEXT | 请求级处理结果。在线值包括 ticket（建单）、answered（已答复）、clarify（追问）、destination（追问班车目的地）等；历史请求保留包内原值。混合请求的实际工单数应查询 tickets。 |

## 2. tickets · 服务工单

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `id` | TEXT | 工单主键，如历史工单 T0133。 |
| `request` | TEXT | 所属请求编号，关联 requests.id。 |
| `seq` | INTEGER | 同一请求内的工单序号，从 1 开始。数据库对 (request, seq) 设有联合唯一约束。 |
| `room` | TEXT | 服务房号，如 104。 |
| `category` | TEXT | 服务类别，如 room_cleaning（保洁）、repair（维修）、amenity_supply（用品补充）。 |
| `dept` | TEXT | 当前负责部门。front 为前台，clean 为客房，maintain 为工程，food 为餐饮，security 为安保。 |
| `description` | TEXT | 在线工单保存本动作对应的原话片段；历史导入使用原始请求文本。 |
| `priority` | TEXT | 优先级，normal 为普通，urgent 为紧急。 |
| `status` | TEXT | 当前履约状态，取值见下文。 |
| `assignee` | TEXT | 接单员工编号。在线工单待接时为 NULL。 |
| `confirmed` | INTEGER | 住客确认标志，默认 0，确认后为 1。历史导入沿用默认值，其归档状态由 alert 标识。 |
| `params` | TEXT | 结构化参数，以 JSON 对象字符串保存，默认 `{}`。示例：`{"item":"浴巾","quantity":2}`。 |
| `alert` | TEXT | 协调或归档标记，默认空字符串，如“无人可派”“超时未接”“已转后续单”“历史归档”。 |
| `source` | TEXT | 工单自身的来源。原始包导入为 archive，在线建单与新建后续单为 live，旧数据无法确认时为 NULL。 |
| `queued` | REAL | 进入当前待接队列的 Unix 时间戳，单位为秒。重新入队时更新，用于判断接单超时。 |
| `queued` | REAL | 进入当前待接队列的 Unix 时间戳，单位为秒。重新入队时更新，用于判断接单超时。改派、加急会重写该值，因此不能作为“建单时间”展示。 |
| `created_at` | TEXT | 工单首次生成时间（北京时间 ISO，秒级）。建单时写入，此后接单、退回、改派、加急均不修改；列表与详情都读该字段，保证同一单号时间恒定。历史归档单由 `MIN(events.at)` 回填，无事件时回退 `queued`。 |

正常流转为 `dispatched`（已派待接）→ `accepted`（已接）→ `in_progress`（处理中）→ `completed`（员工已交付）。住客确认后将 confirmed 置为 1；退回则沿用原单，回到 in_progress。例外状态有 `cancelled`（已取消）、`rejected`（已拒绝）、`timeout`（接单超时）。未接单任务可在原单改派；已接任务换人时建立同一请求下的后续单，在两张单的事件中记录关联编号。

## 3. events · 工单处理记录

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `seq` | INTEGER | 事件主键，全表唯一。查看某一单的处理顺序时先按 ticket 筛选，再按 seq 排序。 |
| `ticket` | TEXT | 本次操作对应的工单编号，关联 tickets.id。 |
| `actor` | TEXT | 操作者编号，可以是员工、住客或系统标识 SYSTEM。 |
| `action` | TEXT | 历史导入保存包内状态代码，如 dispatched；在线记录保存业务动作，如“接单”“交付”“退回”。 |
| `note` | TEXT | 操作说明，如交付物、退回原因、拒绝原因、改派去向。 |
| `at` | TEXT | 带时区偏移的 ISO 8601 事件时间，如 2026-09-02T11:00:00+08:00。页面统一按北京时间展示。 |

派单、接单、开始处理和交付的关键时间均可从本表追溯。返工后再次交付会产生新事件，因此一张工单可能有多次交付时间。

## 4. imports · 历史导入标记

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `name` | TEXT | 导入标记主键。当前值为 history-v1，历史请求、工单及事件全部写入后，在同一事务内写入该标记。下次启动据此跳过重复导入。 |

## 5. users · 登录身份（与数据包同步）

每次启动 `app.py` 时从数据包刷新。住客来自 `data/stays.jsonl`（仅 `stay_status=active`），员工与经理来自 `data/staff_accounts.jsonl`（仅 `active=true`）。

| 字段 | SQLite 类型 | 含义 | 数据包来源 |
| --- | --- | --- | --- |
| `id` | TEXT | 主键：G241、STAFF-clean-1、MANAGER-1 | `guest_ids` / `staff_id` |
| `role` | TEXT | `guest` / `staff` / `manager` | 住客固定 guest；员工/经理为 `role` |
| `display_name` | TEXT | 界面显示名 | 住客合成「编号 · 房号 房」；员工为 `display_name` |
| `department_code` | TEXT | 部门代码：clean、front 等；住客与经理为 NULL | `department_code` |
| `stay_id` | TEXT | 本次入住编号 | `stay_id`（仅住客） |
| `room_number` | TEXT | 房号 | `room_number`（仅住客） |
| `stay_status` | TEXT | 入住状态 | `stay_status`（仅住客） |
| `active` | INTEGER | 是否可用，默认 1 | 住客恒为 1；员工为 `active` |
| `check_in_at` | TEXT | 入住时间 ISO | `check_in_at`（仅住客） |
| `check_out_at` | TEXT | 退房时间 ISO | `check_out_at`（仅住客） |

运行时模拟登录从本表装入内存中的 `actors`，不再每次扫 ZIP 拼名单（知识卡仍从数据包读取）。

## 6. clarifications · 待续办需求

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `guest`、`stay` | TEXT | 联合主键，限定本人本次入住。 |
| `text` | TEXT | 本轮累计的住客原话。 |
| `room` | TEXT | 已核实或已补报的房号。 |
| `drafts` | TEXT | JSON 数组，保存待补齐的工单草稿。 |
| `missing` | TEXT | 待补信息类型，如 `room` 或 `details`。 |
| `at` | TEXT | 草稿更新时刻。 |

## 7. bill_items · 住客账单明细

一笔消费一行，按入住编号归属；房费与服务消费同表存放，合计由明细实时求和得出，不单独存总额，避免明细与合计不一致。

| 字段 | SQLite 类型 | 含义 |
| --- | --- | --- |
| `id` | TEXT | 明细主键。模拟数据用 `BILL-<入住编号>-<序号>`，重复导入按主键覆盖，保证幂等。 |
| `stay` | TEXT | 归属的入住编号（如 S0315）。查询时只用本人本次入住的编号，因此同住者共享同一份账单，其他住客不可见。 |
| `kind` | TEXT | 类别：`room`（房费）、`food`（餐饮）、`laundry`（洗衣）、`other`（杂费）。 |
| `title` | TEXT | 明细说明，如“房费 · 大床 480.00/晚 × 27 晚”。 |
| `amount_cents` | INTEGER | 金额，单位为分，整数存储以避免浮点误差。合计等于本表按 `stay` 的 `SUM(amount_cents)`。 |
| `occurred_at` | TEXT | 消费发生时间（北京时间 ISO）。 |

索引 `idx_bill_items_stay(stay, occurred_at)` 支撑按入住查明细。

账单查询接口为 `GET /api/v1/bills/current`：仅住客可调用，按会话中的入住编号过滤，返回明细、`total_cents` 与格式化金额 `total`；无明细时返回 `has_data=false` 与转人工提示。模拟数据由 `scripts/seed_bills.py` 生成（房费按房型单价 × 入住夜数，另有餐饮、洗衣、杂费各若干条）。

## 结构迁移

迁移逻辑集中在 `backend/db.py`：`SCHEMA` 负责建表，`MIGRATIONS` 负责按 `PRAGMA table_info` 补齐缺失列，`backfill_ticket_created_at` 回填历史工单的首次生成时间。它随服务启动自动执行，重复执行安全。

需要在不启动服务的情况下升级已有数据库（例如先备份、先在副本上验证）时，可使用独立入口：

```powershell
python scripts/migrate.py --db hotel.sqlite3
```

该脚本只调用 `initialize()`，不复制任何 DDL；新增结构变更一律写进 `backend/db.py`。

## 从一张工单查回住客原话和处理时间线

下面的只读查询以数据包中的 T0133 为例，每行显示一次处理事件。

```sql
SELECT t.id AS 工单号, t.room AS 房号, r.text AS 原始请求,
       e.at AS 操作时间, e.actor AS 操作人, e.action AS 动作, e.note AS 说明
FROM tickets AS t
JOIN requests AS r ON r.id = t.request
JOIN events AS e ON e.ticket = t.id
WHERE t.id = 'T0133'
ORDER BY e.seq;
```

## 数据来源与实现位置

入住段、模拟账号、房间和知识卡等基础资料来自学生数据包。SQLite 持久化上面列出的四张表；住客和员工编号可与数据包对应记录核对。建表、字段迁移及在线写入见 [backend/app.py](../../backend/app.py) 与 [db.py](../../backend/db.py)，历史导入见 [history.py](../../backend/history.py)。
