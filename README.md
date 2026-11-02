# 映迹 · 有记忆的电影助手

映迹将电影对话、个人记忆、在线选片和观影记录放在同一个界面中。当前网页固定连接本机真实 DeepSeek 后端，支持中文与英文；前端无需 Node 构建。

更新日期：2026-11-01。`main` 包含前端、固定版本后端、项目片库、应用扩展、测试和启动说明。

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

环境：Windows、Git、Python 3.12，以及自己的 `DEEPSEEK_API_KEY`。请保留完整 Git 历史，固定后端导出需要其中的版本记录。

```powershell
git clone https://github.com/prq46633-arch/agent-memory.git
cd "agent-memory/电影推荐前端演示_20261014"
py -3.12 -m venv .venv-real
.\.venv-real\Scripts\python.exe -m pip install -r requirements-real-local.txt
.\.venv-real\Scripts\python.exe -B scripts/stage_backend4.py --source-root .. --output local-real/backend-runtime
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --preflight-only
```

以上环境创建与固定后端导出只需首次执行。已有 `local-real/backend-runtime` 或运行数据库时，保留原目录；导出器会拒绝覆盖已有目录。

在本机 `电影推荐前端演示_20261014/local-real/.env` 配置模型密钥，也可使用启动终端的环境变量。文件内容示例：

```dotenv
DEEPSEEK_API_KEY=your_deepseek_api_key
MOVIE_WEB_SEARCH=duckduckgo
```

替换示例密钥为自己的值。`.env` 已排除在版本管理之外。在线搜索无需额外 API 密钥；如需停用，可将 `MOVIE_WEB_SEARCH` 改为 `off` 后重启真实后端。

## 日常启动

两个终端都进入 `电影推荐前端演示_20261014` 目录。先在第一个终端启动真实后端：

```powershell
.\start-real.cmd
```

启动器检查固定源码、依赖、片库和一次实际模型连接，通过后监听 `127.0.0.1:8002`。已有运行目录自动使用 `--resume`；服务已正常运行时直接使用原服务。

再在第二个终端启动网页：

```powershell
.\start.cmd
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，输入正整数用户编号连接已有用户，或明确新建会话。返回同一编号可读取原会话、记忆与观影记录。数字编号是本机测试身份机制，没有登录认证。

| 服务 | 地址 | 用途 |
|---|---|---|
| 页面 | `http://127.0.0.1:8765` | 静态界面与本地资源 |
| 页面状态 | `http://127.0.0.1:8765/api/health` | 检查前端服务 |
| 真实后端状态 | `http://127.0.0.1:8002/api/v1/health` | 检查后端服务及依赖模式 |

当前网页固定连接 8002。旧 Demo / Mock 模式及地址切换步骤仅保留在历史开发材料中。搜索被限流、出现验证页或缺少可用证据时，系统明确说明本轮仅使用本地片库；真实后端不可用时禁用业务写入。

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
