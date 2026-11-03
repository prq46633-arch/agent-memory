# DeepSeek 本地接入与评估

更新日期：2026-11-03。本说明适用于从 main 完整克隆后的真实后端。页面为 `http://127.0.0.1:8765`，真实后端为 `http://127.0.0.1:8002`，使用自己的独立数据库。

首次安装请按[仓库根 README](../../README.md#首次安装)完成 Git 克隆、CPython 3.12.14 x64 环境、依赖安装、后端导出和密钥文件创建。根 README 是统一安装入口；以下补充手动启动、联网检查和可选评估，不需要原开发机的“远端分支”目录。

2026-10-30 自然对话：Real 增加模型意图判断和独立自然回复，普通聊天不再自动推荐。新增有限会话上下文、中文观看证据兼容及失败降级；细节和验证材料见[自然对话说明](natural-dialogue-20261030.md)。

2026-10-30 推荐优化：Real 启动器增加独立本地策略层，处理同会话换片排除及明确数量；固定④/①②③导出源码和原账本不修改。具体行为、No 的边界、旧回执兼容与验收见[换片与数量约束](recommendation-policy-20261030.md)。启动输出额外记录策略版本与源码哈希。

2026-10-29已修复本机凭据的额外字符，DeepSeek实际返回200；在线小样本6/6、实际浏览器9/9通过，初次401和失败原请求保留于 [在线接入记录](deepseek-online-report-20261029.md)。Health 的 real 只表示配置，不能单独作为模型可用性证据；本轮可用性另由真实调用验证。

## 1. 环境与固定源码

在克隆仓库的 `电影推荐前端演示_20261014` 目录操作。必须使用 CPython 3.12.14、64 位；环境记录在 `docs/real-environment.json`。其他 Python 版本不能直接替代，也不能通过修改期望值绕过预检。该补丁版本没有 Python.org Windows 安装器，根 README 提供了 uv 获取精确版本的方法。

完成根 README 的环境创建后，首次导出与预检使用仓库内路径：

```powershell
.\.venv-real\Scripts\python.exe -B scripts/stage_backend4.py --source-root .. --output local-real/backend-runtime
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --preflight-only
```

已有 `.venv-real`、`local-real/backend-runtime` 时，跳过重复导出，直接执行预检。导出器拒绝覆盖目录，固定取 Git 提交 `00fed3951abf1d9ff71a181b695994a3a9e38800` 的原始 blob，共 46 个源码文件，并保留哈希清单。完整 Git 历史是导出前提；Download ZIP 或浅克隆不能替代。该流程避免 Windows CRLF 检出改变批准源码的字节。

抽取器与现有推荐调用使用④已经绑定的 `FixedSourceProvider`、`RealModelLoaders`、`SafeTransportFactory`。固定 `deepseek-chat`、temperature=0、max_tokens=8192、单次读/连接超时120秒，沿用生产者最多3次尝试；⑤不增加整轮重试或失败转Mock。当前 profile 为：

`real-config-v2-0e253de817154f13aa12404a37eb07481658a2dae31c14148e94c11b4a8dcf9d`

## 2. 本机密钥与启动

2026-10-30 起，正常启动默认增加权限/端口检查和一次真实模型连接探测；检查通过才打开业务数据库并开始服务。受限 Windows 运行环境会在读取密钥前被拦截。`--preflight-only` 仍是纯静态检查，不读凭据、不联网。

本机环境已准备好时，可从普通 Windows 终端运行或双击 [start-real.cmd](../start-real.cmd)。脚本在运行目录已存在时自动使用 `--resume`，保留旧用户与会话。已有 8002 服务运行时继续使用，不重复启动。

首次使用需要自行创建 `local-real/.env`；仓库只提供 `.env.example`，不会提供真实密钥。在完成后端导出之后执行：

```powershell
if (-not (Test-Path -LiteralPath 'local-real/.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination 'local-real/.env'
}
notepad local-real/.env
```

填写 `DEEPSEEK_API_KEY=` 后保存，文件名必须是 `.env` 而不是 `.env.txt`。该目录已忽略，不提交，不通过页面或 localStorage 传递密钥。也可以使用启动终端的环境变量；环境变量优先于文件。`MOVIE_WEB_SEARCH=duckduckgo` 启用默认免密钥搜索，`off` 停用搜索。

赋值只保留密钥本体，不附加姓名、日期或“API密钥”等说明。非空并不表示认证有效，本轮曾因额外字符返回401，修正后实际返回200。

如果使用 Windows 用户环境变量，新开的终端才会继承；已运行的服务不会自动更新环境。编辑文件后仍认证失败时，还应检查终端中是否有旧环境变量覆盖文件。

日常使用 `start-real.cmd` 即可。需要手动启动时，首次运行使用仓库内片库：

```powershell
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --env-file local-real/.env --work-dir local-real/deepseek-run --movie-source ../data/movie_matching/redial_v33.db --port 8002
```

初次 work-dir 必须不存在。启动器先验证批准源码、6项传输依赖版本及 Python，再读取明确凭据，再校验并复制片库。缺凭据返回 `credential_missing`，不创建真实运行库。仅绑定127.0.0.1、单worker、精确允许8765 Origin。

同一运行库重启时，在相同命令后加 `--resume`。只有预检清单与片库副本哈希匹配才会复用，不覆盖 `memories.db`。不同profile/环境的历史库不自动迁移。本轮已在修正凭据后实际恢复8002，原失败账本和数据库保留，后续真实调用成功。

只检查环境、凭据与模型连接、暂不启动服务或打开业务数据库时，可在普通终端运行：

```powershell
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --env-file local-real/.env --check-only
```

检查会发一次独立的通用模型请求，使用原批准端点、安全传输和模型配置，不重放聊天，也不建立用户/会话。正常输出应包含 `model_connection_passed`。失败时先按具体 code 处理，不清空数据库、不重复提交旧聊天。完整错误表见 [启动防复发说明](startup-readiness-20261030.md)。

## 3. 页面连接

1. 等待后端终端出现 `model_connection_passed` 和 `starting`；也可读取 `http://127.0.0.1:8002/api/v1/health`，确认 `status=ok`、`dependency_mode=real`。
2. 在第二个普通 PowerShell 终端进入演示目录，执行 `start.cmd`，打开 `http://127.0.0.1:8765`。
3. 页面已固定连接真实后端 8002，不再提供旧模式或后端地址选择。输入正整数用户编号并连接该用户。
4. 明确新建会话，按轮选择 No / All / Selective。抽取与推荐在服务端执行，结果在记忆页及推荐卡片中核对。

保持两个终端运行，停止时按 `Ctrl+C`。新电脑默认没有旧会话和记忆，个人数据在自己的 `local-real/deepseek-run` 下保存。服务端不提供登录认证，数值 ID 仅用于本地测试；Linux 或公网服务器部署需要另行配置地址、进程管理和访问控制。

## 4. 在线小样本评估

真实服务启动后执行：

```powershell
$env:EVAL_ORIGIN='http://127.0.0.1:8002'
$env:EVAL_OUTPUT='local-real/deepseek-evaluation-01.json'
node scripts/evaluate_real.cjs
```

脚本必须读到 real Health，否则在写入前停止。默认两条明确偏好：长期喜欢科幻、长期排斥恐怖。每条分别用独立用户验证三策略，共6个用户；每个先通过真实聊天建立记忆，结束后新建会话，用相同中性请求评估历史记忆。正常路径为12轮真实聊天，另对6轮已成功结果各做一次原ID回执重放。

记录原始响应、抽取记忆、推荐、引用ID、端到端耗时及重放耗时。检查正确类型/对象/层级/值/态度、保存状态、候选非空、记忆引用完整性、No不使用记忆、All/Selective使用相关历史偏好，以及题材约束是否满足。No是对照，不按历史偏好约束判失败。

这只是联通性与两个偏好案例的检查，不能据此宣布某策略效果更好；尚未衡量真实偏好准确率、用户满意度、token成本或大规模统计显著性。推荐理由保留原文供人工核对。

每次 create/chat/end 都先原子保存完整意图和原ID再发HTTP；异常后保留 pending，停止后续写操作。partial_success 保留结果，不重放整轮。已有输出文件拒绝覆盖，应先核对原请求，不能为逃避未知状态直接用新用户重跑。评估文件包含聊天内容，只在本机保存。

## 5. 故障核对

前端普通读取超时20秒；真实聊天默认等待30分钟，为抽取、意图、推荐和自然回复的内部尝试留出预算。超时不代表后端停止。先查看历史、导出核对材料；只能由用户明确按原ID和原body提交一次，且冲突、处理中、需恢复等错误不开放重提。

v1.0没有公开请求状态/人工恢复接口。出现 `registration_unknown`、`request_needs_recovery` 等情况，需要④根据导出材料核查；⑤不推断内部状态，不改协议。完整边界与测试结果见 [本轮报告](unified-runtime-report-20261029.md)。
