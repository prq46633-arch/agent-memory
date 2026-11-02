# 15B-2B 双模式适配交付与联调说明

后续进展：15B-2C真实Mock联调已完成，本记录保留2B交付时点的验证边界。最新运行结果、修复和未自然触发的故障见 [15B-2C真实联调记录](15B-2C-real-integration.md)。

2026-10-29 后续实现见 [统一界面、请求恢复与真实依赖接入报告](unified-runtime-report-20261029.md)。本文件中仅 Mock 允许写入、全量读取历史及跨标签页未加锁等描述保留为2B历史状态，已由本轮实现更新；真实模型在线效果仍未验证。

更新日期：2026-10-28。分支：`frontend-backend4-dual-mode`。
原前端基线：`db516a4efe53003f06511c43099b6c3ceac9b6a9`；前次实现：`5999af2b72c235ac4d3296eb30971acb06338223`。
本轮为新提交，最终 SHA 见交付答复或 `git log -1`。开发仅在⑤自己的工作区进行，未修改④工作区或后端协议。

## A. 协议依据与本轮结论

用户已提供正式交接文件，前次“找不到协议、包裹结构待确认”的限制已解决。
本轮依据仓库中原样存档的 [HTTP_API_v1.0_FRONTEND_HANDOFF.md](HTTP_API_v1.0_FRONTEND_HANDOFF.md)；文件记录④源码 HEAD 为 `d8d6ad502b79d301dcde846fabed0e81c4e9e504`。
原件与副本 SHA256 均为 `9DF54987286ECBBB5789799094E00C4249B5E862020F10A36CD4EDBC533974E2`。
该文件是实际实现交付说明，不重新冻结协议；本轮按其结构和已给定行为适配，不扩展后端接口。

**静态契约适配及前端替身测试已完成，具备进入15B-2C统一联调的前端条件。真实8000后端、8765页面、CORS及数据库尚未在本轮联合验收，不能写成真实联调已通过。**

## B. 本轮实际修改文件

以下路径相对于 `电影推荐前端演示_20261014/`，共9个文件：

| 文件 | 作用 |
|---|---|
| frontend/api-client.js | 10个HTTP方法；严格请求/响应校验；错误处理；按API地址隔离日志并迁移旧pending |
| frontend/backend4-ui.js | 正式Session/History/Memory数据映射；独立本地回执；Mock健康检查；人工核对与停止重提 |
| frontend/style.css | 原始请求及日志在窄屏换行；回执详情交互样式 |
| scripts/backend4-fixtures.cjs | 与正式交接结构一致的合成数据、错误消息及五/八字段变更对象 |
| scripts/test_backend4.cjs | 103项单元/契约测试 |
| scripts/test_backend4_ui.cjs | 24个浏览器请求替身场景 |
| docs/HTTP_API_v1.0_FRONTEND_HANDOFF.md | 原样保存用户提供的交接文档 |
| docs/15B-2B-dual-mode.md | 更新后的交付说明 |
| docs/prototype-check-results.json | 原demo检查重新执行后的报告 |

前次提交的模式入口、demo存储分区、头像和动效分区继续使用。本轮未改demo业务代码。

## C. 双模式与策略

顶栏选择 demo/backend4，切换后重新加载文档。每个文档只加载对应控制器，避免旧模式响应覆盖新模式。
demo保留原推荐、记忆、片库、观影清单、文字提取、会话、海报、头像和动效。

backend4固定访问 `http://127.0.0.1:8000`，不使用8765的相对路径。连接时输入正整数测试用户，不把demo/guest转换为数字。输入框允许ASCII前导零，解析后在JSON中发送数字。
先读取Health，只有 `dependency_mode === "mock"` 时启用写操作；real或Health失败显示实际模式或“未知”并暂时只读。Health只确认配置模式，不代表真实模型可用。

No Memory / All Memory / Selective Memory分别发送 `no/all/selective`，每轮独立选择，允许同一会话切换。
策略变化只影响新意图，不改写任何pending请求。原始message首尾空白保留。

Session按实际六字段展示：session_id、user_id、started_at、last_active_at、ended_at、turn_count，不依赖不存在的title/status/task_id。
恢复会话是重新选择sid并读取详情/历史；已结束会话只读，无reopen接口。

## D. API映射、数据结构和错误

backend4请求使用JSON和 `credentials: "omit"`。

| 操作 | Method/Path | 参数/响应 |
|---|---|---|
| 健康检查 | GET /api/v1/health | status、dependency_mode |
| 聊天 | POST /api/v1/chat | 严格五键user_id/session_id/request_id/strategy/message；12键ChatResponse |
| 创建会话 | POST /api/v1/sessions | 严格user_id/request_id；首次201、重复200；直接六键Session |
| 会话列表 | GET /api/v1/sessions | user_id；固定sessions包装 |
| 会话详情 | GET /api/v1/sessions/{sid} | user_id；直接Session，无session包装 |
| 结束会话 | POST /api/v1/sessions/{sid}/end | 严格user_id；session_id和changes |
| 历史 | GET /api/v1/sessions/{sid}/messages | user_id、可选last_n（轮数）；固定messages包装 |
| 记忆列表 | GET /api/v1/users/{uid}/memories | 可选status/layer/about；固定memories包装 |
| 编辑记忆 | PATCH /api/v1/memories/{mid} | user_id、非空fields、reason；MemoryMutation |
| 软删除 | DELETE /api/v1/memories/{mid} | Query user_id、可选reason，无JSON Body；MemoryMutation |

JSON身份必须为正整数Number，拒绝字符串、bool、小数及超出JS安全整数范围的值。request_id非空且最多128个Unicode码点，message非空且最多10000个Unicode码点；按Python字符计数，不以UTF-16长度误伤emoji。

记忆只允许四字段：
- sentiment：like/dislike/want/neutral；seen：yes/no/unknown。
- layer：short/long/event；confidence：有限数字[0,1]，拒绝bool或数字字符串。
- 仅active可编辑；movie必须event。重复层等数据库约束保留后端错误，不自动合并。

结束changes中的元素严格为memory_id/op/reason/before/after五键，before/after为差异对象或null；界面不补造log_id/session_id/created_at。
PATCH/DELETE的change单独按八键Log处理；无变化change=null可正常展示，不伪造新增日志。
记忆列表提供active/all/expired/forgotten/deleted筛选，软删除后可切换deleted查看；原历史、推荐和日志不被前端清空。

历史固定14键、无request_id。五项执行状态始终null，界面一律显示未知。
正文取text，卡片取消息顶层recommendations。complete的[]表示合法空结果，null显示缺失或不可用；legacy三字段卡片只展示实际数据，不补电影标题、年份、海报、时长或评分。
本浏览器收到的聊天响应单独放在“本地已确认回执”中，刷新后仍可看partial_success；不会把本地状态回填到历史或重复拼接成历史消息。

ApiError保留实际HTTP状态、code和message。400提示校验参数；404保留user/session/memory/not_found区别；409逐code处理；500/503不推断回滚。
413 `response_too_large`明确为**响应超过持久化上限**，不会提示缩短原消息或换ID重跑。输入超长是400 invalid_message。
request_in_progress、request_needs_recovery、request_failed、retry_disabled、request_conflict、turn_conflict、stale_attempt、request_state_invalid等停止重复POST；user_busy只允许等待后人工核对。
registration_unknown保留原ID及payload并要求④核查。未知409也停止重复POST，不擅自解释为重复成功。

## E. Pending、幂等与异步隔离

backend4数据键为 `yingji:backend4:{编码后的API地址}:{user_id}:...`；demo仍为独立demo命名空间。用户选择也按API地址隔离。
原用户级backend4存储只迁移至原固定8000地址，采用一次性标记，不覆盖新日志，也不会刷新后复活已完成pending。头像键随相同API/用户标识隔离。

聊天pending保存完整原body和原request_id，包括原strategy/message/session_id；request_id使用随机UUID，创建与聊天使用独立ID。后端幂等范围为(user_id,request_id)，前端不会因切换sid复用旧ID。
持久化成功后才请求。网络断开、超时、503及不一致响应保留pending和尝试元数据；刷新不自动POST。

“查看历史供核对”只做GET。**历史没有request_id或请求终态，永远不能用于清除pending；文字相同或同轮消息出现也不构成确认。**
网络未知时，用户可打开核对弹窗，阅读原body和风险说明，再明确按原ID/原body提交一次。此操作明确是POST，不伪称只读查询；只有completed且指纹相同时后端保证返回持久化原响应。
已知不可重提错误隐藏该入口，保留原body供④核查，无自动恢复、stale takeover、轮询POST或自动新ID。

收到身份一致且结构正确的ChatResponse后，先保存原回执，再清除对应pending。partial_success保留reply/cards、write_status和failed_steps，不重跑整轮。
新意图在首次明确400校验拒绝时允许修正输入；如果旧请求此前已有未知结果，之后即便收到400仍保留旧pending。迁移来的旧pending缺少尝试记录时按未知处理。

新建顺序：保留旧sid → 明确收到结束200及有效EndResponse → 使用独立创建ID创建 → 明确收到合法Session才切换sid。
结束失败/回执丢失不创建；刷新后即便GET已显示ended_at，仍需对未确认的结束操作取得200确认。重复结束符合协议，不重复整理记忆。
创建回执丢失保留原创建ID，人工重试取得同一sid，不再重新结束其他会话。结束成功不因创建失败回滚。

模式和用户切换重新加载文档，旧请求最多继续在服务端执行，无法写入新文档；旧pending在原命名空间保留。
会话选择在操作期间禁用，异步读取额外使用epoch检查，内存缓存按所选用户/sid重置。

## F. 测试结果与复现

| 范围 | 最终结果 |
|---|---|
| 原demo API/engine | 15/15、10/10 |
| 原前端功能更新/会话删除 | 16/16、20/20 |
| 原demo合计 | **61/61** |
| 正式交接文档单元/契约 | **103/103** |
| 浏览器请求替身场景 | **24/24** |
| 真实④TCP/HTTP、浏览器CORS、共同数据库 | **本轮未执行** |

浏览器覆盖：未知测试用户404后明确创建；同会话三策略；原文空白；partial_success刷新；历史出现也不清pending；原请求人工重提；legacy/null/[]；四字段编辑；change=null；软删除保留历史；结束失败及丢回执；创建丢回执沿用ID；已结束会话只读；模式/用户延迟响应隔离；JSON/表单ID；初次400与旧未知pending后400的区别；8类阻断错误；Health的mock/real/unknown；demo片库、海报、观影清单、头像、动效；375/812/1440宽度及减少动态效果。

错误码测试明确标注“synthetic mapped error”，验证前端映射与停止行为；不代表这些内部code都能由普通HTTP自然触发。交接文件标注未确认的自然可达性仍保持未确认。

复现，在本项目目录执行：

```text
python scripts/check_prototype.py
python scripts/check_frontend_update.py
python scripts/check_session_deletion.py
node --test scripts/test_backend4.cjs
node scripts/test_backend4_ui.cjs
```

浏览器测试使用Playwright并拦截所有8765/8000请求；可设置NODE_PATH指向已安装包，BROWSER_CHANNEL=msedge使用现有Edge。没有启动真实④服务，也不要求外部模型API。
本机使用现有Python环境、Node和bundled Playwright，无新增生产依赖。初次浏览器断言误匹配两个warning元素，收窄为pending区域后通过；最终无失败项。

## G. 已知限制

- backend4不支持的能力仍明确禁用：片库/观影清单专用操作、手动新增、抽取录入、停用/恢复、延续条件、物理删除会话；也无变化记录查询或请求恢复接口。
- Mock空抽取不会自动生成偏好，记忆测试仅用合成fixture；没有承诺真实LLM或联网搜片。
- 用户ID是自报测试身份，无认证；JS仅支持安全整数范围；无跨设备pending同步或跨标签页事务锁。
- 手动清除站点数据会丢失本地pending/回执；历史不能补回request_id或执行终态。
- 本轮只完成前端及合成契约验证，不扩展到真实LLM、多worker、认证或未确认内部码的自然触发验证。

## H. 需要④协助

协议包裹结构、结束body、历史字段及错误语义已由附件明确，不再作为阻塞项。
15B-2C时需要统一提供/确认：8000的Mock启动方式及实际运行版本、可用测试用户与批准的记忆fixture、8765页面指向本前端目录、精确Origin的CORS，以及遇到registration_unknown/needs_recovery时由④核查请求记录。
这些是共同运行验收事项，不要求④改动已冻结接口。

## I. 15B-2C准备状态

前端已具备双模式、三策略、十路由适配和可复现测试，可进入统一真实HTTP及浏览器联调准备。
实际通过标准需另行记录：启动8000 Mock与8765本分支页面；验证Health/CORS、创建/结束/恢复、三策略、真实历史与记忆、网络中断及错误行为。当前交付不写成真实联调已通过。
