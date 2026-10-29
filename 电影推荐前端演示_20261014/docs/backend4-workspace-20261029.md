# Backend4 可视化工作区

2026-10-29，前端分支 `frontend-unified-runtime`，基于 `343e19a`。本轮使用 ui-ux-pro-max 的表单、可访问性和状态展示指导，沿用项目 Orbit 设计系统与英文界面。

现有 v1.0 的10个HTTP接口均有对应页面操作；后端内部尚未开放HTTP的功能在 Available features 中说明边界。没有修改④源码、存储规则或冻结协议，没有通过页面直接访问④数据库。

## 页面操作

| 入口 | 实际功能 |
|---|---|
| Sessions | 查看、搜索、打开历史；创建会话；保留原有先结束旧会话再创建的流程 |
| Session details | 调用单会话查询，查看开始/活跃/结束时间及轮数，刷新详情与导出历史 |
| Activity & requests | 查看本浏览器确认的聊天、记忆编辑/删除、结束回执和未决请求，支持导出 |
| Available features | 列出可用操作及服务暂未开放能力，并跳转到对应入口 |
| Strategy guide | 解释No/All/Selective，可直接选择；明确No仍可保存当前输入中的新记忆 |
| My Memory筛选 | status、layer、about组合查询；按已取回记录进行文本搜索、排序和导出 |
| Details & references | 展示实际返回字段、原文、当前层级和置信度，以及已加载历史中的推荐引用 |
| Edit memory | 仅编辑sentiment、seen、layer、confidence；独立填写可选reason |
| Soft-delete | 支持active、expired、forgotten记录；可填删除原因；deleted不提供重复删除入口 |
| How memory evolves | 图示三层记忆、强化、升级及结束时的过期/衰减/遗忘规则；不伪造单条历史 |

聊天回执增加四步写入状态视图，依据实际write_status显示Confirmed、Unknown或Not attempted。部分成功及failed_steps保留，历史里的null执行状态仍为Unknown。

结束会话的五字段changes和记忆操作的八字段Log分开保存、展示；before/after用字段对照表展示。未发生变化时保留change=null，不伪造日志。

## API映射

| 操作 | 冻结接口 |
|---|---|
| Refresh status | GET `/api/v1/health` |
| 聊天与逐轮策略 | POST `/api/v1/chat` |
| 新建会话 | POST `/api/v1/sessions` |
| Sessions及初次加载 | GET `/api/v1/sessions?user_id=...` |
| Session details | GET `/api/v1/sessions/{sid}?user_id=...` |
| 结束会话 | POST `/api/v1/sessions/{sid}/end`，body含user_id |
| 历史、加载更早、完整导出 | GET `/api/v1/sessions/{sid}/messages?user_id=...`，窗口查询附last_n |
| 记忆筛选 | GET `/api/v1/users/{uid}/memories`，status及可选layer/about |
| 编辑记忆 | PATCH `/api/v1/memories/{mid}`，user_id、四字段fields、reason |
| 软删除 | DELETE `/api/v1/memories/{mid}?user_id=...&reason=...` |

筛选切换只重读记忆，不额外加载聊天或会话列表。搜索、排序、详情中的层级图、功能说明不生成写请求。查找历史引用时，仅统计已加载窗口；当前筛选不含该记忆时可通过status=all只读查询其详情。

## 状态与可访问性

- 筛选、搜索和排序设置按既有地址/用户命名空间保存；demo与backend4隔离保持不变。
- memory-activity保存最多60条已确认编辑/删除回执。聊天沿用既有回执上限，未决请求不裁剪。Activity每组最多展示20条，导出包含全部仍保留的本地回执。
- 筛选设置保存失败时提示并保留当前页操作；搜索重绘保留光标位置；未连接用户时提示先连接，不尝试导出无归属的活动。
- 本地回执明确标为浏览器记录，不等于后台完整日志或跨设备同步。配额不足时说明操作已确认而本地回执保存失败，不重发该操作。
- 记忆查询失败时展示错误，不把旧筛选结果冒充新结果。错误继续保留HTTP状态、code和message。
- 新增只读详情查询保留用户/会话上下文检查；原pending请求ID、策略、确认和部分成功逻辑沿用，不增加自动重试。
- 原生label/select/dialog/meter，44px操作目标；窄屏重排；Esc关闭后恢复键盘焦点；编辑表单保留可见提交操作；使用既有主题色及reduced-motion规则。

## 验证结果

| 检查 | 结果 | 说明 |
|---|---:|---|
| 原demo回归 | 61/61 | 临时数据库；片库、观影状态、提取、会话删除等 |
| 适配与评估脚本 | 125/125 | 现有117契约+8评估工具检查 |
| 原浏览器契约 | 31/31 | 严格HTTP替身；原幂等、隔离、异常、长历史等保留 |
| 新工作区浏览器契约 | 13/13 | 组合筛选、搜索、原因、非active删除、导出、引用、状态、配额、焦点和隔离 |
| 实际独立Mock HTTP/浏览器 | 8/8 | 8765→8003，官方④Mock、独立库，无响应替身 |
| 实际真实依赖页面只读 | 6/6 | 8765→8002，读取已有会话14及记忆2；没有新增模型调用 |

独立Mock实测完成：带reason的PATCH → 结束会话使short记忆过期 → 带reason的DELETE软删除expired记忆 → 验证原历史不变 → 刷新还原本地回执 → 使用实际新sid创建会话。分别验证了八字段Log和五字段changes，没有将两者混用。

新增契约测试的503、断线和配额错误为受控测试场景，未将其记作真实服务故障。最终上述用例失败0，实际浏览器JavaScript错误0。原页面加载修复的6项检查也通过，该修复属于本轮开始前已有改动。

原始结果和截图：本机 `D:/课程作业/agent memory/outputs/backend4_workspace_20261029/`，包含 `mock-live/results.json`、`real-readonly.json`、`browser-regression.txt`、`workspace-contract-tests.txt`、`unit-contract-tests.txt` 和demo三份输出。

## 实际Mock复现

先用④ `tools/run_mock_local.py` 启动全新的独立工作目录，端口8003，允许来源8765，使用批准的v3.3电影库，并指定 `--seed-demo-memories`。不要复用已有正式运行库。确认8765前端正在运行，再运行：

```powershell
$env:NODE_PATH='C:/Users/123/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
$env:BROWSER_CHANNEL='msedge'
$env:WORKSPACE_WRITE_TEST='isolated-mock'
$env:WORKSPACE_MOCK_ORIGIN='http://127.0.0.1:8003'
$env:WORKSPACE_LIVE_OUTPUT='D:/课程作业/agent memory/outputs/another-workspace-check'
node scripts/check_backend4_workspace_live.cjs
```

脚本检查mode=mock、种子会话未使用、两条active/long记忆和新输出目录后才写入。复现会修改该独立Mock库，不会调用DeepSeek。契约测试分别运行 `scripts/test_backend4_ui.cjs` 和 `scripts/test_backend4_workspace.cjs`。

## 仍受接口限制的部分

完整记忆/会话变化日志查询、请求最终状态与人工恢复、片库/海报/观影反馈、手动新增/文字预览保存、暂停恢复、task_id延续、重开或物理删除会话，目前没有对应HTTP入口。功能说明展示这些限制，未加入虚假可操作按钮。

现有历史仍采用last_n扩大窗口，页面最多显示200轮，完整导出不受该显示上限影响；尚无游标分页。真实模型抽取和推荐效果沿用此前在线评估结论，本轮没有重新开展效果实验。

本轮只提交工作区组件及相关测试/说明；开始前已有的index.html、mode-loader.js及test_mode_loader.cjs加载修复保留在工作区，不混入本次提交。

## 修改文件

- `frontend/backend4-ui.js`：控件事件、读取、原因表单、状态隔离和确认回执。
- `frontend/backend4-presentation.js`：筛选、详情、状态步骤、变化对照、活动和能力视图。
- `frontend/style.css`：Orbit组件、移动布局、焦点、置信度条和表单样式。
- `scripts/test_backend4_ui.cjs`：共享严格HTTP测试环境及新增筛选/多条记忆支持。
- `scripts/test_backend4_workspace.cjs`：新增13组工作区契约场景。
- `scripts/check_backend4_workspace_live.cjs`：独立官方Mock实际HTTP/浏览器验证。
- `README.md`、本文：使用入口、范围和验证说明。
