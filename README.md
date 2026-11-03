# 映迹 · 有记忆的电影助手

映迹将电影对话、个人记忆、在线选片和观影记录放在同一个界面中。当前网页固定连接本机真实 DeepSeek 后端，支持中文与英文；前端无需 Node 构建。

更新日期：2026-11-03。`main` 包含前端、固定版本后端、项目片库、应用扩展、测试和启动说明。以下流程用于 **Windows 64 位电脑上的本机运行**；首次使用会创建自己的空白数据，不包含开发者的密钥或个人聊天记录。

## 当前功能

| 功能 | 当前支持 |
|---|---|
| 电影对话 | 自然聊天、按需推荐、推荐数量与换片约束、本人／伴侣／共同观看等人物范围 |
| 三种记忆策略 | 每轮选择 No Memory、All Memory、Selective Memory；人物隔离与候选硬约束独立检查 |
| 在线影片搜索 | 默认使用免密钥 DuckDuckGo 检索；有片名、年份等摘要证据的在线影片参与推荐，卡片与历史保留网页来源 |
| 我的记忆 | 筛选、搜索、来源、编辑、软删除、手动录入、文字抽取预览及勾选保存 |
| 个人观影管理 | 想看、已看、评价、观看日期、重看、撤销、片库搜索和明确同步电影记忆 |
| 推荐反馈 | 接受推荐、不感兴趣与撤销；按用户和选片对象保存，影响后续召回与排序 |
| 会话管理 | 以“开始时间 · 对话主题 · 轮数”显示名称，支持主题搜索、隐藏、恢复和完整历史导出 |
| 语言与界面 | 新回复跟随本轮输入或明确语言要求；中英文界面、加大字号、宽屏对齐布局、手机阅读及可关闭动效 |

会话名称使用已有用户消息生成，不调用模型、不改写原对话。接受推荐与想看、已看、喜欢分别保存。界面切换不翻译历史原文；推荐表单按当前界面语言生成新请求。

## 首次安装

### 1. 准备工具并克隆 main

需要 Git、普通 Windows PowerShell、自己的 DeepSeek API 密钥，以及能访问 GitHub、Python 包索引和模型服务的网络。当前启动预检精确要求 **CPython 3.12.14、64 位**，其他 3.12 小版本或 Python 3.13 也不能直接替代。

Python 3.12.14 的 [Python.org 发布页](https://www.python.org/downloads/release/python-31214/)只提供源码，没有 Windows 安装器。下面使用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 获取指定版本；uv 提供的 CPython 构建来自其维护的 python-build-standalone。

尚未安装 uv 时，可按其官方说明安装；支持 WinGet 的电脑可以执行：

```powershell
winget install --id=astral-sh.uv -e
```

安装 Git 或 uv 后重新打开 PowerShell，确认 `git --version` 和 `uv --version` 能执行。然后在自己选择的工作文件夹中克隆：

```powershell
git clone --branch main https://github.com/prq46633-arch/agent-memory.git
cd "agent-memory/电影推荐前端演示_20261014"
```

保留完整 Git 历史；不要使用 GitHub 的 Download ZIP 或 `--depth 1` 浅克隆代替。固定后端导出需要历史提交中的文件。后续安装命令均在上述演示目录执行。

### 2. 创建准确版本的 Python 环境

以下两种方法选择一种；已有 `.venv-real` 时先检查其版本，不重复创建或覆盖。

使用 uv 创建环境：

```powershell
uv python install cpython-3.12.14-windows-x86_64-none
uv venv --seed --python cpython-3.12.14-windows-x86_64-none .venv-real
```

如果已自行安装 CPython 3.12.14 x64，也可以用它执行 `py -3.12 -m venv .venv-real`，随后必须通过下面的版本检查。`py -3.12` 本身不保证选中 3.12.14。

```powershell
.\.venv-real\Scripts\python.exe -c "import struct, sys; assert sys.implementation.name == 'cpython' and sys.version_info[:3] == (3, 12, 14) and struct.calcsize('P') * 8 == 64, 'Requires CPython 3.12.14 x64'; print(sys.version)"
if ($LASTEXITCODE -ne 0) { throw "Python 版本不符合要求，请先修正环境。" }
```

不需要激活虚拟环境，后续直接使用它的 `python.exe`。

### 3. 安装依赖、导出后端并预检

```powershell
.\.venv-real\Scripts\python.exe -m pip install -r requirements-real-local.txt
if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，请先检查上面的错误。" }
.\.venv-real\Scripts\python.exe -m pip check
if ($LASTEXITCODE -ne 0) { throw "依赖存在冲突，请先修正环境。" }
.\.venv-real\Scripts\python.exe -B scripts/stage_backend4.py --source-root .. --output local-real/backend-runtime
if ($LASTEXITCODE -ne 0) { throw "后端导出未完成；已有目录时请保留它并检查预检结果。" }
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --preflight-only
if ($LASTEXITCODE -ne 0) { throw "离线预检失败，请先按错误代码处理。" }
```

成功时会看到 `staged`（导出 46 个源码文件）和 `static_preflight_passed`。预检不读密钥、不调用模型，也不创建个人数据库。

本流程只安装 `requirements-real-local.txt`，其中已锁定本次验证的直接和间接运行依赖。根目录的 `requirements`、`requirements-api*.txt`、`requirements-real-cp313-win32.txt` 及演示目录的旧 `requirements.txt` 用途不同，不要把所有清单叠加安装。

环境创建和后端导出只需首次执行。已有 `local-real/backend-runtime` 时，跳过导出，直接运行预检；导出器会拒绝覆盖目录。不要通过删除已有数据、修改源码哈希或修改版本期望来绕过检查。

### 4. 创建本机密钥文件

仍在演示目录执行。以下命令只在文件不存在时复制模板，不覆盖已有密钥：

```powershell
if (-not (Test-Path -LiteralPath 'local-real/.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination 'local-real/.env'
}
notepad local-real/.env
```

在记事本中填写并保存，文件示例：

```dotenv
DEEPSEEK_API_KEY=your_deepseek_api_key
MOVIE_WEB_SEARCH=duckduckgo
```

把示例密钥替换为自己的有效值，只填写密钥本体。文件必须名为 `.env`，不是 `.env.txt`；不要上传它。也可使用启动终端的 `DEEPSEEK_API_KEY` 环境变量，环境变量优先于文件；旧环境变量可能覆盖刚编辑的文件。

模型账户需要可用额度和网络连接。在线搜索无需额外 API 密钥；如需停用，将 `MOVIE_WEB_SEARCH` 改为 `off` 后重启真实后端。Node.js 仅用于可选的开发检查，不是系统启动依赖。

## 日常启动

首次安装完成后，日常只需要下面两步。打开两个普通 PowerShell 终端，都进入克隆仓库内的 `电影推荐前端演示_20261014` 目录；不要在受限的运行环境中启动真实模型服务。端口 `8002` 和 `8765` 需要可用。

先在第一个终端启动真实后端：

```powershell
.\start-real.cmd
```

启动器检查固定源码、依赖、仓库内片库和一次实际模型连接，通过后监听 `127.0.0.1:8002`。看到 `model_connection_passed` 和 `starting` 后，再启动网页。已有运行目录自动使用 `--resume`；服务已正常运行时直接使用原服务。

再在第二个终端启动网页：

```powershell
.\start.cmd
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，输入正整数用户编号连接已有用户，或明确新建会话。返回同一编号可读取原会话、记忆与观影记录。数字编号是本机测试身份机制，没有登录认证。

保持两个终端运行。停止服务时在对应终端按 `Ctrl+C`；再次启动仍使用原数据库。不要直接双击 HTML 文件，也不需要选择旧 Demo / Backend4 模式或填写后端地址。

| 服务 | 地址 | 用途 |
|---|---|---|
| 页面 | `http://127.0.0.1:8765` | 静态界面与本地资源 |
| 页面状态 | `http://127.0.0.1:8765/api/health` | 检查前端服务 |
| 真实后端状态 | `http://127.0.0.1:8002/api/v1/health` | 检查后端服务及依赖模式 |

当前网页固定连接 8002。旧 Demo / Mock 模式及地址切换步骤仅保留在历史开发材料中。搜索被限流、出现验证页或缺少可用证据时，系统明确说明本轮仅使用本地片库；真实后端不可用时禁用业务写入。

## 启动故障排查

| 提示或现象 | 检查方式 |
|---|---|
| `git` 或 `uv` 无法识别 | 安装后重开终端，按工具官方说明确认命令可用 |
| `python_mismatch` | 检查 `.venv-real` 是否确为 CPython 3.12.14、64 位 |
| `dependency_version_mismatch` | 使用当前 `requirements-real-local.txt` 安装，执行 `pip check`，不要混装旧清单 |
| 导出提示历史对象不存在 | 使用完整 Git 克隆；ZIP 和浅克隆不包含导出所需历史 |
| 导出提示目录已存在 | 保留该目录，跳过重复导出并运行预检；不要删除个人运行库 |
| `credential_missing` 或模型认证失败 | 检查 `local-real/.env`、扩展名、密钥和账户额度；注意终端环境变量优先 |
| `restricted_network_environment` | 改用普通本机 PowerShell 启动，不修改程序门禁 |
| `model_connection_failed`、`model_network_permission_denied` | 检查本机到模型服务的网络与运行权限 |
| `service_port_unavailable` | 检查是否已有服务运行，不重复启动；当前页面与后端端口必须配套 |
| 页面显示后端未连接 | 保留后端终端，确认实际模型检查通过，再打开上表的健康检查地址 |

本说明用于其他 Windows 电脑的本机运行。若要上传 Linux 或公网服务器，还需配置服务器访问地址、反向代理／访问来源、进程管理和数据持久化；当前浏览器中的 `127.0.0.1` 指向访问者自己的电脑。

## 使用与数据边界

- **记忆策略**：No Memory 不读取历史聊天、已保存记忆、观影历史或推荐反馈，仍可处理本轮输入并保存明确的新偏好。All 和 Selective 按本轮人物范围使用有效记忆。
- **保存与撤销**：记忆、观影事件和推荐反馈分别保留各自的状态、来源与操作回执。历史消息和已完成请求保持原样。
- **未确认请求**：断网或超时后，在“操作与请求”查看状态及恢复材料，保留原请求编号。系统不会自动换编号重发聊天。
- **在线资料**：搜索仅接收影片查询，不接收用户编号或完整历史；来源标题和摘要属于不可信资料。摘要证据校验不等同于来源真实性保证。
- **影片字段**：本地与在线候选的片名、年份、类型参与约束检查。演员、导演、时长、评分、平台等硬条件仍按当前可核验范围保守处理。

项目固定片库位于仓库内。个人聊天和记忆运行库、`.env`、密钥、虚拟环境、日志、缓存、备份及 `outputs/` 下的联调材料不上传 GitHub。已有数据更新前保留备份，避免通过清空数据库处理启动问题。

## 开发检查

在前端演示目录、已完成上述依赖安装和固定后端导出的环境中运行：

```powershell
.\.venv-real\Scripts\python.exe -B -m unittest discover -s scripts -p "test_*.py" -q
node scripts/test_mode_loader.cjs
node --test scripts/test_session_labels.cjs scripts/test_recommendation_language.cjs scripts/test_web_sources.cjs
```

Node.js 仅用于前端检查。Python 回归使用隔离数据库和模型替身；真实模型、在线搜索和浏览器联调的范围见各功能说明，真实验证会使用模型额度。固定合成样本和小样本验收不代表正式推荐准确率。

2026-11-03 已使用 uv 新下载的 CPython 3.12.14 x64 和独立虚拟环境复核首次安装流程：依赖安装、46 个后端源码导出、预检和模板复制通过，174 项 Python 与 161 项 Node 检查全部通过。具体范围与未验证项目见[首次安装验证记录](电影推荐前端演示_20261014/docs/startup-verification-20261103.md)。

## 仓库目录

| 位置 | 内容 |
|---|---|
| `电影推荐前端演示_20261014/frontend/` | 当前网页、太空主题资源、语言与会话名称组件 |
| `电影推荐前端演示_20261014/app/` | 页面与静态文件服务；旧演示模块作为历史代码保留 |
| `电影推荐前端演示_20261014/scripts/` | 真实服务启动器、应用扩展、回归与联调脚本 |
| `src/memory_extractor/` | 模型记忆抽取 |
| `src/storage_memory/` | SQLite 记忆、会话与请求账本 |
| `src/strategy_recommendation/` | 推荐流程及固定后端 HTTP 接口 |
| `movie_matcher.py`、`data/movie_matching/redial_v33.db` | 固定电影匹配模块与项目片库 |
| `tests/`、`docs/` | 后端测试和模块接口说明 |

## 详细说明

- [前端操作](电影推荐前端演示_20261014/README.md) · [从 main 安装的路径说明](电影推荐前端演示_20261014/docs/main-integration-20261030.md)
- [真实模型接入](电影推荐前端演示_20261014/docs/deepseek-local-runbook.md) · [真实后端单入口](电影推荐前端演示_20261014/docs/real-only-20261031.md)
- [会话名称](电影推荐前端演示_20261014/docs/session-names-20261101.md) · [隐藏与恢复](电影推荐前端演示_20261014/docs/session-visibility-20261030.md)
- [回复语言](电影推荐前端演示_20261014/docs/reply-language-20261031.md) · [中英文界面](电影推荐前端演示_20261014/docs/ui-language-20261030.md)
- [手动记忆与文字预览](电影推荐前端演示_20261014/docs/manual-memory-input-20261031.md) · [个人观影管理](电影推荐前端演示_20261014/docs/personal-viewing-20261031.md)
- [在线影片搜索](电影推荐前端演示_20261014/docs/web-search-20261101.md) · [推荐反馈](电影推荐前端演示_20261014/docs/recommendation-feedback-20261031.md)
- [推荐约束](电影推荐前端演示_20261014/docs/recommendation-constraints-20261031.md) · [五项优化与验证](电影推荐前端演示_20261014/docs/five-part-optimization-20261031.md)
- [失败请求恢复](电影推荐前端演示_20261014/docs/failed-request-recovery-20261030.md) · [后端 HTTP 接口](docs/strategy_recommendation/HTTP_API_v1.0.md)

历史文档中的同级“远端分支”路径描述原开发机布局。从 GitHub 克隆 main 时，安装和启动以本 README 的仓库内路径为准。
