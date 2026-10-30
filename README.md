# Agent Memory · 映迹电影推荐

面向对话式电影推荐的课程项目，探索如何把用户明确表达的偏好、观影状态和临时需求保存为记忆，并用于后续推荐。

当前 `frontend` 分支提供可独立启动的「映迹」交互演示：原生 HTML / CSS / JavaScript 前端，配套 FastAPI 服务和 SQLite 存储。演示使用 **12 部虚构电影、6 种类型和本地规则推荐**，无需模型密钥；安装依赖后，运行时无需访问外部电影或大模型服务。

## 代码入口与分支

本分支的演示代码完整保存在 [电影推荐前端演示_20261014](电影推荐前端演示_20261014/) 目录中，克隆 `frontend` 后即可按下方步骤运行。

| 入口 | 位置 |
|---|---|
| 演示安装与使用说明 | [演示 README](电影推荐前端演示_20261014/README.md) |
| 页面、样式与交互 | [frontend/](电影推荐前端演示_20261014/frontend/) |
| HTTP 接口、规则推荐与 SQLite 存储 | [app/](电影推荐前端演示_20261014/app/) |
| Windows 启动脚本 | [start.cmd](电影推荐前端演示_20261014/start.cmd) |
| 接口与持久化检查 | [scripts/](电影推荐前端演示_20261014/scripts/) |

项目的 [策略推荐分支](https://github.com/prq46633-arch/agent-memory/tree/feat/strategy-recommendation) 和 [存储记忆分支](https://github.com/prq46633-arch/agent-memory/tree/feat/storage-memory) 分别维护对应模块。本演示使用本目录中的 `app/` 实现；与上述模块的接口集成仍需单独完成。

## 当前功能

| 模块 | 已实现能力 |
|---|---|
| 对话选片 | 根据明确的类型偏好、排除条件和时长要求生成推荐，支持换一批、查看历史候选与推荐理由 |
| 长期记忆 | 保存明确的喜欢 / 不喜欢，同一演示用户可跨会话使用 |
| 临时条件 | 绑定当前选片任务；新建对话创建新任务，“延续本次条件”沿用任务；条件于北京时间午夜到期 |
| 记忆管理 | 搜索、分类、查看来源、手动添加、修改、停用、恢复与删除 |
| 文字录入 | 输入一段话，预览提取结果，勾选后批量保存；保留原文作为来源 |
| 片库与清单 | 按类型筛选、按片名搜索，分别记录“想看”和“看过”，支持修改观影状态 |
| 会话管理 | 新建、搜索、恢复、删除历史会话；删除会话保留已保存的长期偏好和观影记录 |
| 演示用户 | 用户 A / B 分别保存数据，便于观察用户间隔离行为 |
| 页面适配 | 桌面双栏布局，窄屏切换对话 / 推荐，提供弹窗和历史抽屉 |

## 快速开始

准备 Git 和 Python 3.12。以下命令在 Windows PowerShell 中执行：

```powershell
git clone --branch frontend --single-branch https://github.com/prq46633-arch/agent-memory.git
cd agent-memory
cd "电影推荐前端演示_20261014"

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

启动后打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。关闭服务窗口或按 `Ctrl+C` 停止服务。

已克隆仓库时，在工作区没有未提交改动的情况下，从仓库根目录更新：

```powershell
git fetch origin
git switch frontend
git pull --ff-only origin frontend
```

如果使用多个工作目录（Git worktree），直接进入 `frontend` 对应的目录执行最后一条命令。更新后进入演示目录，安装 `requirements.txt` 中的依赖并启动。

前端没有 Node 构建步骤，直接维护 `frontend/` 中的三个文件即可。页面交互依赖本地接口，请通过上述地址访问。

### 手动启动与数据保存

也可以在演示目录中手动启动；修改 `--port` 可换用其他端口：

```powershell
$env:DATABASE_PATH = "data/demo.db"
$env:PYTHONDONTWRITEBYTECODE = "1"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

首次启动会自动创建数据库目录和表。通过 `start.cmd` 启动时，数据保存在演示目录的 `data/demo.db`；重启服务后仍可读取。该数据库、运行日志、虚拟环境、缓存和 `.env` 已加入忽略规则，不随前端演示代码提交。直接运行服务而未设置 `DATABASE_PATH` 时，默认数据库为 `data/memory.db`。

健康检查：[http://127.0.0.1:8765/api/health](http://127.0.0.1:8765/api/health)；交互式接口文档：[http://127.0.0.1:8765/docs](http://127.0.0.1:8765/docs)。

## 新建测试用户

当前本地版本的 **Backend4** 模式使用正整数用户 ID：连接后端后，输入未使用过的 ID 并点击 **Connect user**，再点击 **New session**，即可自动创建测试用户和首个会话。保持同一 ID 新建会话可测试跨会话记忆；换一个未使用过的 ID 可从空白用户开始测试。**Demo** 模式提供内置的 **Demo user A / B**。

完整页面操作、Mock / 真实服务地址与用户隔离测试方法见 [新建测试用户说明](电影推荐前端演示_20261014/README.md#新建测试用户)。

## 五分钟体验

1. 输入“我喜欢科幻片，推荐几部电影”，查看推荐和新增的长期偏好。
2. 打开一部电影的推荐理由，查看匹配条件及关联记忆来源。
3. 点击“想看”，进入“观影清单 → 想看”，确认它与“已看”分开。
4. 新建对话，输入“按我的长期偏好推荐几部电影”，观察跨会话记忆。
5. 输入“今晚只看喜剧，90分钟以内”，观察临时条件对候选的影响。
6. 进入“我的记忆 → 添加记忆 → 文字录入”，输入“我喜欢动画，想看《星海回声》”，提取、核对并保存所选记忆。
7. 在“我的记忆”中修改或停用偏好，回到对话重新推荐；在“片库”中尝试类型筛选和片名搜索。
8. 从“历史会话”恢复或删除对话，切换演示用户 B 检查数据隔离。

## 项目结构

```text
agent-memory/
├── README.md
├── labeled_samples.jsonl          # 仓库已有的数据文件
├── redial.db                      # 仓库已有的数据库文件
└── 电影推荐前端演示_20261014/
    ├── README.md                  # 演示使用说明
    ├── start.cmd                  # Windows 启动入口
    ├── requirements.txt           # Python 依赖
    ├── frontend/
    │   ├── index.html             # 页面入口
    │   ├── style.css              # 样式与响应式布局
    │   └── app.js                 # 交互与接口调用
    ├── app/
    │   ├── main.py                # HTTP 接口与静态文件服务
    │   ├── engine.py              # 记忆提取、更新与推荐规则
    │   ├── schema.sql             # 基础数据库结构
    │   └── checks.py              # 引擎检查
    ├── scripts/                   # 检查脚本与历史界面生成脚本
    ├── docs/                      # 验证结果、修改说明与截图
    └── data/                      # 运行时自动创建，Git 忽略
```

当前演示使用 `app/engine.py` 中的虚构片库，不读取仓库根目录的 `redial.db` 或 `labeled_samples.jsonl`。`scripts/build_frontend.py` 是历史界面生成脚本，依赖相邻原项目；启动、维护和验证当前演示无需执行它。

## 验证方法

在演示目录中，使用安装好依赖的环境运行：

```powershell
.\.venv\Scripts\python.exe -B scripts/check_prototype.py
.\.venv\Scripts\python.exe -B scripts/check_frontend_update.py
.\.venv\Scripts\python.exe -B scripts/check_session_deletion.py
```

现有检查共 **61 项**：接口与持久化 15 项、引擎规则 10 项、文字录入与前端更新集成 16 项、会话删除 20 项。检查使用临时数据库，不清空正在使用的演示数据；第一个脚本会更新 `docs/prototype-check-results.json`。

若已安装 Node.js，可额外执行 `node --check frontend/app.js` 检查脚本语法。Node.js 仅用于此项检查，不是演示运行依赖。

最近核验：**2026-10-23，Python 3.12.14，61 项检查全部通过，JavaScript 语法检查通过**。

## 接口概览

`{user}` 为 `demo` 或 `guest`，完整请求字段可在启动后的 `/docs` 中查看。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/health` | 服务与演示模式状态 |
| GET | `/api/v1/{user}/state` | 读取记忆、片库与会话等状态 |
| POST | `/api/v1/{user}/sessions` | 新建 / 延续会话 |
| GET / DELETE | `/api/v1/{user}/sessions/{sid}` | 读取 / 删除会话 |
| POST | `/api/v1/{user}/sessions/{sid}/messages` | 对话、推荐和反馈 |
| POST | `/api/v1/{user}/memories` | 手动添加记忆 |
| POST | `/api/v1/{user}/memories/extract` | 文字提取预览，不写入记忆 |
| POST | `/api/v1/{user}/memories/batch` | 校验并保存勾选的提取结果 |
| PUT / PATCH / DELETE | `/api/v1/{user}/memories/{mid}` | 修正 / 停用或恢复 / 删除记忆 |

## 实现范围与后续工作

当前版本用于演示交互与记忆状态流。文字理解基于明确关键词和演示片名；类型包括科幻、喜剧、动画、悬疑、恐怖、剧情。推荐先应用临时条件并排除已看电影，再按固定偏好规则排序；未接入真实电影服务或大语言模型，尚无正式推荐效果评测。

用户选择器仅用于演示数据归属，没有登录认证。观影清单记录状态，尚未实现多次观影事件、观看日期及次数。当前也未实现完整的记忆关系图谱、置信度衰减、分区合并和通用自然语言理解。后续可依次完善接口契约、认证与数据模型，接入真实片库和模型，再开展推荐策略评测。

## 相关文档

- [演示使用说明](电影推荐前端演示_20261014/README.md)
- [2026-10-16 前端修改说明](电影推荐前端演示_20261014/docs/前端修改说明_20261016.md)
- [接口与引擎检查结果](电影推荐前端演示_20261014/docs/prototype-check-results.json)
- [早期页面验收记录](电影推荐前端演示_20261014/docs/页面验收记录.md)
- [早期功能范围与协议差异说明](电影推荐前端演示_20261014/工作完成情况与未实现功能说明.md)

早期文档和截图记录的是 2026-10-14 的版本；此后已移除“变化记录”页面，并增加片库入口、文字提取录入和会话删除等功能。当前操作以本 README 和现有代码为准。
