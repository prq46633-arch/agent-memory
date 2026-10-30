# 双模式统一、请求恢复与真实依赖接入报告

日期：2026-10-29。结论：**界面统一、请求恢复及历史加载已实现并通过本轮检查；DeepSeek接入代码、固定依赖和评估工具已就绪，在线模型评估因缺少有效本机密钥尚未完成。** 不把Mock、离线传输替身或静态预检记作真实模型通过。

后续在线验证已完成：本机凭据含额外字符导致的初次401已修复，独立探测200；8002复用数据库重启后，真实DeepSeek小样本6/6、实际浏览器9/9通过。以下表格保留首轮交付时点状态，最新结果、失败处理和质量限制见 [在线接入记录](deepseek-online-report-20261029.md)。

## 版本与范围

- ⑤新分支：`frontend-unified-runtime`；基线 `529b7691992c1b943eb075284b05a93f19b7bb66`。最终commit见交付答复，或在本分支执行 `git log -1`。
- ④源码基线：`00fed3951abf1d9ff71a181b695994a3a9e38800`；原工作区未修改，HTTP v1.0及交接文档原样保留。
- 实际前端8765、官方Mock8000均运行；使用独立验收数据库，未写原有demo业务库。
- 本机目标环境为Python 3.12.14 x64；不是④原CP313 win32环境的再次认证。

## 已实现

| 方向 | 实现与行为 |
|---|---|
| 双模式界面 | 共用标题、插画欢迎、双栏对话、推荐栏、移动端页签、记忆统计卡、头像和动效装饰；后端专属用户/策略/连接控件保留必要差异 |
| demo原功能 | 保留规则推荐、12张本地海报、片库、观影清单、手动/文字记忆录入、停用恢复、会话删除和task延续 |
| backend4 | 原10路由映射继续使用冻结协议；会话实际sid、结束再新建、历史只读恢复；按轮选择no/all/selective；四字段记忆编辑、软删除 |
| 模型接入 | frontend本地启动器组合④已绑定的真实抽取/推荐工厂；DeepSeek固定配置、批准源码哈希、传输策略与独立片库副本 |
| 未决请求 | 当前请求提示、跨会话未决中心、历史核对、原请求/错误/依赖模式导出；demo聊天也支持刷新恢复 |
| 幂等与隔离 | 请求体/ID/策略持久化后发起写入；按地址+用户+模式隔离；Web Locks防同一浏览器多标签页同时写入 |
| 长历史 | 默认20轮、每次增加20、最多200；完整JSON单独导出；保留阅读位置；历史推荐详情折叠 |
| 读取开销 | backend4聊天成功后通常只读取当前历史和记忆两次GET；Health缓存30秒，会话列表按需刷新 |
| 存储上限 | backend4已确认聊天回执每会话最多20，全局已确认响应最多80；未知请求永不参与回执淘汰 |

backend4缺少片库、观影清单、手动新增、文字录入、停用/恢复、task延续、物理删会话时继续禁用并解释。Mock不承诺真实偏好抽取或联网搜索；缺少的海报、年份或题材按实际可用信息展示。

## API映射与错误

| 操作 | 冻结HTTP映射 |
|---|---|
| 模式 | GET `/api/v1/health` |
| 聊天 | POST `/api/v1/chat`，原始user_id/session_id/request_id/strategy/message |
| 创建/列表 | POST `/api/v1/sessions`；GET同路径加user_id |
| 详情/结束/历史 | GET `/sessions/{sid}?user_id`；POST `/sessions/{sid}/end`带user_id；GET `/sessions/{sid}/messages?user_id&last_n` |
| 记忆列表 | GET `/users/{uid}/memories`，按冻结筛选参数 |
| 编辑/软删除 | PATCH `/memories/{mid}`带user_id、fields、reason；DELETE同路径加user_id |

表中未展开路径均以 `/api/v1` 开头。Session直接六字段；结束的changes保持五字段差异对象，记忆操作的change保持八字段Log或null。History读取text和顶层recommendations，五项执行状态null显示未知。本地收到的聊天回执单独展示，绝不把它补成后端历史的success。

user_id/session_id必须为安全正整数数字，不把demo/guest强转。记忆仅允许sentiment、seen、layer、confidence：枚举、0到1的有限数值、active及具体电影event约束沿用严格验证。

错误保留HTTP状态、后端code和message。400允许修正明确首次输入拒绝；404提示归属/资源核对；409按code分别处理user_busy、request_conflict、处理中、已失败/需恢复等；413不诱导缩短消息换号重跑；500/503保留未知写入风险；网络/CORS与超时分开提示。未确认自然可达的内部code只做契约覆盖，不自行推测HTTP行为。

## pending处理

1. 先保存完整原请求再POST。切策略不改变旧pending；刷新后仍恢复原ID、原文、原策略。
2. 模式、地址、用户切换使用新文档边界；会话读取使用上下文代次检查，迟到响应不能覆盖新页面。跨标签页写操作由同源Web Locks互斥。
3. 核对历史只GET。历史没有request_id/请求终态，消息出现或未出现均不自动清pending。
4. 用户可读原请求与提示后明确提交一次相同body/ID；处理中、需恢复、指纹冲突、禁止重试、内部持久化故障等停止重提。运行依赖由Mock变real时也停止重放旧请求。
5. validated响应先保存回执，再只清除同一ID的pending；存储失败则保留未决状态。partial_success保留已完成回复/推荐与各步骤状态，不重跑整轮。
6. backend4新建严格先收到旧会话结束200回执，再用独立创建ID；结束不等于删除。结束或创建丢回执保留对应意图。
7. demo聊天提供同样的刷新恢复和人工核对；其原会话创建接口没有request_id，不宣称demo创建已具备backend4的幂等保证。

## 测试结果

| 范围 | 最终结果 | 说明 |
|---|---:|---|
| 原demo回归 | **61/61** | 接口15、引擎10、文字/前端集成16、会话删除20；临时数据库 |
| API/状态契约 | **117/117** | 含原103项、隔离、回执上限、长历史窗口、导出及存储失败 |
| 评估脚本离线检查 | **8/8** | 正确偏好判分、No基线、引用完整性、异常中断保存；不代表模型效果 |
| 浏览器契约替身 | **31/31** | 全请求拦截；刷新/策略/部分成功/各种错误/多标签页/迟到响应/500轮历史等 |
| 实际HTTP+浏览器 | **13/13** | 实际8765+8000，无HTTP拦截或伪造响应；下列详细结果 |
| 最终窄屏复核 | **通过** | 实际只读页面375/812/1440无横向溢出，历史入口44px高，模式名称完整，记忆卡片正常 |
| demo SQL长历史 | **1/1测试方法** | 1000条消息，20/40/200轮有界SQL读取、全量兼容及归属/参数检查 |
| 真实启动器离线检查 | **2/2测试方法** | 明确凭据来源、静态门禁不读凭据、拒绝覆盖、恢复保留库、清单/片库不匹配拒绝 |
| ④固定源码真实依赖离线组 | **48/48** | 实际生产者代码+SafePost，底层HTTP替身105次，无真实模型网络请求 |
| ④HTTP离线组 | **89/89** | ASGI及冻结协议；与其他④分组有重叠，不累计成独立总数 |
| 静态预检 | **通过** | 4个批准文件、6项传输依赖、Python与配置profile匹配；不读凭据、不调用模型 |
| Mock评估门禁 | **正确阻断** | 实际8000返回mock，在线评估脚本在写入前停止，0个案例 |
| DeepSeek在线评估 | **未执行** | `credential_missing`；当前Process/User/Machine及明确env文件均未配置有效值 |

JS语法与Git差异空白检查通过。测试环境的Starlette提示httpx TestClient未来弃用，当前全部通过；生产者离线故障案例输出的尝试失败是预期注入，不是在线调用失败。

实际13项覆盖：工作区静态资产与Health、45轮实际三策略聊天、完成回执重放/409指纹冲突/400非法策略/404无会话、共同界面、单轮POST+两次GET、展开40轮与完整92条导出、历史抽屉及说明、375/812响应布局与减少动效、demo实际推荐与头像、片库/海报/想看/记忆录入入口、demo实际25轮读取、结束后可读、真实浏览器四字段记忆编辑及软删除保持历史。浏览器JS错误为0。

可追溯结果：[实际HTTP/浏览器JSON](unified-live-results-20261029.json)。原始日志和截图在本机：`D:/课程作业/agent memory/outputs/unified_runtime_20261029/`，包括 `contract-tests-final.txt`、`evaluation-tests-final.txt`、`browser-tests-final.txt`、`real-bound-final-tests.txt`、`real-http-offline-final.txt`、`real-startup.jsonl`、`live/`。所有测试库均隔离。

本轮失败与处理：

- 初次直接使用④Windows检出文件执行固定源码测试，48项中23失败、12错误：批准文件的CRLF字节不匹配。改用固定Git blob导出，不改原文件、不放宽哈希；最终48/48。
- 首次完整测试导出缺少批准片库fixture，48项有32错误；补齐导出数据，最终通过。HTTP离线组首次误加 `-I` 导致入口脚本找不到同目录模块；按④隔离runner正确方式重跑89/89。
- 初次实际长历史验收连接到了更新前的8765进程，返回50条而非40条；重启到当前代码并重新验证13/13。
- 记忆状态改成中文后，原浏览器断言仍找英文deleted；同步断言“已软删除”，最终31/31。
- 最终截图发现窄屏历史入口被挤成竖排；补充换行布局、不收缩及44px点击高度，实际页面定向复核通过，证据为 `live/visual-final.json` 与最终移动端截图。
- 在线真实服务仍停在缺密钥门禁；没有用虚拟密钥或Mock伪造通过。没有尚未修复的本轮自动化失败项，在线评估仍是待办。

## 已知限制与下一步

- 未实际验证DeepSeek网络、余额、模型可用性、偏好抽取质量及推荐理由质量。小样本评估就绪，但需要真实调用结果，不能承诺No/All/Selective的效果排序。
- v1.0没有请求状态查询或公开恢复接口，某些未决请求需④人工核查。未决中心不提供“删除请求再换ID”捷径。
- 历史是按last_n扩大后缀并重新读取，最多200轮；不是游标分页或无限列表。全量导出仍一次读全量，大会话可能较慢。backend4服务内部SQL性能本轮未修改；demo已经限制SQL结果再解码。
- 会话列表与记忆列表仍全量读取。进一步优化需④在未来协议提供游标/分页，不能本轮私改v1.0。
- 回执按条数控制，单条体积、结束会话回执及大量草稿仍可能占满localStorage；失败时保留pending并提示，需要后续配额治理或迁移IndexedDB。跨设备同步、认证和多worker不在本轮范围。
- Web Locks需新版Edge/Chrome等支持；不支持时禁用写操作并提示。当前实际浏览器测试为Edge。
- Mock记忆仅来自官方两条合成fixture；本轮软删除一条，重跑完整真实记忆验收应另起新的seeded隔离工作目录，不能靠恢复被删fixture污染结果。

需要④协助：缺密钥解除后共同核对DeepSeek实际抽取/推荐输出；按原ID调查需恢复/登记未知记录；为下一版讨论只读请求状态和历史/记忆/会话的游标协议。当前无要求④修改生产代码或冻结协议的前置事项。

联调条件：**现有8000 Mock与8765真实HTTP/浏览器联调已通过并可继续；8002真实依赖的静态和离线条件就绪，在线条件尚缺有效密钥。** 复现方式见 [DeepSeek运行步骤](deepseek-local-runbook.md)。

## 实际修改文件

全部路径均相对本项目目录：

- 前端修改：`frontend/api-client.js`、`app.js`、`backend4-ui.js`、`index.html`、`mode-loader.js`、`orbit-ui.js`、`style.css`。
- 前端新增：`frontend/ui-shell.js`、`history-window.js`、`backend4-presentation.js`。
- demo读取修改：`app/main.py`、`app/engine.py`。
- 配置新增/修改：`.gitignore`、`.env.example`、`requirements-real-local.txt`、`docs/real-environment.json`。
- 脚本新增：`scripts/stage_backend4.py`、`run_backend4_real.py`、`evaluate_real.cjs`、`check_unified_live.cjs`、`test_demo_history.py`、`test_real_launcher.py`、`test_real_evaluation.cjs`。
- 测试修改：`scripts/test_backend4.cjs`、`scripts/test_backend4_ui.cjs`。
- 文档新增/修改：`README.md`、`docs/15B-2B-dual-mode.md`、`docs/deepseek-local-runbook.md`、`docs/unified-runtime-report-20261029.md`、`docs/unified-live-results-20261029.json`。

环境、凭据、运行导出、数据库与模型评估原文均不提交。④原工作区没有本轮源码修改。
