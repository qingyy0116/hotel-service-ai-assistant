# 酒店服务 AI 助手与工单协同系统

> **说明**：本项目为教学演示系统，全部住客、房号、账单与工单数据均为合成数据，不含真实个人信息。系统提供**住客端 / 后台管理端两个需账号密码登录的界面**，服务端做「登录 + 端口 + 角色」三重鉴权，住客只能访问自己本次入住的数据。可用内置合成数据直接运行，也可换成你自己的数据包。承载真实住客信息前仍需补充审计、加密等能力（见 [SECURITY.md](SECURITY.md)）。

**🚀 服务器部署（给部署 agent）**：前置条件 + 一键脚本 + 验收脚本 + 故障处理都在 [docs/deployment.md](docs/deployment.md)；一键入口是 `bash deploy/setup.sh`（需 root + `DOMAIN` 环境变量）。前端构建产物由脚本生成，无需手工上传。

业务层为 Python + SQLite，HTTP 为 FastAPI + Uvicorn，前端为 Vue 3 + Vite。后端代码在 [`backend/`](backend/README.md)，前端在 [`web/`](web/README.md)，数据库表结构见 [数据库表说明](docs/database/README.md)。

## 本地启动（无需外部数据包）

```bash
pip install -r backend/requirements.txt           # 后端依赖
python scripts/make_demo_pack.py                 # 生成合成数据包到 .local/demo-pack
python app.py --pack .local/demo-pack --rules-only
```

打开 http://127.0.0.1:8765 ，会看到门户选择页：

- **住客端**：`/login` → 用住客账号（如 `G301`）登录 → `/app`
- **后台端**：`/admin/login` → 用经理（`MANAGER-1`）或员工账号登录 → `/admin/dashboard`

首次启动会在 `.local/initial-credentials.txt`（权限 600）打印各账号的随机初始口令。也可设 `HOTEL_ADMIN_PASSWORD` / `HOTEL_GUEST_PASSWORD` 等环境变量指定口令。免密身份切换在生产已禁用，仅 `app.py --demo-mode` 时为旧验收脚本保留。

也可通过 `--pack` 指定你自己的 ZIP/目录，`--db` / `--port` 指定数据库及端口。改前端 API 前缀用构建时 `VITE_API_BASE`。

## 演示路径

1. 住客端用 `G301` 登录，在 `/app` 提交“请打扫房间，另外空调坏了”。页面返回客房与工程工单；「我的账单」可查看费用明细。
2. 后台端用工单所属部门的员工账号登录，在 `/admin/tickets` 依次接单、开始、填写交付说明并交付。
3. 住客回到 `/app` 确认服务或填写原因退回。经理账号可在 `/admin/analytics` 查看全店运营分析与住客画像。
4. 提问“早餐几点？”或“我这张订单含早餐吗？”，查看带卡片编号、版本与出处的答复。

## 验证

在仓库目录运行以下命令。验收脚本按默认路径读取原始 ZIP，每题使用隔离数据库。规则解释器只使用业务资料；cases 下的数据只供测试。

    python -m test.scenario_verify
    python -m test.acceptance
    python -m test.exceptions_test
    python -m test.smoke

第一项用数据包原话复核保洁、维修、物品补充、服务咨询，并验证缺房号、缺必要信息、维修只给设备名、用品只给名称、保洁只给名词时先追问，补齐后沿用前文，分段输入合并为无符号完整文本，以及一句两服务不漏项不重单；说明见 [docs/场景验证说明.md](docs/场景验证说明.md)。第二项回放意图、问答与流程的业务层用例，包括多轮班车咨询、替换知识卡后的重测、同单并发接单和历史隔离。第三项覆盖缺房号、无人可派、超时与拒绝改派、重试和追加。第四项通过临时本机 HTTP 服务验证浏览器表单的主要链路。测试不会写入演示数据库。

## 派单和异常

普通单等待 10 分钟、紧急单等待 3 分钟后提示经理（本组默认值）。运行期间每 5 秒检查一次，重启后按持久化派单时间补查。目标部门没有可用员工时记录无人可派，由经理选择可用部门。未接单任务原单改派并重计等待时间；已接后拒绝的任务改派时关闭旧单、生成同一请求下的新执行单，双向记录关联编号和原因。交付被退回时则沿用原工单和执行人返工。

在住身份取自数据包快照，登录走账号口令 + 服务端会话（住客端 `/login`、后台端 `/admin/login`），并按「登录 + 入口 + 角色」三重鉴权；住客仅能访问本人本次入住数据。免密身份切换默认关闭，仅 `--demo-mode` 下保留供旧验收脚本使用。需求理解目前使用领域词典与规则；规则之外的表达可能需要追问。住客画像：规则读数据包当场汇总；经理 `GET/PATCH /api/v1/guests/{id}/profile`；员工工单带 `profile_hints`。

## 替换请求解析器

在 `backend/request_parser.py` 中，RequestParser.parse_request 接收完整住客原话和 ParseContext，返回 ParseResult。actions 按原话顺序排列，支持 create_ticket、answer_question、cancel_ticket、clarify。解析器仅返回建议动作。业务层负责派单、权限、持久化，并从当前知识卡读取答复和引用。

配置有效的 JEV_API_KEY 后，启动工作台默认调用远程 JEV。未配置密钥时自动使用规则，显式使用 --rules-only 可离线运行。通过 HotelServer 实例的 request_parser 属性注入其他适配器，业务测试可向 submit 传入 parser 关键字参数。JEV 在 SQLite 写事务前准备识别结果，事务内重新校验提交标识和工单状态，并处理多轮追问。无效结构或推理失败会退回规则解析。

## 远程 JEV

复制 `.env.example` 为 `.env`，填写站内 API Key。普通启动会在密钥存在时调用远程模型，也可用 `python app.py --jev-api` 要求使用 API。验收脚本默认离线，`python -m test.acceptance --jev-api` 使用真实接口并消耗额度，按意图、问答、流程分别输出成绩。

## 本机运行 JEV-9B

在仓库目录的 PowerShell 中运行。首次下载会将约 18 GB 的官方权重保存在仓库上一级，支持续传，并按首次获取的版本清单校验文件。推理使用支持 CUDA 的 PyTorch、Transformers、PEFT、Accelerate 和 bitsandbytes。当前机器的独立 Python 环境为 `..\.jev-env`。

在另一台使用相同 CUDA 版本的 Windows 机器上，可用以下命令创建评测环境。

```powershell
python -m venv ../.jev-env
& ../.jev-env/Scripts/python.exe -m pip install torch==2.12.0 --index-url https://download.pytorch.org/whl/cu126
& ../.jev-env/Scripts/python.exe -m pip install transformers==5.24.1 peft==0.22.0 accelerate==1.16.0 bitsandbytes==0.50.2
```

```powershell
python -m backend.jev.download ../models/JEV-9B
$env:HF_HUB_OFFLINE = '1'
& ../.jev-env/Scripts/python.exe -m backend.jev.eval --local ../models/JEV-9B --text '窗边的插座很烫，还有焦味'
& ../.jev-env/Scripts/python.exe -m backend.jev.eval --local ../models/JEV-9B
& ../.jev-env/Scripts/python.exe -m backend.jev.eval --local ../models/JEV-9B --compare
```

单句模式显示规则和模型各自给出的动作类别及优先级。批量评测读取数据包中有关联工单的服务请求，并追加两条否定和复合请求。整句命中要求动作顺序、类别和优先级全部一致，紧急动作另按类别统计漏判和多报。模型加载时间单列，解析耗时按整句统计。

`--compare` 使用同一份权重，在预热后对照原版和调整了判定提示与分句规则的版本，并分别运行专项用例。

在仓库目录运行以下命令，网页会使用优化后的本地 JEV 理解住客请求。

```powershell
$env:HF_HUB_OFFLINE = '1'
& ../.jev-env/Scripts/python.exe -u app.py --jev-model ../models/JEV-9B
```

模型在应用启动时加载一次，出现工作台地址后即可打开网页。模型判断服务类别和优先级，知识答复使用数据包，工单权限和派单由应用校验，推理失败时回退到规则解析。运行 `python app.py --rules-only` 可选择规则模式。

使用真实模型验证网页提交、紧急派单、追问续办和撤回时，可运行以下命令。测试使用临时数据库。

```powershell
& ../.jev-env/Scripts/python.exe -m test.jev_web_test --jev-model ../models/JEV-9B
```

## 经理运营分析

按[前端启动说明](web/README.md)启动 Vue 工作台，以经理 `MANAGER-1` 登录，打开「运营分析」。演示数据包历史数据时选择「数据包全周期」。点击「维修」可核对 36 张维修工单，占全部 150 张工单的 24%。点击任一单号可查看处理时间线。完整验收基准和画像组对接格式见[第三阶段设计与架构](docs/第三阶段-AI运营分析看板设计与架构.md)。

普通后端提供统计摘要。以本地 `--jev-model` 启动时，运营简报复用已加载的 JEV，由模型选择优先分析的指标和核查建议，服务端用快照中的数字和引用组成报告。也可在启动前设置 `HOTEL_REPORT_CHAT_BASE_URL`（例如 `http://127.0.0.1:11434/v1`）和 `HOTEL_REPORT_CHAT_MODEL`，调用已运行的本地兼容服务。页面显示实际生成方式；下载新模型并非启动看板的前提。

画像服务为可选集成，使用 `HOTEL_PROFILE_URL` 指向团队内部基础地址。默认从同库画像按请求发生时点读取有效偏好，可对照枕具、补水和客用品三类。全店指标和运营简报可独立验收。

在仓库根目录运行 `python -m unittest discover -s test -p "test_analytics*.py"` 可核对历史指标、实时新增、权限、简报引用及画像分组。测试使用临时数据库，画像接口使用本机测试服务。

## 本机运行语音识别

住客端语音输入调用 `POST /api/v1/asr`。支持两种引擎：远程 SiliconFlow API（默认，Qwen3-ASR-1.7B）与本地 sherpa-onnx Qwen3-ASR 0.6B；远程失败自动回退本地。

### 配置（config.yaml 与 .env）

- `config.yaml`（已提交）保存所有非密钥参数：`app`（pack/db/host/port/quiet/allowed_origins）、`jev.model`、`asr`（engine/local_model/provider/threads/warmup/max_upload_mb/max_total_len/max_new_tokens/remote）。
- `.env`（本地，已被 `.gitignore` 忽略）只存密钥：复制 `.env.example` 为 `.env`，填入 `SPEECH_API_KEY=...`。
- 优先级：**命令行参数 > config.yaml > 内置默认**；`.env` 只填充环境变量，不覆盖已有值。
- 对外部署示例：`--host 0.0.0.0 --allowed-origin https://your-domain.com`；`allowed_origins` 为 null 时按监听端口自动生成 `127.0.0.1/localhost` 与 5173/5174/5175。
- 前端开发代理可用环境变量覆盖：`VITE_BACKEND_URL`（默认 `http://127.0.0.1:8765`）、`VITE_PORT`（默认 `5173`），例如 `VITE_BACKEND_URL=http://127.0.0.1:9000 npm run dev`。

### 部署模型

本地模式需要以下权重；远程模式不需要。模型权重放在仓库上一级 `../models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25`，不进入仓库。目录需包含 `conv_frontend.onnx`、`encoder.int8.onnx`、`decoder.int8.onnx` 与 `tokenizer/`（约 937 MB）。缺失时服务启动会报 `ASR 模型缺少文件`。

方式 A：官方 GitHub Release 压缩包（支持断点续传）：

```powershell
curl -L --ssl-no-revoke -C - -o ../models/qwen3-asr.tar.bz2 `
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2
tar -xjf ../models/qwen3-asr.tar.bz2 -C ../models
```

方式 B：HuggingFace 国内镜像逐个下载（官方源偶发 502/429，可重试）。将以下 6 个文件按同名路径放入模型目录：

```text
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/conv_frontend.onnx
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/encoder.int8.onnx
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/decoder.int8.onnx
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/tokenizer/merges.txt
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/tokenizer/tokenizer_config.json
https://hf-mirror.com/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/resolve/main/tokenizer/vocab.json
```

### 安装依赖

CPU（默认）：

```powershell
python -m pip install -r backend/requirements.txt
```

GPU（可选，CUDA 12 + cuDNN 9，使用自带 torch 的 `.jev-env`；CUDA 初始化失败会自动回退 CPU 并在日志提示）：

```powershell
& ../.jev-env/Scripts/python.exe -m pip install -r backend/requirements-cuda.txt
```

### 启动

远程模式（默认，需先在 `.env` 填入 Key；config.yaml 已配置本地模型作为回退）：

```powershell
$env:SPEECH_API_KEY = 'sk-...'   # 或写入 .env
python app.py
```

远程调用失败（网络、鉴权、5xx）时自动回退本地模型；未配置 Key 但有本地模型时直接使用本地；两者都没有时语音接口返回 503。

纯本地模式（完全离线）：

```powershell
python app.py --asr-engine local --asr-model ../models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25
```

本地 GPU（可选，CUDA 12 + cuDNN 9，需使用带 torch 的 `.jev-env`）：

```powershell
& ../.jev-env/Scripts/python.exe -m pip install -r backend/requirements-cuda.txt
$env:HF_HUB_OFFLINE = '1'
& ../.jev-env/Scripts/python.exe -u app.py --asr-engine local `
  --asr-model ../models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25 --asr-provider cuda
```

远程参数可用 `--asr-remote-url`、`--asr-remote-model`、`--asr-remote-timeout`、`--asr-api-key-env` 覆盖 config.yaml；Key 不会打印到日志。远程模式会把音频发送到 SiliconFlow，纯本地模式不联网。

说明：GPU 模式会在导入 sherpa-onnx 前把 torch 自带的 CUDA/cuDNN DLL 目录加入 PATH（`backend/asr.py`）；依赖缺失或初始化失败时自动回退 CPU 并在日志提示。启动默认在后台预热模型（`--no-asr-warmup` 关闭），线程数用 `--asr-threads` 指定；识别前会裁掉首尾静音。

实测（RTX 4060 Laptop + i5-13500HX，11.4 秒测试音频）：CPU 约 6–7 秒；CUDA 约 12 秒。Qwen3-ASR 的 int8 量化算子不适合 CUDA EP，**建议使用默认 CPU 模式**，GPU 选项仅作实验保留。预热可省去首次请求约 20 秒的模型加载。

### 语音识别准确度评测

测试数据放在 `语音识别测试用/`（不随仓库提交）：

- `cases_input.xlsx` + `cases_input_wav/`：93 条自然语言（flows/intent/qa）
- `request_texts.xlsx` + `request_texts_wav/`：30 条住客请求

```powershell
# 默认：cases_input（93 条）
python -m test.asr_accuracy

# request_texts（30 条）
python -m test.asr_accuracy --xlsx 语音识别测试用/request_texts.xlsx `
  --wav-dir 语音识别测试用/request_texts_wav --wav-pattern "{idx:03d}_text.wav" `
  --id-col 0 --text-col 1 --source-col 0 --case-col 0 --action-col 0 `
  --csv asr_eval_request_texts.csv
```

评测脚本依赖 `openpyxl`；忽略标点/空白后统计完全匹配率与字符错误率（CER），并输出逐条 CSV。最近一次结果：`cases_input` 完全匹配 94.6%、CER 1.0%；`request_texts` 完全匹配 96.7%、CER 0.3%。
