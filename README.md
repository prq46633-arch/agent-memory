# 映迹 · 有记忆的电影助手

`main` 集成当前系统的前端、记忆抽取、电影匹配、存储与推荐后端，以及启动入口、测试和说明。截至 2026-10-31，包含中英文界面、自然对话、推荐数量与同会话换片约束、用户主体隔离、会话隐藏与恢复、失败请求归档、真实模型启动检查，以及个人观影管理（想看、已看、评价、观影日期、重看和撤销）。观影页面采用与“我的记忆”一致的太空主题排版，插画动效接入统一开关。最新页面固定连接真实后端 8002，并新增手动录入记忆和文字抽取预览、勾选保存。

本轮新增推荐约束校验与可撤销反馈、请求执行阶段查询、记忆原文证据和纠正、候选排序与多人覆盖、推荐理由事实核验；固定合成基线与相关回归脚本随项目提供。

2026-11-01 更新：回复语言跟随本轮输入或明确指定的语言，避免沿用历史聊天语言；默认启用免密钥在线影片检索，卡片与历史保留网页来源，搜索不可用时明确说明本地片库回退。

## 目录

| 位置 | 内容 |
|---|---|
| `电影推荐前端演示_20261014/frontend/` | 当前太空主题网页，固定连接真实后端 8002 |
| `电影推荐前端演示_20261014/app/` | 页面与静态资源服务；旧演示模块作为历史代码保留 |
| `电影推荐前端演示_20261014/scripts/` | 真实后端启动器、本地对话与推荐扩展、验证脚本 |
| `src/memory_extractor/` | 模型记忆抽取 |
| `src/storage_memory/` | SQLite 记忆、会话和请求账本 |
| `src/strategy_recommendation/` | 推荐流程、三种记忆策略、Mock / Real HTTP 接口 |
| `movie_matcher.py`、`data/movie_matching/redial_v33.db` | 电影匹配与项目固定片库 |
| `tests/`、`docs/` | 后端测试、接口及模块说明 |

片库是已有后端分支的项目数据。个人聊天、记忆数据库、`.env`、密钥、虚拟环境、缓存和本机运行材料不上传。

## 启动网页

Windows、Python 3.12，在克隆后的仓库根目录执行：

```powershell
cd "电影推荐前端演示_20261014"
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。8765 仅提供页面与静态文件；业务功能固定连接下方的真实后端 8002。当前入口不再创建演示数据库，也不在真实服务不可用时回退模拟数据。

## 启动 DeepSeek 真实后端

仍在前端演示目录执行；保留 Git 历史，以便导出经过校验的固定后端版本：

```powershell
py -3.12 -m venv .venv-real
.\.venv-real\Scripts\python.exe -m pip install -r requirements-real-local.txt
.\.venv-real\Scripts\python.exe -B scripts/stage_backend4.py --source-root .. --output local-real/backend-runtime
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --preflight-only
```

仅首次准备环境时创建和导出；已有目录不要覆盖。将自己的 `DEEPSEEK_API_KEY` 配置在启动终端环境变量，或本机 `local-real/.env`，随后从正常联网的 Windows 终端运行：

```powershell
.\start-real.cmd
```

启动器校验固定源码、依赖、片库及一次实际模型连接，通过后监听 `127.0.0.1:8002`；已有运行目录自动使用 `--resume`。运行中的服务无需重复启动。

网页固定连接 `http://127.0.0.1:8002`，输入正整数用户 ID 后可读取原历史、记忆和观影记录。No / All / Selective 仍为每轮的记忆策略；“我的记忆”支持手动录入及文字抽取预览，核对后勾选保存。用户 ID 用于本机数据隔离，没有登录认证。

## 历史 Mock 开发工具

在仓库根目录，用已安装依赖的解释器运行下列命令。`--work-dir` 必须是不存在的绝对目录，并位于仓库及虚拟环境之外；请自行填写两个绝对路径。

```powershell
.\电影推荐前端演示_20261014\.venv-real\Scripts\python.exe -I -B tools/run_mock_local.py --work-dir "D:/agent-memory-mock-run" --movie-source "D:/agent-memory/data/movie_matching/redial_v33.db" --port 8000 --frontend-origin http://127.0.0.1:8765 --seed-demo-memories
```

该工具保留用于历史后端开发和测试，不执行真实模型抽取；当前网页入口固定连接真实服务 8002，不提供 Mock 地址切换。隔离启动器仅接受新运行目录，不删除旧目录或覆盖已有记录。

## 说明与验证

- [前端功能与操作](电影推荐前端演示_20261014/README.md)
- [从 main 安装与原有多目录环境的路径区别](电影推荐前端演示_20261014/docs/main-integration-20261030.md)
- [真实模型运行与评估](电影推荐前端演示_20261014/docs/deepseek-local-runbook.md)
- [推荐规则与重看约束](电影推荐前端演示_20261014/docs/recommendation-constraints-20261031.md)
- [推荐反馈闭环](电影推荐前端演示_20261014/docs/recommendation-feedback-20261031.md)
- [五项优化实现与验证](电影推荐前端演示_20261014/docs/five-part-optimization-20261031.md)
- [回复语言修复](电影推荐前端演示_20261014/docs/reply-language-20261031.md)
- [在线影片搜索与网页来源](电影推荐前端演示_20261014/docs/web-search-20261101.md)
- [真实后端单入口](电影推荐前端演示_20261014/docs/real-only-20261031.md)
- [手动录入与文字抽取预览](电影推荐前端演示_20261014/docs/manual-memory-input-20261031.md)
- [个人观影管理与页面更新](电影推荐前端演示_20261014/docs/personal-viewing-20261031.md)
- [中英文界面](电影推荐前端演示_20261014/docs/ui-language-20261030.md)
- [自然对话](电影推荐前端演示_20261014/docs/natural-dialogue-20261030.md)
- [人工功能测试方案](电影推荐前端演示_20261014/docs/人工前端功能实现测试方案_20261030.md)
- [后端 HTTP 接口](docs/strategy_recommendation/HTTP_API_v1.0.md)

历史文档中的同级“远端分支”路径描述的是原开发机布局；从 GitHub 克隆 `main` 时，使用本 README 的仓库内路径。历史检查和小样本模型结果仅表示对应记录的验证范围，不代表正式推荐效果评测。
