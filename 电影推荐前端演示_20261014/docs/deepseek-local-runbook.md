# DeepSeek 本地接入与评估

本步骤用于⑤本地联调，不改④工作区源码，也不改冻结的 HTTP v1.0。Mock 保持8000；真实依赖单独使用8002及独立数据库。页面仍为 http://127.0.0.1:8765。

2026-10-29已修复本机凭据的额外字符，DeepSeek实际返回200；在线小样本6/6、实际浏览器9/9通过，初次401和失败原请求保留于 [在线接入记录](deepseek-online-report-20261029.md)。Health 的 real 只表示配置，不能单独作为模型可用性证据；本轮可用性另由真实调用验证。

## 1. 环境与固定源码

在 `电影推荐前端演示_20261014` 目录操作。使用 Python 3.12.14 x64；本轮环境记录在 `docs/real-environment.json`，不同版本应先单独核验，不能修改清单后直接视为已通过。

```powershell
py -3.12 -m venv .venv-real
.\.venv-real\Scripts\python.exe -m pip install -r requirements-real-local.txt

$backendSource='D:/课程作业/agent memory/远端分支/feat-strategy-recommendation'
.\.venv-real\Scripts\python.exe -B scripts/stage_backend4.py --source-root $backendSource --output local-real/backend-runtime
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --preflight-only
```

已有本轮 `.venv-real`、`local-real/backend-runtime` 时，直接执行预检，无需重复创建或安装。导出器拒绝覆盖目录，固定取④ Git 提交 `00fed3951abf1d9ff71a181b695994a3a9e38800` 的原始 blob，保留文件哈希清单。这样避免 Windows CRLF 检出导致批准的抽取器源码哈希不匹配；不会放宽校验或改动④检出文件。

抽取器与现有推荐调用使用④已经绑定的 `FixedSourceProvider`、`RealModelLoaders`、`SafeTransportFactory`。固定 `deepseek-chat`、temperature=0、max_tokens=8192、单次读/连接超时120秒，沿用生产者最多3次尝试；⑤不增加整轮重试或失败转Mock。当前 profile 为：

`real-config-v2-0e253de817154f13aa12404a37eb07481658a2dae31c14148e94c11b4a8dcf9d`

## 2. 本机密钥与启动

可设置启动终端中的 `DEEPSEEK_API_KEY`，或把值填入本机 `local-real/.env` 中的 `DEEPSEEK_API_KEY=`。已创建空模板；该目录已忽略，不提交，不通过页面或 localStorage 传递密钥，也无需发到聊天中。

赋值只保留密钥本体，不附加姓名、日期或“API密钥”等说明。非空并不表示认证有效，本轮曾因额外字符返回401，修正后实际返回200。

如果使用 Windows 用户环境变量，新开的终端才会继承；已运行的服务不会自动更新环境。

```powershell
$backendSource='D:/课程作业/agent memory/远端分支/feat-strategy-recommendation'
.\.venv-real\Scripts\python.exe -I -B scripts/run_backend4_real.py --backend-root local-real/backend-runtime --env-file local-real/.env --work-dir local-real/deepseek-run --movie-source "$backendSource/data/movie_matching/redial_v33.db" --port 8002
```

初次 work-dir 必须不存在。启动器先验证批准源码、6项传输依赖版本及 Python，再读取明确凭据，再校验并复制片库。缺凭据返回 `credential_missing`，不创建真实运行库。仅绑定127.0.0.1、单worker、精确允许8765 Origin。

同一运行库重启时，在相同命令后加 `--resume`。只有预检清单与片库副本哈希匹配才会复用，不覆盖 `memories.db`。不同profile/环境的历史库不自动迁移。本轮已在修正凭据后实际恢复8002，原失败账本和数据库保留，后续真实调用成功。

## 3. 页面连接

1. 顶栏选择“backend4 后端”。
2. 打开“连接设置”，填写 `http://127.0.0.1:8002`，切换连接。
3. 输入新的正整数测试用户ID，刷新并确认提示为真实依赖模式。
4. 新建会话，按轮切换 No / All / Selective。抽取与推荐在服务端执行，结果在记忆页及推荐卡片中核对。

8000与8002按地址分别保存用户、会话、草稿、pending和头像，避免Mock状态混入真实运行。服务端不提供认证，数值ID仅用于本地测试。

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

前端普通读取超时20秒；真实聊天默认等待15分钟，覆盖现有抽取和推荐的内部尝试。超时不代表后端停止。先查看历史、导出核对材料；只能由用户明确按原ID和原body提交一次，且冲突、处理中、需恢复等错误不开放重提。

v1.0没有公开请求状态/人工恢复接口。出现 `registration_unknown`、`request_needs_recovery` 等情况，需要④根据导出材料核查；⑤不推断内部状态，不改协议。完整边界与测试结果见 [本轮报告](unified-runtime-report-20261029.md)。
