# 映迹 · 有记忆的电影助手（原项目离线版）

映迹（Yingji）是一款面向个人观影场景的电影助手。用户通过多轮对话表达想看的内容，系统结合本轮需求、个人偏好和电影目录，帮助用户找到合适的影片。

本目录以原项目 `远端分支/main` 的集成版为基础，支持调用服务器现有的 Qwen3-8B vLLM 服务，也支持随包的本地 DeepSeek 模型。后端保留原版分阶段抽取、意图判断、模型选片和回复流程；前端已同步为 `L2-yingji` 的 `boot-20261113-cinema-9` 版本。

## 服务器部署与运行

### 1. 运行环境与配置

应用启动器要求 Linux x86_64 和 Python 3.8+，使用随包的 `images/yingji-linux-amd64.tar` 提取 Python 及依赖。项目目录、业务代码和 `movies.db` 需要完整上传到 `~/L2-yingji-original-offline`。

当前 Qwen 接入配置如下。模型列表接口已在服务器返回 `Qwen3-8B`，名称区分大小写。

| 配置 | 值 | 用途 |
| --- | --- | --- |
| `LM_BACKEND` | `vllm` | 使用现有 vLLM 服务 |
| `VLLM_BASE_URL` | `http://127.0.0.1:9002/v1` | 模型接口地址 |
| `VLLM_MODEL_NAME` | `Qwen3-8B` | 服务返回的模型 ID |
| `VLLM_API_KEY` | `sk-anything` | 当前服务的调用配置 |
| `YINGJI_PORT` | 示例使用 `18765` | 映迹网页与 API 的监听端口，程序默认值为 `8765` |

这里的 `127.0.0.1` 指应用所在服务器。按此配置，应用和 vLLM 运行在同一台服务器。SSH 登录端口为 `60042`，模型接口端口为 `9002`，网页端口另行配置。

### 2. 在 Xshell 启动 Qwen 版本

在服务器终端执行以下完整配置。新开终端时重新执行这些 `export` 命令。

```bash
cd ~/L2-yingji-original-offline
export LM_BACKEND=vllm
export VLLM_BASE_URL=http://127.0.0.1:9002/v1
export VLLM_MODEL_NAME=Qwen3-8B
export VLLM_API_KEY=sk-anything
export YINGJI_PORT=18765
```

此前服务器的 `8765` 和 `8766` 均出现端口占用。先检查示例端口 `18765` 是否可用。

```bash
ss -ltnp | grep -E ':(8765|8766|18765)\b'
```

如果输出中出现 `18765`，选择另一个空闲端口并更新 `YINGJI_PORT`。确认模型服务返回的 `id` 为 `Qwen3-8B` 后启动应用。

```bash
curl --max-time 10 -fsS -H "Authorization: Bearer $VLLM_API_KEY" "$VLLM_BASE_URL/models"
python3 start-native.py
```

首次启动会解压随包运行环境。启动器连接已有 vLLM，偏好抽取、意图判断、选片和回复均调用 Qwen。看到下面的输出表示应用启动检查通过，随后可进行真实对话验证。

```text
Yingji is ready at http://127.0.0.1:18765/ (vLLM Qwen3-8B).
```

前台运行时保持终端打开，按 Ctrl+C 停止。默认模型就绪等待时间为 600 秒，可用 `YINGJI_STARTUP_TIMEOUT=900 python3 start-native.py` 延长等待。启动后可在另一个服务器终端检查应用状态。

```bash
curl --max-time 10 -fsS http://127.0.0.1:18765/api/health
```

应返回 `status` 为 `ok`、`model` 为 `Qwen3-8B`、`release` 为 `original-offline-20261114`、`performance_mode` 为 `legacy`。

### 3. 在本机建立转发并打开网页

在自己电脑的 Windows PowerShell 中执行以下命令，输入服务器登录密码后保持窗口打开。

```powershell
ssh -p 60042 -N -L 18765:127.0.0.1:18765 limenghan@222.199.207.10
```

浏览器访问 [http://127.0.0.1:18765/](http://127.0.0.1:18765/)，按 Ctrl+F5 刷新。输入正整数用户编号，连接用户并新建会话，然后发送消息。相同用户编号可跨会话读取已保存的数据。

若服务器网页端口改动，需要同步修改转发参数最后一个端口。若本机 `18765` 被占用，可使用 `-L 18766:127.0.0.1:18765` 并在浏览器访问本机 `18766`。


## 项目功能

| 功能 | 说明 |
| --- | --- |
| 电影对话与推荐 | 支持中英文交流，由模型理解本轮需求，结合片库筛选、排序和模型选片生成推荐。离线片库收录 9,742 部电影，年份为 1902—2018，在线搜索关闭 |
| 记忆策略 | 每轮可选 No Memory、All Memory 或 Selective Memory，分别表示不读取历史记忆、使用本轮人物范围内的全部适用记忆，或只取相关记忆。No Memory 仍可抽取并保存本轮新表达的偏好 |
| 我的记忆 | 支持搜索、编辑、手工录入和删除偏好，也可输入一段文字，预览抽取结果后勾选保存 |
| 人物范围 | 区分本人、伴侣等观影对象，按本轮人物范围读取偏好和组织推荐 |
| 观影记录与反馈 | 可记录想看、已看、评价和重看；接受推荐、不感兴趣等反馈可撤销，并参与后续排序 |
| 会话与历史 | 可查找、隐藏、恢复会话并导出历史；按原请求编号查看处理状态或找回已完成结果 |

## 文件夹结构

```text
L2-yingji-original-offline/
├── README.md                         项目说明与运行指南
├── start-native.py                   Linux 原生启动入口
├── start.sh                          Shell 启动入口
├── backend-runtime/                  原项目核心后端与测试
├── source/电影推荐前端演示_20261014/
│   ├── frontend/                     网页、样式、脚本与图片
│   └── scripts/                      业务集成层与回归脚本
├── deploy/                           离线模型适配与网页服务入口
├── images/                           随包运行环境归档
├── models/                           DeepSeek 模型与许可说明
├── movies.db                         只读电影目录
├── native-data/                      首次运行创建的用户数据
├── .native-runtime/                  首次运行提取的环境缓存
├── validation/                       打包时的验证结果
├── SOURCE-MANIFEST.json              初始打包来源与适配记录
├── SHA256SUMS                        初始打包校验清单
└── 验证报告.md                       初始离线包验证报告
```

## 项目结构与模块说明


```mermaid
flowchart LR
    Browser["本机浏览器"] --> Tunnel["SSH 本地转发"]
    subgraph Server["Linux 服务器"]
        Launcher["start-native.py"] --> Web["FastAPI 网页与 API"]
        Model["现有 vLLM Qwen3-8B 服务"]
        Web --> Model
        Web --> Catalog["SQLite 电影目录"]
        Web --> UserDB["SQLite 用户数据"]
    end
    Tunnel --> Web
```

存储与记忆、电影匹配、记忆抽取、策略与推荐是四个核心业务模块。下文的 `frontend/` 和 `scripts/` 都位于 `source/电影推荐前端演示_20261014/`，固定版后端位于 `backend-runtime/`。

### 1. 存储与记忆管理

这个模块按用户编号保存会话、消息、记忆和处理记录。它接收抽取模块给出的候选记忆，根据已有记录决定新增、合并或更新。记忆分为短期、长期和观影事件，可随新证据强化或随时间衰减。推荐模块可查询当前观影对象的适用记忆，也可按相关性取出一部分。手动录入和文本抽取预览同样走这里的保存逻辑，预览结果要经用户确认才会保存。

- `backend-runtime/src/storage_memory/store.py` 提供 `MemoryStore`，负责记忆、会话、消息和请求记录的读写。
- 同目录的 `schema.sql` 定义 SQLite 表结构，`db.py` 负责连接、建表、迁移和事务。
- 同目录的 `identity.py` 判断候选和已有记录是否是同一条记忆，`rules.py` 负责置信度、强化、衰减和相关性计算。
- `scripts/backend4_memory_inputs.py` 实现手动录入、文本抽取预览和确认保存的接口。

### 2. 电影匹配与片库检索

这个模块把用户提到的片名对应到片库中的电影 ID。同名影片可借助年份区分。匹配会返回已匹配、有歧义或未匹配，供调用方决定是否需要澄清。它也支持按 ID 查询详情，以及按类型、排除类型和年份范围查询候选。推荐卡的片名、年份和类型来自片库。

- `backend-runtime/movie_matcher.py` 实现片名标准化、精确与模糊匹配、影片详情和候选查询。
- `backend-runtime/src/strategy_recommendation/adapters/movie_adapter.py` 把片库查询接入后端，并校验输入与返回数据。
- `movies.db` 是随包电影目录。离线运行时用它查片，用户数据保存在独立的数据库中。

### 3. 记忆抽取

这个模块把本轮自然语言转换成两类结构化数据。第一类是候选记忆，例如从「我一直喜欢科幻片」中提取观影对象、类型偏好和原文证据。第二类是本轮选片条件，例如从「给我找一部喜剧」中提取影片类型，用于筛选候选。候选记忆由存储模块决定如何写入，本轮选片条件用于这次请求。

- `backend-runtime/src/memory_extractor/extractor.py` 组织模型输入，解析并校验候选记忆及选片条件。
- `scripts/backend4_semantics.py` 根据本轮原文整理类型、否定偏好和记忆更正等信息。
- Qwen vLLM 与本地 DeepSeek 的连接及结构化输出处理由第 8 节的 `deploy/local_model.py` 提供。

### 4. 记忆策略与推荐

收到明确的推荐请求后，这个模块先确定观影对象和可用记忆，再根据本轮要求筛选电影、排序候选，并把候选交给本地模型选片。No Memory 不读取历史记忆，All Memory 使用该观影对象范围内的全部适用记忆，Selective Memory 只选与本轮相关的记忆。模型选出的影片 ID 必须来自候选，引用的记忆 ID 也必须来自本轮允许使用的记录，通过检查后才会生成推荐卡。

- `backend-runtime/src/strategy_recommendation/chat_turn.py` 串联抽取、存储、记忆读取、候选查询、模型选片和结果保存。
- 同目录的 `strategies.py` 实现三种记忆读取策略，`prompt.py` 组织推荐输入，`validation.py` 校验影片 ID、数量、重复项和记忆引用。
- `scripts/backend4_subjects.py` 区分本人、伴侣等观影对象，`scripts/backend4_constraints.py` 处理选片和重看限制。
- `scripts/backend4_ranking.py` 选择相关记忆并排序候选，`scripts/backend4_evidence.py` 用可核验的片库字段组织推荐理由。

### 5. 对话服务与会话管理

这个模块承接浏览器的对话请求，判断用户是在闲聊、更新偏好还是要求推荐，并组织本轮回复。只有需要推荐时才执行选片。它还提供会话和历史查询，记录每条请求的状态。已完成的请求可以按原编号取回结果，避免重复生成和写入。

- `scripts/backend4_policy.py` 组装应用路由，把各业务模块接入本轮对话。
- `scripts/backend4_dialogue.py` 判断本轮意图，使用策略允许的上下文生成回复。
- `backend-runtime/src/strategy_recommendation/api/routes.py` 提供对话、会话与历史接口，`scripts/backend4_sessions.py` 补充会话隐藏与恢复。
- `backend-runtime/src/strategy_recommendation/request_coordinator.py` 管理请求编号、执行状态和已完成结果的重放。

### 6. 网页交互

网页负责接收用户输入、展示聊天和电影卡片，并提供记忆、观影记录和反馈界面。它通过 HTTP API 和后端交换数据。浏览器收到结果后负责展示，模型推理和 SQLite 读写在服务器上完成。前端使用 HTML、CSS 和原生 JavaScript，运行时无需 Node.js。

- `frontend/index.html` 定义页面结构并加载资源，`frontend/mode-loader.js` 检查前端组件并加载正式界面。
- `frontend/api-client.js` 封装 HTTP 请求、响应校验及连接错误，`frontend/backend4-ui.js` 负责对话、会话、历史和推荐卡的页面交互。
- `frontend/memory-input-ui.js` 提供记忆录入和预览，`frontend/viewing-ui.js` 与 `frontend/feedback-ui.js` 分别处理观影与反馈操作。

### 7. 个人观影与推荐反馈

观影记录保存用户对具体影片的想看、已看、评价和重看等状态。推荐反馈记录对某张推荐卡的接受或不感兴趣，接受推荐不会自动记为已看。在相应的记忆策略和观影对象范围下，推荐模块可参考观影记录筛选影片，并使用反馈调整后续排序。

- `scripts/backend4_viewing.py` 实现观影状态和事件的读写，为选片提供已看记录等信息。
- `scripts/backend4_feedback.py` 保存接受、不感兴趣和撤销等操作，按用户及观影对象计算排序调整。


### 8. 模型接入与运行

启动器通过 `LM_BACKEND=vllm` 选择现有 Qwen 服务，使用随包 Python 和动态库启动网页后端。启动检查调用 `/v1/models` 并匹配模型名称，推理请求发送到 `/v1/chat/completions`。vLLM 模式使用 JSON 对象输出，并通过 `chat_template_kwargs.enable_thinking=false` 关闭思考模式。返回内容交给业务模块解析和校验。

- `start-native.py` 提取运行环境、选择模型模式并管理本次启动的应用进程。随包模式还会校验和启动本地 DeepSeek。
- `deploy/server.py` 加载后端、片库和前端，提供网页、API 与健康检查。
- `deploy/local_model.py` 统一处理模型调用。Qwen 模式最多输入 12 个选片候选，随包 DeepSeek 模式最多 8 个。输出上限为 1024 token，格式尝试最多两次。

## 一轮对话怎么执行

```mermaid
flowchart TD
    A["用户发送本轮消息"] --> B["模型抽取偏好与本轮条件"]
    B --> C["模型判断本轮意图"]
    C --> M["校验并保存记忆，按策略读取适用记忆"]
    M --> D{"本轮是否请求推荐"}
    D -->|是| E["筛选并排序片库候选"]
    E --> F["模型从候选中选片"]
    F --> V["校验影片与记忆引用，整理推荐卡"]
    V --> G["模型生成对话回复"]
    D -->|否| G
    G --> H["保存本轮结果并返回网页"]
```

业务层负责记忆读写、人物范围、选片约束和结果校验；模型负责语言理解、候选选片与回复。已完成的请求按原编号重放，直接返回保存的结果。

## 数据保存与前端更新

首次运行会在本目录创建 `native-data/memories.db`，用于保存会话、消息、记忆和反馈。请备份整个 `native-data/`；更新代码时保留该目录。电影目录 `movies.db` 与用户数据分开保存。

当前前端同步自 `L2-yingji`，版本为 `boot-20261113-cinema-9`。服务器更新前端时，覆盖 `source/电影推荐前端演示_20261014/frontend/`，然后在浏览器按 Ctrl+F5。前端更新保留本包原版后端流程；`L2-yingji` 的后续后端修复和 balanced 加速流程属于另一套实现。

`SOURCE-MANIFEST.json`、`SHA256SUMS` 和原验证报告记录初次打包状态。前端同步及 vLLM 适配后，清单中部分文件的校验值已过期。启动器仍校验首次提取的运行环境和片库，随包模式另行校验 DeepSeek 权重。

## 验证记录

初始离线包已完成以下本机验证，详细结果见 [验证报告](验证报告.md) 和 `validation/`：

| 检查 | 结果 |
| --- | --- |
| 原集成版后端回归 | 159 项通过 |
| 片库完整性 | SQLite 检查通过，9,742 部电影 |
| 模型与运行环境归档 | 完整 SHA-256 校验通过 |
| 原生离线启动 | 随包 Python、DeepSeek 8B 和 FastAPI 启动成功 |
| 网页静态资源 | 初始包 23 个资源 HTTP 检查通过 |
| 真实模型推荐 | 一轮喜剧推荐成功，4 次模型调用，耗时 151.54 秒 |
| 请求重放与记忆保存 | 原响应重放、手工保存和重复提交通过 |

随后同步前端时，70 个前端文件与当时的 `L2-yingji` 前端一致，17 个 JavaScript 文件语法检查通过，页面资源引用及同源 API 配置检查通过。本次前端同步后的完整浏览器交互验收尚未执行。上述耗时为本机 WSL CPU 单次测量，服务器运行时间以实际使用为准。

### Qwen vLLM 接入验证

本地已通过 Python 语法检查，以及模拟接口下的认证头、模型列表匹配、名称不匹配拒绝、请求参数和 JSON 解析检查。服务器实测 `/v1/models` 返回 `Qwen3-8B`，模型列表接口可访问。

服务器启动曾因模型名大小写不一致及网页端口 `8765`、`8766` 占用受阻。本文使用 `18765` 作为待检查的替代端口。当前尚未确认应用最终启动成功，Qwen 的完整对话、记忆抽取和推荐效果仍待真实运行验收。
