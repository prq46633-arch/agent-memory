# 15B-2B 双模式适配交付与联调说明

日期：2026-10-28。开发基线：`db516a4efe53003f06511c43099b6c3ceac9b6a9`。
开发分支：`frontend-backend4-dual-mode`，位于⑤现有 `agent-memory` 工作区。未修改④工作区或生产代码。
交付 commit 由最终答复及 `git log -1` 提供。

## 协议核实边界（联调前必读）

用户任务正文作为本轮 HTTP 路径、聊天 DTO、历史字段和功能边界依据。
另外已只读检查 GitHub `prq46633-arch/agent-memory` 全部 8 个远端分支，以及 PR 1–5 的 head 引用。
④分支仍为 `941246c9b9663bf7e46c032c249a17724a427278`，包含 `http_dto.py`，但无 HTTP 路由、Mock 服务或标注冻结 v1.0 的 HTTP 文档。
`feat/turn-requests` 已更新到 `319ab0f`，也未包含该文档。上述搜索不涵盖 GitHub Issue/PR 评论、附件或其他仓库。

因此，以下响应结构属于**待④确认的适配假设，不代表修改或核实了冻结协议**：

- 创建/读取会话：`{session: {session_id, status, ended_at, ...}}` 或直接会话对象。
- 列表：`{sessions: [...]}`、`{messages: [...]}`、`{memories: [...]}`，同时接受直接数组。
- 结束会话 body：`{user_id}`。结束后再 GET 详情，只有 `status === "ended"` 或非空 `ended_at` 才创建新会话。
- 错误：读取 `{code,message}`、`{error:{code,message}}` 或 `{detail:{code,message}}`，兼容 demo 的字符串 detail。
- 根据历史核对 pending 需要 assistant 记录带原 `request_id` 和明确 terminal status；缺失时保留 pending，不根据文字相似度判断成功。

测试替身严格匹配任务正文已给出的路径、参数和聊天字段，但上述未提供部分使用了显式假设；**不能称为完整冻结协议验证，更不是真实④ HTTP 联调通过**。

## 实际修改文件

以下路径均相对于 `电影推荐前端演示_20261014/`：

| 文件 | 变更 |
|---|---|
| frontend/api-client.js | demo 共用传输；backend4 HTTP 方法、错误对象、输入校验、持久化请求日志 |
| frontend/backend4-ui.js | backend4 独立会话、聊天、历史、记忆控制器 |
| frontend/mode-loader.js | 按模式只加载一个控制器；模式切换重新载入文档 |
| frontend/storage-migration.js | 旧 demo 用户、会话、头像、动效偏好单次复制到 demo 命名空间 |
| frontend/app.js | 原 demo 请求转入适配层；demo localStorage 分区 |
| frontend/index.html | 模式选择器及加载顺序 |
| frontend/style.css | backend4 表单、状态、卡片和移动端样式 |
| frontend/orbit-avatars.js | 头像存储按模式和用户隔离 |
| frontend/orbit-motion.js | 动效偏好按模式隔离 |
| scripts/test_backend4.cjs | 适配层单元/契约测试 |
| scripts/test_backend4_ui.cjs | 浏览器拦截请求的替身流程测试 |
| docs/prototype-check-results.json | 重新执行原演示检查后的结果 |
| docs/15B-2B-dual-mode.md | 本交付说明 |

## 双模式与策略

默认 demo，保留原 FastAPI 接口、推荐、会话管理、文字提取、片库、观影清单、海报及动效。
顶栏切换 backend4 后输入正整数用户 ID；无默认 15002，也不把 demo/guest 转换为数字。
选择 No Memory / All Memory / Selective Memory 会持久化该用户的当前选择；每个新聊天请求分别发送 `no / all / selective`，同一 session 可以切换。

为减少原演示代码回归，backend4 的领域数据和事件处理独立于 app.js。切换模式或用户重新加载文档；旧请求可能继续在服务端执行，但不能修改新文档，且原用户 pending 仍在原命名空间。
会话操作执行期间禁用会话选择，读取历史另带 epoch 检查。结束会话保留历史，不提供物理删除按钮。
“恢复 / 查看会话”表示重新选择会话并加载历史；已结束会话只读，未擅自新增 reopen 接口。

## API 映射和校验

backend4 固定 origin 为 `http://127.0.0.1:8000`；demo 为当前 origin。

| 操作 | HTTP |
|---|---|
| 聊天 | POST /api/v1/chat；user_id、session_id、request_id、strategy、message |
| 创建 | POST /api/v1/sessions；user_id、独立 request_id |
| 列表 | GET /api/v1/sessions?user_id=… |
| 详情 | GET /api/v1/sessions/{sid}?user_id=… |
| 结束 | POST /api/v1/sessions/{sid}/end；user_id；随后读取详情核实 |
| 历史 | GET /api/v1/sessions/{sid}/messages?user_id=… |
| 记忆 | GET /api/v1/users/{uid}/memories |
| 编辑 | PATCH /api/v1/memories/{mid}；user_id、fields、reason |
| 软删除 | DELETE /api/v1/memories/{mid}?user_id=… |

ID 必须为 JS 安全范围内正整数；数字输入只接受十进制正整数字符串，拒绝空、guest、demo、小数、指数写法和溢出值。
记忆 fields 白名单：sentiment=`like/dislike/want/neutral`、seen=`yes/no/unknown`、layer=`short/long/event`、confidence 为有限数字且在 [0,1]。
只允许编辑 active 记忆；movie 类型不能改成 event 以外的层。重复记忆等依赖数据库的约束由后端裁决，保留其错误码，不自动合并。

聊天响应保留任务要求的全部执行字段，并提供可展开状态明细。推荐仅展示实际返回的 movie_id/title/year/genres/reason/used_memory_ids，不复用 demo 虚构片库、海报或时长。
历史正文使用 text，推荐读取消息顶层 recommendations，null 状态显示“未知”。旧卡片缺少 title 时仅显示实际 movie_id（或“影片信息未提供”）。

ApiError 保留 status/code/message。400 提示检查参数，404 提示资源/归属，413 提示内容大小，500/503 提示核对写入状态，网络/超时明确标记未知结果。
409 按 request_conflict、request_in_progress、request_needs_recovery、request_failed、duplicate_memory 等实际 code 给出不同提示；未知 code 原样显示，不猜测为重复成功。

## Pending 和幂等

- demo 使用 `yingji:demo:*`；backend4 业务状态使用 `yingji:backend4:{uid}:*`。模式选择键仅保存运行模式。
- 聊天 pending 键为 `chat:{sid}`，保存完整原请求体（含策略与 UUID）。创建 pending 键为 `create`，结束待核对键为 `end:{sid}`。
- 持久化成功才开始请求。网络失败、超时、500/503 或不一致响应均保留原请求；刷新后重新显示。
- 同会话存在 pending 时禁用新聊天，不因编辑文字或切换策略产生新的 request_id。
- “核对历史与状态”仅 GET；没有找到结果不能证明没执行。仅精确 request_id 且 assistant 状态明确时清除对应 pending。
- 用户点击“按原 request_id 重试”只发送保存的原 body；不自动重试，不自动替换策略。
- 成功、partial_success、明确 failed 响应先保存结果再清除匹配 pending。partial_success 的返回结果单独持久化，assistant 未写入历史时仍可在刷新后查看，不重跑整轮。
- 新建会话先结束旧会话并读取详情确认，再生成创建 UUID；创建结果未知时保留创建 body。刷新后重复创建沿用该 UUID，不再结束已确认结束的旧会话。
- 不提供通用“清空未知 pending 后重发”操作，避免重复执行。无法核对的请求需④提供实际恢复结论。

## 测试与复现

在项目目录执行：

```text
python scripts/check_prototype.py
python scripts/check_frontend_update.py
python scripts/check_session_deletion.py
node --test scripts/test_backend4.cjs
node scripts/test_backend4_ui.cjs
```

浏览器脚本需要 Playwright；可通过 NODE_PATH 指向已安装包，并用 BROWSER_CHANNEL=msedge 选择已安装 Edge。未设置时使用 Playwright Chromium。
本机使用已有 Python 环境和 bundled Playwright，未安装新依赖。

| 检查 | 结果 |
|---|---|
| 原 demo API | 15/15 |
| 原 demo engine | 10/10 |
| 原前端功能更新 | 16/16 |
| 原会话删除 | 20/20 |
| 原检查合计 | **61/61** |
| 新适配层单元/契约 | **41/41** |
| 浏览器请求替身流程 | **通过** |
| 真实④ HTTP / CORS / 数据库 | **未执行** |

浏览器覆盖三策略同会话发送、实际返回 session_id、网络未知结果、刷新恢复、策略变更后原 body 重试、部分成功未写入 assistant 历史仍保留、旧历史 null 状态、缺字段卡片、记忆编辑/软删除、结束失败不创建、创建响应丢失沿用 ID、结束会话只读、用户隔离、延迟聊天响应时切回 demo、demo 片库/海报/观影清单/头像入口、375/812/1440 宽度、减少动态效果。

初次浏览器执行缺少 Playwright Chromium，改用已安装 Edge 后完成。减少动态效果检查最初未等待媒体事件，修正测试等待后通过；另修正新增模式选择器导致的 demo 平板顶栏溢出，并补充双模式窄屏断言；最终无失败项。上述浏览器测试全部通过请求拦截提供数据，未访问真实④服务。

## 已知限制、④协助及 15B-2C 条件

1. 需要④提供冻结 v1.0 文档或具体 GitHub 文件/PR/Issue 链接，核实前述包裹结构、结束请求和错误码；不能仅凭本测试替身认定完全符合冻结协议。
2. 需要④提供 Mock 启动命令、可用测试 user_id、从 8765 origin 访问 8000 的 CORS 配置及实际历史 request_id/执行状态字段。请求替身没有验证 CORS。
3. 无 reopen 路由，因此恢复已结束会话仅为查看历史；如“恢复”另有含义需按冻结协议确认，未自创接口。
4. backend4 不支持的七类能力已禁用/明示；Mock 不承诺真实 LLM 或联网搜片。
5. Pending 依赖本浏览器 localStorage，不跨设备同步；用户手动清空站点存储会丢失本地核对信息。多标签页同时发起新请求不提供跨标签事务锁。
6. 运行中若 8765 服务仍指向工作区外的旧演示副本，需要在15B-2C切换为本分支目录启动，不能以旧页面判断本提交。

**结论：前端代码与替身测试已可供15B-2C准备；尚不具备无条件宣称“冻结协议完全适配/真实联调通过”的依据。补齐协议定位和 Mock 环境后，再统一进行真实 HTTP 与浏览器联调。**
