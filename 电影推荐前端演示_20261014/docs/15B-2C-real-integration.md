# 15B-2C 真实 HTTP 与浏览器联调记录

验收日期：2026-10-28。结论：**本记录范围内的真实 Mock 联调通过，27项真实检查最终无失败项。**
未将本轮未自然触发的部分成功、413、500/503等内部故障记为真实通过，详见第5节。

## 1. 版本、服务与隔离

- ⑤：`frontend-backend4-dual-mode`，基于 `028d56a78e8515032dc4be0063745a0cdb7d4b08` 加本轮头像修复；最终提交SHA见交付答复。
- ④：`feat/strategy-recommendation`，最新拉取 `00fed3951abf1d9ff71a181b695994a3a9e38800`，包含交接文档所列 `d8d6ad5` 及隔离启动器。此前源码缺失的阻碍已解决。
- ⑤实际页面：`http://127.0.0.1:8765`；④实际API：`http://127.0.0.1:8000`，Health返回 `{"status":"ok","dependency_mode":"mock"}`。
- ⑤使用独立 `outputs/15B-2C_20261028/demo-integration.db`，未使用原有演示数据库。
- ④使用官方 `tools/run_mock_local.py`、单worker、127.0.0.1，以及独立 `outputs/15B-2C_20261028/backend4-mock/`。启用其 `--seed-demo-memories`，仅使用批准的两条合成genre记忆。
- ④工作区仅执行远端快进同步，无本轮源码改动，验收后Git状态干净。
- 原始电影数据库与联调用副本SHA256均保持 `c16ee024d811fc8701aa28276d31f3114a6bf9425ac3eeea47452e94d3c5217d`。
- 使用现有Python、FastAPI 0.141.1、Uvicorn 0.54.0、Node与Playwright/Edge，无新装生产依赖，无真实LLM调用。

## 2. 结果与证据

| 范围 | 结果 | 证据 |
|---|---:|---|
| 8765真实HTTP、真实页面与demo业务 | **12/12通过** | [前端真实结果](15B-2C-frontend-results.json) |
| 8000真实HTTP及8765→8000浏览器业务 | **15/15通过** | [后端真实结果](15B-2C-backend4-results.json) |
| 浏览器JavaScript错误 | **0** | 两份真实结果均记录空错误列表 |
| 原demo回归 | **61/61通过** | 三份原检查脚本及更新的prototype报告 |
| 单元/契约 | **103/103通过** | scripts/test_backend4.cjs |
| 浏览器请求替身回归 | **24/24通过** | scripts/test_backend4_ui.cjs，新增实际保存头像的断言 |

真实检查脚本为 `scripts/check_live_frontend.cjs`、`scripts/check_live_backend4.cjs`。前者不拦截或替代HTTP响应；后者的常规业务不拦截，只有第4节明确标记的一次丢回执注入。
测试替身回归与真实结果单独列出，不累计为真实HTTP通过项。

截图和完整运行数据保存在本机 `D:/课程作业/agent memory/outputs/15B-2C_20261028/`：
`demo-live.png`、`backend4-real-chat.png`、`backend4-real-memory.png`及各原始JSON。
最初8000未启动时的记录保留为 `frontend-before-backend-start.json`；该阻碍已在拉取并启动00fed39后解除，最终报告不再有blocked项。

## 3. 已验证的真实业务

### 8765 前端及demo

1. 实际提供的HTML、API适配层、backend4控制器和头像模块与当前分支文件逐字节一致。
2. demo Health、会话创建、对话推荐、同request_id重复请求返回原结果、历史读取。
3. demo记忆停用/恢复、跨用户归属拒绝；文字提取仅预览不写入，明确保存才写入。
4. demo删除测试记忆与测试会话，保留其他已保存记忆。
5. 浏览器真实对话、片库、海报加载、想看操作和观影清单。
6. demo头像保存、动效偏好；backend4用户与模式隔离、头像保存；切回demo恢复其头像及动效。
7. 375/812宽度布局，无横向溢出；最终浏览器无JavaScript错误。
8. 在8000尚未启动时，另行实际验证了backend4显示模式未知并禁用写操作；未伪造可用服务。

### 8000 HTTP与跨端浏览器

1. Health=mock；精确允许Origin `http://127.0.0.1:8765`，POST预检成功；`http://localhost:8765`不返回允许Origin。
2. 创建Session首次201、原创建ID重提200；直接六字段Session，详情与列表读取正确；使用后端实际分配的正整数sid。
3. 同一真实会话分别发送no/all/selective；响应策略一致、卡片有序且为六字段，No的used_memory_ids为空。
4. completed聊天使用同一原body/request_id重提，响应完全一致；修改策略沿用原ID实际返回409 request_conflict。
5. 历史为14字段，text和顶层recommendations正确，无request_id；五项执行状态全部null；last_n=1返回一轮两条消息。
6. 真实400：字符串/bool身份、未知字段、重复Query；真实404：跨用户会话访问。保留精确code。
7. 结束200、五字段changes、重复结束changes=[]；结束后可读原历史，新聊天实际返回409 session_ended。
8. 新会话由独立request_id创建；浏览器按旧会话结束→新建的顺序切换，当前轮、消息、卡片和理由正常展示。
9. 原始18字段Memory；四字段PATCH；八字段Log；相同值PATCH的change=null。
10. 浏览器编辑记忆及软删除，deleted列表可查看；删除前后原历史与卡片完全一致；重复DELETE返回deleted且change=null。
11. backend4头像保存；结束后刷新/恢复仍只读；切换数值用户后无旧sid/回执串用；切回demo保留其入口。

上述流程实际覆盖冻结协议全部10个路由；不是仅检查端口或Health。

## 4. 回执丢失故障注入

为验证“后端已完成，前端未确认”的幂等场景，Playwright将一次浏览器聊天POST转发到真实8000，读取真实200响应后，对浏览器终止该响应交付。
没有构造成功响应或替代后端，也没有改④生产代码。这是**明确的丢回执故障注入，不是自然断网实测**。

实测：
- 页面保留原payload、request_id和selective策略，显示未知请求。
- 切换策略为no并刷新后，pending仍是原selective请求。
- 点击历史核对只GET，后端历史已有消息也不清除pending，不自动POST。
- 用户在核对弹窗确认后，发送的请求与原body完全相同。
- 后端返回持久化的同一原响应，前端保存回执并清除对应pending；消息总数仍为4轮8条，没有重复消息。

本次证据request_id与实际sid保存在后端真实结果JSON中，仅对应隔离测试数据库。

## 5. 边界与尚未真实触发的情况

- 本轮没有自然触发partial_success、413 response_too_large、500内部错误、503登记未知或服务不可用业务响应。相关前端行为仍由103项契约及24项替身回归覆盖，不写作真实HTTP通过。
- 交接文档中未确认自然可达性的内部code仍不作推断，未为触发它们改动④生产代码或冻结协议。
- 真实LLM、联网搜片、认证、多worker、跨设备pending同步和跨标签页事务锁不在本轮范围。
- real模式未启用，Mock空抽取不会自动产生真实偏好；Memory仅来自官方启动器合成fixture。
- 记忆编辑和软删除测试会改变独立测试库。fixture用户15002当前保留一条active记忆和一条deleted记忆；重新完整运行后端验收应使用新的隔离目录重新启动/seed，避免把fixture耗尽误报为业务错误。

## 6. 本轮发现和修复

真实浏览器发现：backend4保存头像后调用demo专属toast，产生 `toast is not a function`。
现为头像模块注入对应模式的通知回调；demo继续使用自己的toast，backend4使用自身状态提示。实际保存、刷新隔离及24项浏览器回归均已验证。

本轮业务代码只修改 `frontend/orbit-avatars.js` 与 `frontend/backend4-ui.js`。
新增两份真实检查脚本、两份真实JSON和本记录；更新浏览器回归及原demo结果报告。
初次前端真实脚本将切回demo后的观影清单误当作聊天页，已修正测试等待与显式导航，未改变原页面恢复行为；最终无失败项。

## 7. 手动体验及复现

本次验收结束时两个服务仍运行。打开 `http://127.0.0.1:8765`，顶栏选择backend4，用户ID输入15002。
可查看历史、创建新会话并切换三策略；在记忆页选择active/deleted查看测试fixture当前状态。

首次完整复现时，先用④官方启动器创建**新的、尚不存在**的绝对work-dir并添加 `--seed-demo-memories`，movie-source指向批准的v3.3数据库，端口8000，frontend-origin为8765；⑤设置DATABASE_PATH为独立demo数据库再启动8765。
启动器不覆盖已有目录，源片库仅复制使用。

随后在本项目目录执行：

```powershell
$env:NODE_PATH='C:/Users/123/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
$env:BROWSER_CHANNEL='msedge'
$env:LIVE_REPORT_DIR='D:/课程作业/agent memory/outputs/15B-2C_20261028'
$env:LIVE_DEMO_ALLOW_WRITES='1'
node scripts/check_live_frontend.cjs
$env:LIVE_BACKEND4_ALLOW_WRITES='1'
node scripts/check_live_backend4.cjs
```

环境开关仅用于明确这些脚本会修改隔离测试数据库，不应将它们指向真实用户数据。
服务应停止时，向各自启动终端发送Ctrl+C；本次后端启动器会保留数据库与events.jsonl便于核查，不清空证据。
