# ④HTTP v1.0 前端交付说明

核对日期：2026-10-28。源码HEAD：d8d6ad502b79d301dcde846fabed0e81c4e9e504。
本文是当前实现的交付说明，不修改或另行冻结HTTP协议。
原完整协议：[HTTP_API_v1.0.md](HTTP_API_v1.0.md)，已覆盖全部10个路由。
本轮静态读取实际源码和测试，未启动服务、未重新执行HTTP或完整回归。
下文JSON均为合成结构示例，不是本轮服务实测响应；不保证固定推荐结果或时间。

## 1. 依据、已发现的补充点

文件定位均相对于仓库根目录；行号以本次HEAD为准：
- src/strategy_recommendation/api/app.py:16、35、56：全局CORS、应用工厂、health。
- src/strategy_recommendation/api/routes.py:20、32、42、87、107、118、125：ID解析、聊天、历史、创建、结束、列表、详情。
- src/strategy_recommendation/api/memory_routes.py:13、16、23、45、58、86：Memory/Log投影、记忆路由。
- src/strategy_recommendation/http_dto.py:22、30、60、76、96：请求、响应、校验与投影。
- src/strategy_recommendation/request_coordinator.py:63、90、101：指纹、失败收尾、幂等主流程。
- src/strategy_recommendation/api/errors.py:13–52：完整安全错误映射。
- src/storage_memory/models.py：Memory、Log及枚举；store.py:90、120、159、594、600、655、697、794、802、810：变更、会话与记忆实现。
- src/strategy_recommendation/snapshots.py:130：历史投影。

对原协议的补充，不能误读为改接口：
1. store.py:90–100直接返回的结束会话changes元素只有memory_id/op/reason/before/after五键，不是八键Log；PATCH/DELETE的change才经memory_routes.py:23投影为八键。
2. 原协议中“当前Mock/真实LLM尚未集成”的文字保留了14A阶段背景；当前已有Real离线接入代码，但本文联调仅使用Mock，不能据此宣称真实API已验证。
3. 下面区分错误映射存在、产生路径存在、HTTP专项直接断言，不保证每个内部控制码均能由普通请求稳定触发。

## 2. 通用约定

- API Base URL：http://127.0.0.1:8000；⑤页面Origin：http://127.0.0.1:8765。是约定联调地址，不表示当前服务已启动。
- 完整路径以/api/v1开头。JSON UTF-8；JSON Body使用Content-Type: application/json。
- JSON身份ID须为正整数，bool、浮点数、数字字符串均拒绝。Path/Query须ASCII正十进制字符串，转整数后大于0；前导零未被当前解析器禁止。
- request_id非空白字符串、最长128个Python Unicode字符，message非空白、最长10000字符；均原样保存，不trim。
- 请求Body按各路由白名单校验。历史、会话GET和记忆路由显式拒绝未知/重复Query；不能推断所有路由均验证所有多余Query或无用请求体。
- 无认证。user_id为客户端自报的测试身份；归属校验和CORS均不防止冒充身份。
- 所有写操作共享同进程用户guard；同用户跨会话互斥，繁忙不自动排队重试。仅单进程单worker，无跨进程锁。
- 时间为UTC字符串；nullable保留null。以下结构不应通过删去null键简化。

## 3. 全部10路由

表中P=Path，Q=Query，B=JSON Body；未注明“可选”的参数均必填。
所有业务路由还可能返回安全500或503；下表为常见失败，不承诺穷尽任意基础设施故障。

| Method及完整Path | 参数与校验 | 成功与响应 | 常见失败 | 源码 |
|---|---|---|---|---|
| GET /api/v1/health | 无业务参数 | 200，Health | 503未就绪 | app.py:56 |
| POST /api/v1/chat | B严格五键user_id:int、session_id:int、request_id:str、strategy:str、message:str | 200，ChatResponse；completed同结构 | 400、404、409、413、500、503 | routes.py:32；http_dto.py:76 |
| POST /api/v1/sessions | B严格user_id:int、request_id:str | 首次201，重复200；Session | 400、409、500、503 | routes.py:87 |
| GET /api/v1/sessions | Q user_id | 200，{"sessions":[Session]} | 400、404、500、503 | routes.py:118 |
| GET /api/v1/sessions/{sid} | P sid；Q user_id | 200，Session（无session包装） | 400、404、500、503 | routes.py:125 |
| POST /api/v1/sessions/{sid}/end | P sid；B严格user_id:int | 200，EndResponse | 400、404、409、500、503 | routes.py:107 |
| GET /api/v1/sessions/{sid}/messages | P sid；Q user_id；可选last_n为正整数，按轮数 | 200，{"messages":[HistoryMessage]} | 400、404、500、503 | routes.py:42 |
| GET /api/v1/users/{uid}/memories | P uid；可选Q status/layer/about，见第6节 | 200，{"memories":[Memory]} | 400、404、500、503 | memory_routes.py:45 |
| PATCH /api/v1/memories/{mid} | P mid；B user_id:int、非空fields；可选reason:str | 200，MemoryMutation | 400、404、409、500、503 | memory_routes.py:58 |
| DELETE /api/v1/memories/{mid} | P mid；Q user_id；可选reason:str；不使用JSON Body传参 | 200，MemoryMutation | 400、404、409、500、503 | memory_routes.py:86 |

Health：
```json
{"status":"ok","dependency_mode":"mock"}
```
dependency_mode代表配置模式，不是供应商可用性；health失败时运行模式未知。

## 4. 会话与历史

### 创建、列表、详情

创建请求：
```json
{"user_id":7,"request_id":"create-session-001"}
```

Session固定六键。首次201、重复200及详情GET均直接返回该结构：
```json
{"session_id":3,"user_id":7,"started_at":"2026-10-28T08:00:00Z","last_active_at":"2026-10-28T08:00:00Z","ended_at":null,"turn_count":0}
```
session_id/user_id为正整数；started_at/last_active_at为时间字符串；ended_at为时间或null；turn_count为非负整数。turn_count是已有消息的轮数，不是成功推荐次数。
列表示例：GET /api/v1/sessions?user_id=7，响应：
```json
{"sessions":[]}
```
详情：GET /api/v1/sessions/3?user_id=7。
列表按started_at降序、session_id降序。已有用户无会话返回[]；不存在用户404 user_not_found。
不存在/不属于用户的会话统一404 session_not_found。无title/task_id字段。

创建幂等依据：store.py:120持久化创建ID；routes.py:87在同一guard内先list_sessions再start_session/get_session，区分201/200。仅单worker且无绕过guard的外部写入者时可靠。
相同user_id及创建request_id返回同一session_id；详情为当前状态，不保证其他字段与首次逐字相同。不同用户可使用相同创建ID。重用旧创建ID可查回已结束会话，不会重开。

### 结束

POST /api/v1/sessions/3/end，Body：
```json
{"user_id":7}
```
无记忆变更或重复结束：
```json
{"session_id":3,"changes":[]}
```
有短期记忆过期时的合成示例：
```json
{"session_id":3,"changes":[{"memory_id":12,"op":"expire","reason":"会话结束，短期记忆过期","before":{"status":"active"},"after":{"status":"expired"}}]}
```
changes数组中每项固定五键；before/after为差异字典或null，不保证完整Memory。不能要求log_id/session_id/created_at。
结束不删除会话、原消息或推荐；重复结束不重复整理。结束可能触发短期过期、长期衰减和遗忘。已结束会话不能新聊天。

### 恢复、读取与新建顺序

“恢复会话”仅指前端重新选择已有sid并GET详情和消息，不是重新打开ended会话；没有reopen/删除/请求恢复接口。
新建：保留旧sid→结束明确200→以新创建ID创建→明确成功才切换sid。结束失败/未知则停止；创建失败保留该创建ID。结束成功不因创建失败回滚。

历史：GET /api/v1/sessions/3/messages?user_id=7&last_n=10。
省略last_n读取全部，10指10轮而非10条消息。成功包装固定messages：
```json
{"messages":[{"message_id":2,"session_id":3,"turn_id":1,"role":"assistant","text":"演示回复","created_at":"2026-10-28T08:01:00Z","strategy":"no","snapshot_status":"complete","recommendations":[{"movie_id":1,"title":"Toy Story","year":1995,"genres":["Animation"],"reason":"演示推荐理由","used_memory_ids":[]}],"status":null,"recommendation_status":null,"usage_feedback_status":null,"write_status":null,"failed_steps":null}]}
```
HistoryMessage固定14键。message_id/session_id/turn_id为正整数；role=user/assistant；text和created_at为字符串；strategy为no/all/selective或null。
snapshot_status=complete/legacy/missing/unsupported/invalid。recommendations为卡片数组或null，保持原始顺序。
user消息通常strategy=null、snapshot_status=missing、recommendations=null。
最后五项执行状态始终null，不推断success或partial_success。历史无request_id，不能从历史确认请求登记终态。
legacy卡片可能仅movie_id/reason/used_memory_ids三键，不查询电影补齐；complete且[]为合法空结果，其他缺失/损坏快照不得伪装[]。
同轮user在assistant前；已结束会话仍能读取。meta语义损坏可兼容降级，但meta本身非法JSON可能导致整体500 internal_error，不伪造空历史。
证据：tests/test_http_sessions.py:25、47、55、60、69；tests/test_http_chat_history.py:357、376、391、400、406、422、464（本轮仅阅读，未重跑）。

## 5. 聊天

请求严格五键；strategy为no/all/selective，每轮独立选择，同会话可切换。客户端不传profile/turn_id/attempt或其他执行配置：
```json
{"user_id":7,"session_id":3,"request_id":"chat-001","strategy":"no","message":"推荐一部电影"}
```

ChatResponse固定12键，成功200：
```json
{"request_id":"chat-001","session_id":3,"turn_id":1,"strategy":"no","status":"success","reply":"1. Toy Story：演示推荐理由","recommendations":[{"movie_id":1,"title":"Toy Story","year":1995,"genres":["Animation"],"reason":"演示推荐理由","used_memory_ids":[]}],"used_memory_ids":[],"recommendation_status":"saved","usage_feedback_status":"skipped","write_status":{"user_message":"confirmed","candidates":"confirmed","assistant_message":"confirmed","memory_usage":"not_attempted"},"failed_steps":[]}
```
- request_id:str；session_id/turn_id:int；strategy枚举；reply:str|null。
- status类型为success/partial_success/failed；当前可登记返回的200是success或助手已保存的partial_success，失败走安全错误响应。
- recommendations为有序六键卡片数组；movie_id正整数，title:str，year:int|null，genres:list[str]，reason:非空str，used_memory_ids:list[正整数]。
- 顶层used_memory_ids为最终卡片引用ID保序去重，不是全部检索到的记忆；No必须为空。
- recommendation_status=not_started/failed/generated/saved；正常已登记200为saved。
- usage_feedback_status=skipped/confirmed/unknown。
- write_status四键固定，每项not_attempted/confirmed/unknown。
- failed_steps为[{step,code}]，使用http_dto.py:44起的安全白名单，不是顶层HTTP错误对象。
- 无memory_changes、用户对象、Candidate或raw_parsed。

partial_success：助手已保存但记忆使用反馈未确认时，仍200并保留reply/cards；usage_feedback_status=unknown、memory_usage=unknown，failed_steps包含实际失败。展示警告，不重新提交整轮。完整JSON示例见原协议第3节。

幂等唯一范围为(user_id,request_id)，跨session不独立。completed在相同指纹下直接返回持久化原响应，不再次执行抽取/推荐/写消息。
指纹含user_id/session_id/strategy/原始message及服务端执行profile等配置，不含request_id。相同ID换消息、策略、会话或profile返回request_conflict，不覆盖旧结果。
新意图才生成新ID；未知结果不得自动换ID重提。未completed不保证重复POST能查回结果；没有只读请求查询/自动恢复接口，begin_turn不是只读查询。
证据：request_coordinator.py:63、101–166；tests/test_http_chat_history.py:116、134、166、176、184、190、202、210、245、271。

## 6. 记忆

Memory固定18键及类型：
- memory_id/user_id：正整数；about：self/partner/child/friend/family/other。
- layer：short/long/event；type：genre/style/actor/director/movie/context/constraint/trait；value:str。
- movie_id:int|null、movie_title:str|null、movie_year:int|null。
- seen：yes/no/unknown；sentiment：like/dislike/want/neutral。
- confidence:number，0..1；status：active/expired/forgotten/deleted。
- source_text:str|null、session_id:int|null；created_at/updated_at/last_used_at为时间字符串或null。

GET /api/v1/users/7/memories?status=active&layer=long&about=self
status默认active，可选上述四值或all；layer/about省略不限制。空结果{"memories":[]}。按confidence降序、updated_at降序、memory_id升序；不存在用户404。GET不写数据库。

完整Memory示例：
```json
{"memory_id":12,"user_id":7,"about":"self","layer":"long","type":"genre","value":"comedy","movie_id":null,"movie_title":null,"movie_year":null,"seen":"unknown","sentiment":"like","confidence":0.7,"status":"active","source_text":"我喜欢喜剧","session_id":3,"created_at":"2026-10-28T08:00:00Z","updated_at":"2026-10-28T08:00:00Z","last_used_at":null}
```

PATCH /api/v1/memories/12：
```json
{"user_id":7,"fields":{"sentiment":"dislike","confidence":0.8},"reason":"用户确认偏好"}
```
仅sentiment/seen/layer/confidence允许修改；前三项枚举见上，confidence须有限数值0..1且拒绝bool。fields非空，reason可选字符串，默认“用户手动修改”，当前未设置非空/长度限制。
仅active可编辑；movie类型必须event；层变更造成有效记忆重复返回duplicate_memory。不能修改value/type/about/status或任意其他字段。
响应MemoryMutation固定{"memory":修改后完整Memory,"change":Log或null}，完整结构合成例：
```json
{"memory":{"memory_id":12,"user_id":7,"about":"self","layer":"long","type":"genre","value":"comedy","movie_id":null,"movie_title":null,"movie_year":null,"seen":"unknown","sentiment":"dislike","confidence":0.8,"status":"active","source_text":"我喜欢喜剧","session_id":3,"created_at":"2026-10-28T08:00:00Z","updated_at":"2026-10-28T08:02:00Z","last_used_at":null},"change":{"log_id":9,"memory_id":12,"session_id":null,"op":"update","before":{"sentiment":"like","confidence":0.7},"after":{"sentiment":"dislike","confidence":0.8},"reason":"用户确认偏好","created_at":"2026-10-28T08:02:00Z"}}
```
八键Log：log_id/memory_id为int，session_id为int|null，op为操作字符串，before/after为差异字典|null，reason为字符串或null，created_at为时间字符串或null。同值编辑change=null，不新增日志；无版本号或If-Match，不承诺与其他修改交错后仍无条件幂等。

DELETE /api/v1/memories/12?user_id=7&reason=manual-delete
Query user_id必填，reason可选默认“用户手动删除”。不通过JSON Body传身份。
成功200同MemoryMutation；memory为完整18键且status=deleted；首次change为op=delete的八键Log，before/after包含status变化；重复删除change=null。
软删除不物理擦除，不修改历史消息、历史卡片或既有日志；非本人/不存在统一404 memory_not_found。默认active列表中消失不等于物理删除。
编辑/删除均在共享guard内进行事务归属检查。Mock空抽取不会自动产生偏好；可用批准的合成fixture验证。
证据：store.py:600、655、697；memory_routes.py:13–29、45–98；tests/test_http_memories.py:50、62、82、94、100、106、121、128、137、153、186、251。

## 7. 错误：准确code、message、来源与处理

顶层统一{"code":精确字符串,"message":安全固定文本}，不是detail，也不返回原始异常。
消息按HTTP组固定：
- 400：“请求参数不合法。”
- 404记录类：“记录不存在。”；未知路由not_found：“接口不存在。”
- 409：“当前状态不允许执行此请求。”
- 413：“响应超过持久化上限。”（不是输入消息过长；消息过长为400 invalid_message）
- 500：“服务暂时无法完成请求。”
- 503：“状态尚未确认，请勿自动重新生成。”
- 405 method_not_allowed：“请求方法不支持。”

以下每个code均有errors.py:13–52映射证据；产生位置另列。内部映射不代表已验证每种HTTP自然触发路径。

| HTTP | 精确code | 条件与产生源码 | 前端动作 |
|---|---|---|---|
| 400 | invalid_request | 非对象、错误Body/Query、JSON解析/框架校验；routes.py:72/80，memory_routes.py:33/59，errors.py:25 | 修正请求，不自动重试 |
| 400 | missing_request_fields | 聊天缺字段；http_dto.py:84 | 修正请求 |
| 400 | unknown_request_fields | 聊天多字段；http_dto.py:86 | 删除多余字段 |
| 400 | invalid_user_id | 身份ID非法；http_dto.py:88，routes.py:72，memory_routes.py:46/59 | 修正ID |
| 400 | invalid_session_id | 聊天或路径会话ID非法；http_dto.py:89，routes.py:43/108 | 修正ID |
| 400 | invalid_request_id | 空白/非字符串/过长；http_dto.py:90，routes.py:88 | 修正新操作；保留未知旧操作 |
| 400 | invalid_message | 非字符串、空白或超过10000字符；http_dto.py:91 | 修正输入 |
| 400 | invalid_strategy | 非no/all/selective；http_dto.py:70 | 修正枚举 |
| 400 | invalid_value | 筛选、last_n、mid、reason、字段值或存储约束非法；routes.py:43，memory_routes.py:39–98，store.py:600/655 | 修正具体值 |
| 400 | invalid_field | PATCH字段非白名单；memory_routes.py:71，store.py:668 | 仅四字段 |
| 404 | user_not_found | 用户不存在；store.py:459/600 | 明确创建测试会话后再读，不绕过归属 |
| 404 | memory_not_found | 不存在/非本人；store.py:584 | 刷新或提示不存在 |
| 404 | session_not_found | 不存在/非本人；store.py:81/469 | 提示，不泄露归属 |
| 404 | request_not_found | 内部请求登记记录缺失；store.py:833；Coordinator白名单:56 | 后端核查；无公开请求GET，不宣称普通查询可触发 |
| 404 | not_found | 未知路由；errors.py:28 | 检查API地址和路径 |
| 409 | not_active | 编辑非active；store.py:679 | 刷新，禁编辑 |
| 409 | duplicate_memory | 层变更造成有效记忆重复；store.py:691 | 提示冲突，保留原数据 |
| 409 | session_ended | 已结束会话写入；store.py:753/904/914 | 仅查看历史，按流程新建 |
| 409 | turn_conflict | 同轮消息/处理冲突；store.py:241/251/760 | 停止重跑，后端核查 |
| 409 | request_conflict | 同ID指纹/会话冲突；store.py:876/969，Coordinator:63 | 不覆盖旧请求；原操作保留原payload，新意图另建ID |
| 409 | request_in_progress | 原请求处理中；store.py:899 | 不并发重跑、不轮询POST |
| 409 | request_failed | 原请求已失败且不可重试；store.py:885 | 不自动换号重提 |
| 409 | request_needs_recovery | 登记/写入需恢复；store.py:889/896，Coordinator:90 | 停止，人工后端核查 |
| 409 | stale_attempt | 完成/失败attempt陈旧；store.py:973/1020 | 停止，核查 |
| 409 | request_state_invalid | 不合法内部完成/失败状态；store.py:977/1016 | 停止，核查；正常HTTP触发未直接确认 |
| 409 | user_busy | 同用户guard获取失败；Coordinator:101，user_guard.py | 提示忙；不并发重复写 |
| 409 | retry_disabled | Coordinator收到retry登记，拒绝执行；Coordinator:135 | 不自动重试 |
| 413 | response_too_large | 完成响应超持久化上限；store.py:959 | 后端核查，不能直接换号重跑 |
| 500 | assistant_message_missing | 完成时缺助手消息；store.py:981 | 后端核查；正常HTTP触发未直接确认 |
| 500 | invalid_stored_response | completed保存响应损坏/不一致；Coordinator:120–133 | 不重新生成，后端核查 |
| 500 | invalid_chat_result | 结果投影或身份不一致；Coordinator:149–155 | 不重跑，后端核查 |
| 500 | chat_turn_error | 主流程抛异常并失败收尾；Coordinator:139–148 | 不自动重提 |
| 500 | chat_turn_failed | 主流程未达到助手保存条件；Coordinator:156–158 | 不自动重提 |
| 500 | internal_error | 未知异常、历史非法meta等；errors.py:50，models.py:_loads | 安全提示并核查；不推断回滚 |
| 503 | registration_unknown | begin/complete/fail回执异常或未知；Coordinator:90–98、114–138、164–166 | 保留原ID与payload，不自动换号或重跑 |
| 503 | service_unavailable | runtime未就绪；runtime.py:RuntimeUnavailableError，routes.py:13，app.py:56 | 读操作可稍后刷新；写操作不推断执行情况 |

别名in_progress/needs_recovery仅是内部状态，HTTP必须使用request_in_progress/request_needs_recovery；不返回原始数据库异常message。
invalid_execution_config等内部码不在公开映射白名单，不能擅自作为前端code；未知异常统一internal_error。

证据分层（本轮只阅读测试，不声称重新通过）：
- tests/test_http_chat_history.py:144–161：请求校验；166/176：completed和冲突；184/190/202：处理中、恢复、禁止retry。
- 同文件210/227/236：registration_unknown、stale_attempt、invalid_stored_response；245：partial_success；271/287：未知收尾；464：非法meta。
- tests/test_api_infrastructure.py:319–353：安全映射和413直接映射断言；413不等于本轮真实HTTP已触发。
- tests/test_http_memories.py:72、100–128、153、186：非法输入、归属、非active及SQLite异常。
- request_not_found/request_state_invalid/assistant_message_missing有映射及存储产生证据，本文未确认其自然HTTP端到端专项断言，不标成实测保证。

恢复原则：只有已确认completed且指纹相同才能安全返回原响应。处理中不可重跑；未知写入、needs_recovery须后端核查。无自动恢复、stale takeover或自动新ID。
有测试表明丢失complete回执后同ID可查回completed，但这不是允许前端对所有未知状态自动POST重试的协议。

## 8. 前端联调边界

- fetch相对路径在8765仍访问8765；backend4须显式使用8000 Base URL或另行批准的代理。
- 后端CORS精确配置http://127.0.0.1:8765；credentials=false；建议浏览器credentials:"omit"。localhost不是同一个Origin。
- 全局CORS覆盖允许Origin下的安全500；浏览器网络/CORS失败不能提供可靠HTTP业务状态，不当作“未执行”。
- 默认Mock；推荐理由明确演示性质；空抽取不会自动新增记忆。health的模式不是认证、不是模型连通性检查。
- demo与backend4的用户、sid、pending及缓存按模式/API地址/用户隔离；不强转演示字符串ID。
- backend4不支持：片库/观影清单专用接口、手动新增记忆、文字抽取录入/批量保存、停用恢复、会话删除、延续条件、变化记录查询、请求恢复、多worker或认证。
- 六字段卡片不包含海报/时长/故事梗概/评分，不伪造；历史五项null不得标成功。
- 同会话下一轮可切策略；未决旧请求不可因策略变更重写payload或换ID。
- 本文未重新验证Uvicorn/TCP、浏览器CORS或真实模型；这些需独立验收。静态契约不能替代运行测试。

## 9. 验收与未确认事项

已逐一核对10个路由及现有DTO、异常映射和测试源文件；无新增接口、code或DTO字段。
原协议提供完整主契约，本文补充准确结束changes、MemoryMutation差异及错误证据边界。
未确认：未来⑤界面决策、真实认证、真实模型可用性、内部异常码的自然HTTP可达性（见第7节），均不视作冻结或本轮运行验证结论。

