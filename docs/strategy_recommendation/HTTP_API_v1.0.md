# ④⑤正式HTTP协议 v1.0

版本：1.0；日期：2026-10-23；源码基线：941246c9b9663bf7e46c032c249a17724a427278及14A-2至14A-7未提交成果。
本文冻结首轮联调请求、响应与保守恢复规则。健康、聊天、会话、历史及首轮记忆面板共10个HTTP路由已实现。
当前使用Mock抽取和推荐依赖，不表示真实LLM已集成，也不表示服务已常驻启动；Snapshot和历史数据未迁移。

## 1. 权威来源、计数差异与范围

- 路由、前端生成request_id、六字段卡片、逐轮strategy及创建201/重复200按④⑤本轮确认。
- Python调用与数据形状以①MemoryStore、④HTTP DTO、Coordinator及snapshots当前源码为依据。
- 必须纠正计数：此前称“13字段”，实际ChatResponse只有12个键。本文按“沿用现有DTO”冻结实际12键，
  不为凑数增加user_id或memory_changes；这不是删除字段。若⑤另有所指，须明确第13字段后另行审核。
- 08部分文字称request_id由④生成，与已确认⑤生成不同；采用⑤生成、④校验透传。
- 08包含允许retry的示例，当前Coordinator仅执行new，本协议不开放自动重跑。
- 未在仓库找到独立的⑤最终前端协议文件/前端代码，不声称已核验外部实现。
- 首轮不提供手动新增记忆、停用/恢复、变化面板、删除会话、延续本次条件、自动恢复、多worker或认证。
- 示例为结构示例，ID、时间与内容不代表真实业务记录，也不保证固定推荐结果。

源码依据：

| 文件/函数 | 已确认事实 |
|---|---|
| src/strategy_recommendation/http_dto.py，ChatResponse、validate_chat_request、project_chat_response | 五字段请求、实际12字段响应与安全白名单 |
| src/strategy_recommendation/chat_turn.py:133 | 推荐、消息、快照及mark_used顺序 |
| src/strategy_recommendation/request_coordinator.py:101，execute | new、completed、retry、complete/fail处理 |
| src/strategy_recommendation/snapshots.py:68/78/130 | v1、legacy和历史投影 |
| src/storage_memory/store.py:120/159/721/773/802/810 | 会话、消息及归属 |
| src/storage_memory/store.py:600/655/697 | list_memories/edit_memory/delete_memory |
| src/storage_memory/store.py:842/932/990 | begin/complete/fail与事务 |
| src/strategy_recommendation/api/app.py、errors.py:24 | 全局CORS工厂、健康及安全错误映射 |
| src/strategy_recommendation/user_guard.py、api/runtime.py:100/125 | 共享用户guard、同步执行和连接关闭 |
| tests/test_snapshots.py、test_snapshot_storage_integration.py | 快照往返、旧格式、反馈状态不在快照 |
| tests/test_request_coordinator_sqlite_integration.py | completed、partial_success、未知登记、needs_recovery |
| tests/test_api_infrastructure.py | 实际两字段健康响应、启动失败、共享资源边界 |

## 2. 通用约定

- 前缀/api/v1；JSON为UTF-8，Content-Type为application/json。
- user/session/turn/memory/message ID为正整数，拒绝bool；JSON不接受数字字符串或浮点数冒充ID。
  Path/Query以正十进制整数表示，由路由严格解析。sid/uid/mid为路径占位符。
- user_id目前是客户端自报身份，不是登录认证；归属校验与CORS不能防止冒充其他user_id。
- request_id由⑤生成，非空字符串，最长128个Python Unicode字符；建议UUID但不强制格式。
  值原样保留。同一操作重发保留ID，新操作使用新ID，失败不得自动换号重新生成。
- strategy只允许no/all/selective；每轮独立传入，没有session默认策略。
- JSON Body拒绝未知键；客户端不得传turn_id、attempt或执行配置。
- 时间为UTC秒级字符串，例如2026-10-23T08:00:00Z；nullable字段保留null。
- 错误仅有安全固定code/message，不透传异常原文、details、context、Prompt或密钥。
- 所有写入口按user_id使用同一非阻塞guard；Coordinator内部获取，外层不得重复加锁。
  同用户不同会话仍互斥，不同用户可并行；获取失败user_busy，不排队或自动重试。

错误示例：

```json
{
  "code": "request_in_progress",
  "message": "当前状态不允许执行此请求。"
}
```

## 3. 聊天

### POST /api/v1/chat

实现状态：已实现；HTTP路由通过Coordinator执行，继续使用现有DTO。
Body五字段必填：user_id:int、session_id:int、request_id:str、strategy:str、message:str。
message非空、最长10000个Python Unicode字符；不trim、不改写。
turn_id由①begin_turn分配，attempt仅后端使用。
请求：

```json
{
  "user_id": 7,
  "session_id": 3,
  "request_id": "chat-7-001",
  "strategy": "no",
  "message": "推荐一部电影"
}
```
成功HTTP 200示例（首次完成与completed查回结构一致）：

```json
{
  "request_id": "chat-7-001",
  "session_id": 3,
  "turn_id": 1,
  "strategy": "no",
  "status": "success",
  "reply": "1. Toy Story：演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
  "recommendations": [
    {
      "movie_id": 1,
      "title": "Toy Story",
      "year": 1995,
      "genres": [
        "Adventure",
        "Animation",
        "Children",
        "Comedy",
        "Fantasy"
      ],
      "reason": "演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
      "used_memory_ids": []
    }
  ],
  "used_memory_ids": [],
  "recommendation_status": "saved",
  "usage_feedback_status": "skipped",
  "write_status": {
    "user_message": "confirmed",
    "candidates": "confirmed",
    "assistant_message": "confirmed",
    "memory_usage": "not_attempted"
  },
  "failed_steps": []
}
```

响应固定12键：

| 字段 | 类型/语义 |
|---|---|
| request_id | str，原请求ID |
| session_id | 正整数，所属会话 |
| turn_id | 正整数，begin_turn分配 |
| strategy | no/all/selective |
| status | DTO类型为success/partial_success/failed；当前Coordinator可返回的业务200为success或助手已保存的partial_success |
| reply | str或null；当前已登记200中为已保存回复 |
| recommendations | 六字段卡片数组，保持顺序，空数组合法 |
| used_memory_ids | 从最终卡片按推荐顺序/单片顺序保序去重，不是全部检索记忆 |
| recommendation_status | not_started/failed/generated/saved；当前已登记200为saved |
| usage_feedback_status | skipped/confirmed/unknown |
| write_status | user_message/candidates/assistant_message/memory_usage，每项not_attempted/confirmed/unknown |
| failed_steps | [{step,code}]，仅现有安全白名单 |

卡片固定movie_id、title、year、genres、reason、used_memory_ids；year可null、genres可[]。
No引用必须为空。卡片存在不表示助手已持久化或反馈成功。不得返回内部三字段推荐替代完整卡片。
不增加memory_changes、user_id、memory_write_result、Memory、Candidate、LLM原始输出或Prompt。

助手保存confirmed、mark_used失败后的HTTP 200例：

```json
{
  "request_id": "chat-7-002",
  "session_id": 3,
  "turn_id": 1,
  "strategy": "all",
  "status": "partial_success",
  "reply": "1. Toy Story：演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
  "recommendations": [
    {
      "movie_id": 1,
      "title": "Toy Story",
      "year": 1995,
      "genres": [
        "Adventure",
        "Animation",
        "Children",
        "Comedy",
        "Fantasy"
      ],
      "reason": "演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
      "used_memory_ids": [
        7
      ]
    }
  ],
  "used_memory_ids": [
    7
  ],
  "recommendation_status": "saved",
  "usage_feedback_status": "unknown",
  "write_status": {
    "user_message": "confirmed",
    "candidates": "confirmed",
    "assistant_message": "confirmed",
    "memory_usage": "unknown"
  },
  "failed_steps": [
    {
      "step": "memory_usage",
      "code": "dependency_error"
    }
  ]
}
```

partial_success时推荐及reply保留，recommendation_status=saved；assistant_message=confirmed，
memory_usage/usage_feedback_status为unknown。前端展示内容并提示反馈未确认，不重新提交整轮。
Mock默认没有实际记忆引用；此例说明核心已有失败能力，不表示Mock会产生历史引用。

| 情形 | HTTP处理 |
|---|---|
| 合法空推荐/无候选且助手和登记成功 | 200 success，recommendations=[] |
| 用户消息/Candidate已保存，后续失败 | fail_turn收尾后返回控制错误，不伪造回滚或200成功 |
| 推荐已生成、助手保存unknown | 不complete；根据fail返回错误或needs_recovery，不把内存卡片当已保存响应 |
| complete回执unknown | 不重跑chat_turn，不盲目fail覆盖，返回安全控制错误 |
| completed | 原样返回已存response，不调用Extractor/搜索/LLM/业务写入 |

底层：validate_chat_request → RequestCoordinator.execute（内部投影response及完成登记）。
禁止绕过Coordinator；禁止重复分配turn_id。所有策略使用当前独立抽取，不以历史补全No请求。
请求指纹为SHA256，含版本、user/session/strategy/原始message与固定execution配置，不含request_id。
相同ID不同内容/策略/会话/配置为冲突。dependency_profile或配置升级可能使旧ID冲突，不能伪造查回兼容性。
登记唯一范围为(user_id,request_id)，不是每个session独立；会话创建ID保存在另一表。
错误：400校验，404 session_not_found，409 request_conflict/request_in_progress/request_needs_recovery/
request_failed/session_ended/user_busy/retry_disabled/stale_attempt，413 response_too_large，503 registration_unknown，
500安全内部错误。完整恢复规则见第7节。

## 4. 会话（以下HTTP路由均已实现）

Session固定六字段：session_id、user_id、started_at、last_active_at、ended_at、turn_count。
turn_count是有消息的轮数，不是已完成推荐次数；结束后仍可读会话与历史。

### POST /api/v1/sessions

Body：user_id:int、request_id:str均必填，不传strategy/旧sid。

```json
{
  "user_id": 7,
  "request_id": "create-7-001"
}
```
成功HTTP 201首次；200重复查回：

```json
{
  "session_id": 3,
  "user_id": 7,
  "started_at": "2026-10-23T08:00:00Z",
  "last_active_at": "2026-10-23T08:00:00Z",
  "ended_at": null,
  "turn_count": 0
}
```
底层：MemoryStore.start_session(user_id,request_id) → get_session(user_id,sid)。
重复ID响应结构相同、session_id相同；详情是当前状态，不承诺last_active_at/turn_count与首次完全一致。
①自动创建用户，只补结束超时旧会话，不自动结束所有活跃会话。
重复创建ID可返回已结束原会话，不重开；新对话需新的创建ID。

实现依据：start_session只返回int，没有duplicate标志；生命周期路由使用运行资源中的公开MemoryStore。
在同一共享user guard内先list_sessions(user_id)记录ID集合（仅user_not_found按空集合处理），
调用start_session(user_id,request_id)，按返回ID是否已在集合中选择200/201，再get_session。
该生命周期方案已实现；仅在单进程单worker、全部写入口共用guard、无外部写入者时可靠。
若不接受此约束，应请①提供原子创建确认，不使用私有SQL或声称跨进程原子区分。

错误：400参数/invalid_value，409 user_busy，503 service_unavailable/registration_unknown或安全500。
幂等：同一次创建操作保留原request_id，结果未知时可人工同ID重试，不自动换ID；共享guard覆盖上述全流程。

### POST /api/v1/sessions/{sid}/end

Path sid为正整数，Body仅user_id:int。

```json
{
  "user_id": 7
}
```
成功HTTP 200：

```json
{
  "session_id": 3,
  "changes": []
}
```
底层：MemoryStore.end_session(user_id,sid)，或同签名StorageAdapter.end_session。
changes来自①真实返回，不是chat的memory_changes。首次没有变更及重复结束均可[]；
有实际变更时元素依据①公开Log结构返回，不伪造事件。首轮不新增变化面板。
归属与结束整理由①同事务完成，服务须持共享用户guard。
错误：400参数错误，404 session_not_found（含非本人），409 user_busy，503/500安全错误。
幂等：重复结束不重复整理；结果未知可人工重复确认，不能假称第一次已回滚或自动继续创建。
结束不是删除，不删除历史，也不允许在旧会话继续新聊天。

### GET /api/v1/sessions

Query user_id必填正整数。

```http
GET /api/v1/sessions?user_id=7
```
成功HTTP 200：

```json
{
  "sessions": [
    {
      "session_id": 3,
      "user_id": 7,
      "started_at": "2026-10-23T08:00:00Z",
      "last_active_at": "2026-10-23T08:00:00Z",
      "ended_at": null,
      "turn_count": 0
    }
  ]
}
```
底层：list_sessions(user_id)，按started_at降序、session_id降序。
已有用户无会话返回[]；不存在用户为user_not_found，不自动创建用户。
错误：400参数错误，404 user_not_found，503/500安全错误。
只读、可重复，不触发超时整理；不保证多个独立GET为同一事务快照。

### GET /api/v1/sessions/{sid}

Path sid，Query user_id必填。

```http
GET /api/v1/sessions/3?user_id=7
```
成功HTTP 200：

```json
{
  "session_id": 3,
  "user_id": 7,
  "started_at": "2026-10-23T08:00:00Z",
  "last_active_at": "2026-10-23T08:00:00Z",
  "ended_at": null,
  "turn_count": 0
}
```
底层：get_session(user_id,sid)。已结束也正常返回ended_at非null，不是删除。
错误：400参数错误，404 session_not_found（含非本人），503/500安全错误。
只读、可重复，不创建会话或改变状态。

### GET /api/v1/sessions/{sid}/messages

Path sid；Query user_id必填，last_n可选正整数。省略即全部，last_n按轮数而非消息条数。

```http
GET /api/v1/sessions/3/messages?user_id=7&last_n=10
```
成功HTTP 200：

```json
{
  "messages": [
    {
      "message_id": 1,
      "session_id": 3,
      "turn_id": 1,
      "role": "user",
      "text": "推荐一部电影",
      "created_at": "2026-10-23T08:00:00Z",
      "strategy": null,
      "snapshot_status": "missing",
      "recommendations": null,
      "status": null,
      "recommendation_status": null,
      "usage_feedback_status": null,
      "write_status": null,
      "failed_steps": null
    },
    {
      "message_id": 2,
      "session_id": 3,
      "turn_id": 1,
      "role": "assistant",
      "text": "1. Toy Story：演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
      "created_at": "2026-10-23T08:00:00Z",
      "strategy": "no",
      "snapshot_status": "complete",
      "recommendations": [
        {
          "movie_id": 1,
          "title": "Toy Story",
          "year": 1995,
          "genres": [
            "Adventure",
            "Animation",
            "Children",
            "Comedy",
            "Fantasy"
          ],
          "reason": "演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
          "used_memory_ids": []
        }
      ],
      "status": null,
      "recommendation_status": null,
      "usage_feedback_status": null,
      "write_status": null,
      "failed_steps": null
    }
  ]
}
```
底层：get_messages(user_id,sid,last_n) → 逐条project_history_message → HTTP投影附加五个null执行状态。
HTTP路由已附加这五个null；project_history_message本身不输出它们，不从消息推断执行状态。
按turn_id，同轮user在assistant前；不改推荐顺序。assistant text为已保存reply，不复制reply字段。
不返回原始meta；不关联私有SQL填充请求状态。
错误：400参数/invalid_value，404 session_not_found，500核心历史字段/投影错误或503服务不可用。
只读、可刷新、结束后可读；处理中可能只有user消息，不能推断整轮已completed。

旧格式响应示例：

```json
{
  "messages": [
    {
      "message_id": 4,
      "session_id": 3,
      "turn_id": 2,
      "role": "assistant",
      "text": "旧推荐理由",
      "created_at": "2026-10-23T08:00:00Z",
      "strategy": "selective",
      "snapshot_status": "legacy",
      "recommendations": [
        {
          "movie_id": 42,
          "reason": "旧推荐理由",
          "used_memory_ids": [
            7
          ]
        }
      ],
      "status": null,
      "recommendation_status": null,
      "usage_feedback_status": null,
      "write_status": null,
      "failed_steps": null
    }
  ]
}
```

legacy可能只有三字段推荐，不编造title/year/genres，不查询电影补齐。
complete且recommendations=[]是合法空快照；missing/unsupported/invalid为recommendations=null，不伪造[]。
user消息strategy=null、snapshot_status=missing、recommendations=null，不代表推荐失败。
created_at原样UTC秒字符串；核心消息字段损坏时安全500，不静默丢弃或重新生成。

### 新建对话顺序

1. 保留旧sid，调用end并等待明确200。
2. 结束失败或未知时提示，不自动创建。结束成功后，以新的创建request_id调用create。
3. 创建超时保留原创建ID；成功后才切换前端session_id。
4. 结束成功但创建失败：旧会话已结束、历史保留，不宣称回滚；创建单独人工重试。
5. end与create不是整组原子事务；前端流程中禁用旧会话发送，不承诺跨客户端无缝原子切换。

## 5. 记忆面板（以下HTTP路由均已实现）

仅列表、编辑、软删除。没有手动新增、停用/恢复、历史版本回滚、变化面板、删除会话或延续本次条件。
Memory按①公开固定字段返回，nullable保留null；示例不表示当前空抽取Mock会创建该偏好。

### GET /api/v1/users/{uid}/memories

Path uid；Query可选status（默认active）、layer、about。

```http
GET /api/v1/users/7/memories?status=active&layer=long&about=self
```
成功HTTP 200：

```json
{
  "memories": [
    {
      "memory_id": 7,
      "user_id": 7,
      "about": "self",
      "layer": "long",
      "type": "genre",
      "value": "comedy",
      "movie_id": null,
      "movie_title": null,
      "movie_year": null,
      "seen": "unknown",
      "sentiment": "like",
      "confidence": 0.7,
      "status": "active",
      "source_text": "我喜欢喜剧",
      "session_id": 3,
      "created_at": "2026-10-23T08:00:00Z",
      "updated_at": "2026-10-23T08:00:00Z",
      "last_used_at": null
    }
  ]
}
```
底层：list_memories(uid,status="active",layer=None,about=None)。
status允许active/expired/forgotten/deleted/all；layer允许short/long/event；
about允许self/partner/child/friend/family/other；省略layer/about为不限制。
按confidence降序、updated_at降序、memory_id；无匹配为[]。
错误：400参数/invalid_value，404 user_not_found，503/500安全错误。
只读、可刷新，只返回该uid；客户端自报身份不等于认证。

### PATCH /api/v1/memories/{mid}

Path mid；Body user_id:int、fields非空对象必填，reason可选字符串。

```json
{
  "user_id": 7,
  "fields": {
    "sentiment": "like"
  },
  "reason": "用户确认当前偏好"
}
```
成功HTTP 200：

```json
{
  "memory": {
    "memory_id": 7,
    "user_id": 7,
    "about": "self",
    "layer": "long",
    "type": "genre",
    "value": "comedy",
    "movie_id": null,
    "movie_title": null,
    "movie_year": null,
    "seen": "unknown",
    "sentiment": "like",
    "confidence": 0.7,
    "status": "active",
    "source_text": "我喜欢喜剧",
    "session_id": 3,
    "created_at": "2026-10-23T08:00:00Z",
    "updated_at": "2026-10-23T08:00:00Z",
    "last_used_at": null
  },
  "change": null
}
```
底层：edit_memory(user_id,mid,fields,reason="用户手动修改")。
仅允许sentiment（like/dislike/want/neutral）、seen（yes/no/unknown）、layer（short/long/event）、
confidence（有限数值0到1，拒绝bool）。不允许value/type/about/status/movie_id等其他字段。
仅active可编辑；具体电影只能event层；层变更导致重复有效记忆时拒绝。
例为无变化编辑，change=null；有变化时为①实际Log对象，不填伪造占位。
错误：400 invalid_field/invalid_value/参数，404 memory_not_found（含非本人），409 not_active/duplicate_memory/user_busy，503/500安全错误。
服务持共享guard，①内部同事务检查归属并更新；不独立预查权限。
同值重复不写日志；无版本号/If-Match，不承诺与其他编辑交错后的无条件重放幂等。

### DELETE /api/v1/memories/{mid}

Path mid；Query user_id必填，reason可选。无DELETE JSON Body。

```http
DELETE /api/v1/memories/7?user_id=7&reason=manual-delete
```
成功HTTP 200：

```json
{
  "memory": {
    "memory_id": 7,
    "user_id": 7,
    "about": "self",
    "layer": "long",
    "type": "genre",
    "value": "comedy",
    "movie_id": null,
    "movie_title": null,
    "movie_year": null,
    "seen": "unknown",
    "sentiment": "like",
    "confidence": 0.7,
    "status": "deleted",
    "source_text": "我喜欢喜剧",
    "session_id": 3,
    "created_at": "2026-10-23T08:00:00Z",
    "updated_at": "2026-10-23T08:00:00Z",
    "last_used_at": null
  },
  "change": null
}
```
底层：delete_memory(user_id,mid,reason="用户手动删除")。
首次软删除status=deleted，change为真实日志；重复删除示例change=null，不重复写日志。
不删除原始消息、历史推荐或日志，不清除历史卡片引用，不表示物理擦除或暂停。
错误：400参数错误，404 memory_not_found（含非本人），409 user_busy，503/500安全错误。
持共享guard执行；未知时可人工查status=all或重试相同删除，不以active列表消失推断物理删除。

## 6. Snapshot与历史持久化审计

A=消息/v1中已保存且可可靠恢复；B=旧格式须兼容解析；C=历史消息未保存，不能恢复；
D=仅内部结果/HTTP或请求登记response中存在。D只有complete_turn成功保存完整response后才有持久化保证。

| 字段 | 消息列/正文 | v1 meta | 旧格式 | 请求登记response | 历史展示规则 |
|---|---|---|---|---|---|
| reply | A：Message.text | 不重复保存 | 文本仍在 | D：保存reply | 展示真实text，不生成新reply |
| recommendations及顺序 | 无独立列 | A：六字段数组及顺序 | B：三字段或完整卡片 | D：保存完整卡片 | 保留顺序；legacy不补资料 |
| turn_id | A：Message.turn_id | 不重复保存 | 同一消息列 | D：response含turn_id；登记表也有分配值 | 原正整数 |
| strategy | 无独立列 | A：strategy | B：合法legacy可恢复 | D：保存strategy；登记表无独立strategy列 | 无法解析则null，不用当前策略推断 |
| status | C | C | C | D：完整response中 | null，不猜success/partial_success |
| recommendation_status | C | C | C | D：完整response中 | null，不从助手存在推断saved |
| usage_feedback_status | C | C | C | D：反馈后complete成功才保存 | null，不从快照/时间戳猜confirmed |
| write_status | C | C | C | D：完整response中 | null，不填一组confirmed或not_attempted |
| failed_steps | C | C | C | D：完整response中 | null，不用[]冒充没有失败 |

- turn_requests.status的in_progress/completed/failed_retryable/failed/needs_recovery是登记状态，
  不等同ChatResponse.status。fail_turn只存单个error_code，不等于完整failed_steps。
- mark_used在助手保存后执行，所以v1快照不包含最终反馈；已经保存的meta不能倒推后续是否成功。
- assistant保存unknown时可能已提交；只展示读到的真实消息，不声称回滚或持久化成功。
- completed response可持久化partial_success/saved/feedback unknown，但Message没有request_id字段，
  当前也没有公开只读请求查询接口，不能假称get_messages会返回该response或最终状态。
- append_message同键同文本保留首次meta；旧meta不会被新v1覆盖，同键不同文本turn_conflict。
  不迁移旧记录，不把duplicate误认新快照保存确认。
- project_history_message返回无五类执行状态；现有HTTP投影附加null，无需修改Snapshot。
- 如未来要历史恢复最终状态，优先另增经归属校验的只读请求查询与明确关联；
  不能向v1 meta直接加键（严格解析会invalid）。Snapshot v2如确需扩展，另轮审批、版本化和测试。

## 7. 控制错误及恢复规则

仅使用实际错误code request_in_progress、request_needs_recovery，不对外混用in_progress/needs_recovery别名。
needs_recovery作为①内部登记状态仍合法，但不是HTTP错误code。
错误Body仅code/message；不添加虚构retryable/recovered字段。

原ID查回在本版仅指同身份、会话、内容、策略、execution配置的POST命中已确认completed并原样返回。
没有GET请求查询/恢复端点。begin_turn可登记new或更新retry attempt，不能作为只读查询。
不允许用浏览器轮询POST进行“查询”，不承诺自动恢复。

| 实际code/情形 | HTTP | 是否安全重试 | 原request_id查回 | 前端下一步 | 后端核查 |
|---|---:|---|---|---|---|
| 已确认completed（不是错误code） | 200 | 可人工同内容POST，不重复业务 | 同内容/配置条件下返回已保存响应 | 展示原结果 | 通常否 |
| invalid_request/missing_request_fields/unknown_request_fields | 400 | 修正后操作，校验阶段无写入 | 不是查询 | 修正输入 | 通常否 |
| invalid_user_id/invalid_session_id/invalid_request_id/invalid_message/invalid_strategy | 400 | 同上 | 同上 | 修正参数 | 通常否 |
| invalid_value/invalid_field | 400 | 仅明确参数拒绝时修正，不能据此猜整轮无副作用 | 依实际失败阶段 | 检查输入 | 聊天阶段可能需要 |
| user_not_found/memory_not_found/session_not_found/request_not_found | 404 | 不盲目重试 | 不绕过归属检查 | 刷新或提示记录不存在 | 归属不明时需要 |
| request_conflict | 409 | 否，不覆盖原内容 | 恢复原始完全相同请求才可能查回completed | 检查ID误复用，新意图才用新ID | 原内容不明时需要 |
| request_in_progress | 409 | 不并发重跑，不接管stale | 完成后人工同POST才可能查回；无只读轮询 | 显示处理中、保留ID | 长时间停留时需要 |
| request_needs_recovery | 409 | 否 | 首轮不能自动查回/重跑LLM | 明确显示需后端核查 | 是 |
| user_busy | 409 | 本次未begin，忙结束后可人工原样重试 | 若原ID已completed可查回 | 提示用户其他操作处理中 | 持续忙时需要 |
| retry_disabled | 409 | 否，已用新attempt做retryable=False收尾，不执行chat_turn | 不是completed路径 | 检查已有历史，不自动换号 | 是 |
| registration_unknown | 503 | 否，不重跑、不盲目fail | 后端确认completed后可人工同POST | 显示登记结果未知、保留ID | 是 |
| session_ended | 409 | 不在旧会话重新生成 | 旧completed仍可查回，新请求拒绝 | 可读历史，新意图才新建 | 状态异常时需要 |
| stale_attempt | 409 | 否 | 不推断当前终态 | 停止重复操作 | 是 |
| invalid_stored_response | 500 | 否，不重新生成覆盖 | 原response未通过当前DTO/身份校验 | 显示数据需核查 | 是 |
| request_failed | 409 | 否，原ID不会自动执行 | 不是completed | 查看已有消息，确认副作用 | 通常需要 |
| request_state_invalid | 409 | 否 | 不推断已完成或可重跑 | 停止并核查状态 | 是 |
| not_active/duplicate_memory | 409 | 不自动编辑 | 不涉及聊天查回 | 刷新面板，修正操作 | 通常否 |
| turn_conflict | 409 | 否，不覆盖消息 | 不能当completed | 保留历史核查轮次 | 是 |
| response_too_large | 413 | 不自动重跑或客户端截断response | 助手可能已保存 | 后端检查保存状态 | 是 |
| assistant_message_missing | 500 | 否 | 不声称已保存响应 | 核查调用顺序 | 是 |
| invalid_chat_result/chat_turn_error/chat_turn_failed | 500 | 否，不自动换号 | fail收尾不等于无副作用 | 显示失败、保留ID | 是 |
| service_unavailable | 503 | 只读/健康可人工重试；聊天不能据此重跑 | 依真实请求状态 | 运行模式显示未知 | 持续时需要 |
| internal_error | 500 | 否，不猜写入状态 | 先核查 | 通用错误，不显示内部内容 | 是 |
| not_found/method_not_allowed | 404/405 | 修正路径/方法 | 不是请求状态 | 检查API base URL/接口实现 | 通常否 |

创建/结束的未知回执须按其独立幂等规则人工确认，不能与聊天整轮重跑混为一谈。
不开放自动恢复、stale接管或自动request_id重置。需要自动恢复时另行确认只读查询和恢复能力。

## 8. Mock模式与健康

### GET /api/v1/health

已实现；无user_id/Body。lifespan成功后HTTP 200，实际只有两字段：

```json
{
  "status": "ok",
  "dependency_mode": "mock"
}
```

底层为runtime.ready/runtime.dependencies.mode；无业务写入，不泄露路径/密钥/原始异常。
未初始化/已关闭返回503：

```json
{
  "code": "service_unavailable",
  "message": "状态尚未确认，请勿自动重新生成。"
}
```

健康失败、未知格式或网络失败时，前端显示“模式未知”，不默认真实LLM。
健康GET只读可人工重试；CORS Origin正确时允许浏览器读到正常响应。
当前dependency_mode仅标识注入bundle，不提供单独组件身份。
建议目标status/mode/extractor/recommender四字段尚未实现，不冒充当前Schema；若采用须另行改health与测试。
Mock/正式模式切换不改变聊天12字段/六字段卡片；dependency_profile应真实固定，变更会影响请求指纹。

## 9. 运行与联调

### 环境与当前入口

实际venv：D:\ai_memory_projects.venvs\agent-memory-api；基于E:\python，include-system-site-packages=false。
任务列出的两条venv字符串字面相同，不能当成两个环境；不是D:\ai_memory_projects\.venvs\agent-memory-api。
版本：FastAPI 0.161.1、Starlette 1.9.0、Pydantic 2.14.1、Uvicorn 0.54.0、HTTPX 0.28.1、pytest 8.4.2。
TestClient有HTTPX弃用警告，不等于依赖冲突；本轮不安装或修改依赖。

create_app(config,*,movie_module=None,dependencies=...)需要显式AppConfig；无模块级app或无参数CLI入口。
不能直接对该函数使用无参数--factory启动。AppConfig没有host/port字段，监听由Uvicorn参数配置。

### 可执行启动示例（未留下常驻服务）

下面127.0.0.1:8000只是本地建议验证地址，不是已运行服务或已确认生产地址。
确认前端Origin为http://127.0.0.1:8765，必须显式配置；AppConfig默认不放行Origin。
此示例创建新的独立记忆运行库，不使用旧redial.db；可访问本文全部10个已实现路由。

```powershell
Set-Location D:\agent-memory
$venvPython = 'D:\ai_memory_projects.venvs\agent-memory-api\Scripts\python.exe'
$env:AGENT_MEMORY_DB = 'D:\ai_memory_projects\runtime\agent-memory-http.sqlite3'
$env:AGENT_API_HOST = '127.0.0.1'
$env:AGENT_API_PORT = '8000'
& $venvPython -c 'import os,sys; from pathlib import Path; sys.path.insert(0,"src"); import uvicorn; from strategy_recommendation.api.app import create_app; from strategy_recommendation.api.config import AppConfig; from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCY_PROFILE; from strategy_recommendation.request_coordinator import ExecutionConfig; root=Path.cwd(); memory=Path(os.environ["AGENT_MEMORY_DB"]).resolve(); memory.parent.mkdir(parents=True,exist_ok=True); config=AppConfig(memory_db_path=memory,movie_db_path=root/"data"/"movie_matching"/"redial_v33.db",execution=ExecutionConfig(10,31,5,10,MOCK_DEPENDENCY_PROFILE),cors_origins=("http://127.0.0.1:8765",),workers=1); uvicorn.run(create_app(config),host=os.environ["AGENT_API_HOST"],port=int(os.environ["AGENT_API_PORT"]),workers=1)'
```

另开终端人工健康验证：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/health'
```

启动后可创建会话、发送Mock聊天、读取历史及操作已有记忆。空抽取Mock不会自动创建记忆；未知路径仍返回安全404。
只允许单进程单worker，不用reload或多副本共享记忆库；配置校验无法检查启动器真实进程数。
服务关闭应等待同步执行及收尾，不能让旧后台写入继续同时启动新retry。

### 前端API base URL与CORS

- Origin为http://127.0.0.1:8765；localhost与127.0.0.1不同，改主机/端口需确认配置。
- credentials=false；fetch使用credentials:'omit'。允许GET/POST/PATCH/DELETE和Content-Type，OPTIONS交中间件。
- 在8765页面fetch('/api/v1/...')会发给8765前端服务器，不会自动转发8000。
- ⑤从显式API_BASE_URL构造URL，或自行配置开发代理；仓库内未发现已验证的前端代理。
- CORS不是认证，不能限制非浏览器客户端冒充user_id。

```javascript
const API_BASE_URL = 'http://127.0.0.1:8000'; // 示例，按后端真实监听地址配置
const response = await fetch(new URL('/api/v1/health', API_BASE_URL), { credentials: 'omit' });
```

## 10. 当前实现清单与后续边界

| 能力 | 当前状态 |
|---|---|
| 共享用户guard、Coordinator内部获取 | 已实现；会话和记忆写入口共用同一注册表 |
| 配置、lifespan、独立连接、固定MovieAdapter缓存 | 已实现 |
| 两字段health、全局CORS、安全错误 | 已实现；允许Origin下包括未预期500均附加CORS头，未留下常驻服务 |
| Mock Extractor/Recommender、Validation、v1快照 | 已通过HTTP及临时SQLite验证，非真实LLM |
| chat/sessions/messages/memories业务路由 | 全部已实现，详见下列10路由清单 |
| 创建201/重复200服务 | 已实现，使用第4节受共享guard保护的单worker方案 |
| 历史HTTP五个null状态 | 已实现HTTP投影，未改变Snapshot |
| 四字段health | 未实现，不替换当前两字段 |
| 认证、自动恢复、专用请求GET、多worker | 首轮不提供 |

guard复核：Coordinator、会话创建/结束和记忆编辑/删除使用同一user_guard注册表。
不能复制注册表、创建独立锁实例或在Coordinator外套同用户非重入guard。
该保证不覆盖绕过HTTP/guard的外部写入者，也不是跨进程锁。
读接口不拿写guard，不自动触发状态整理；多个独立GET没有强一致整体快照保证。

当前10个路由均已实现：

| HTTP方法 | 路径 | 状态 |
|---|---|---|
| GET | /api/v1/health | 已实现 |
| POST | /api/v1/chat | 已实现 |
| POST | /api/v1/sessions | 已实现 |
| POST | /api/v1/sessions/{sid}/end | 已实现 |
| GET | /api/v1/sessions | 已实现 |
| GET | /api/v1/sessions/{sid} | 已实现 |
| GET | /api/v1/sessions/{sid}/messages | 已实现 |
| GET | /api/v1/users/{uid}/memories | 已实现 |
| PATCH | /api/v1/memories/{mid} | 已实现 |
| DELETE | /api/v1/memories/{mid} | 已实现 |

后续仅在另行授权后接入③正式依赖或扩展功能，不改变本版12字段聊天及两字段health契约。
CORS包裹完整FastAPI ASGI调用，覆盖ServerErrorMiddleware产生的安全500；
仅允许配置Origin，credentials=false，无Origin请求仍正常处理。
历史meta为合法JSON但快照语义无效时安全降级；meta本身不是合法JSON时，①读取解析失败，
该次历史请求可能整体返回安全500 internal_error，不伪造空历史、不迁移原数据。


## 14A-5 实现状态补充（不改变v1.0契约）

四个会话HTTP接口已实现：POST /api/v1/sessions、POST /api/v1/sessions/{sid}/end、
GET /api/v1/sessions、GET /api/v1/sessions/{sid}。聊天及消息历史接口保留14A-4实现。
创建201/重复200采用第4节已约定方案：共享user guard内list_sessions记录已有ID，
调用start_session(user_id,request_id)后按返回ID区分；仅user_not_found按空集合处理。
此判断不依赖进程内幂等缓存，幂等记录仍由SQLite持久化。仅保证单进程单worker、
无绕过guard的外部写入者；若部署范围扩大，需要①原子创建确认能力。
创建和结束共用Coordinator的guard注册表，聊天路由不在外层再次加锁。
结束不删除历史；重复创建ID可返回已结束的原会话。GET不触发超时整理。
启动仍采用14A-4_runbook.md配置；现可用创建HTTP接口替代手工Python建立会话。
记忆面板HTTP已在14A-6实现；真实LLM、认证、多worker及自动恢复仍未实现。


## 14A-6 实现状态补充（不改变v1.0契约）

第5节三个首轮记忆面板HTTP已实现：GET /api/v1/users/{uid}/memories、
PATCH /api/v1/memories/{mid}、DELETE /api/v1/memories/{mid}。
列表直接使用①公开筛选和排序，无写入；返回公开Memory字段白名单。
编辑仅接收sentiment/seen/layer/confidence，有限confidence范围0到1且拒绝bool。
编辑及删除在共享user guard中调用①事务内归属检查，聊天仍只在Coordinator内加锁。
删除由Query传user_id及可选reason，软删除并保留消息和日志；重复删除change=null。
使用现有安全错误映射，不透传异常原文。启动与操作示例见14A-6_runbook.md。
手动新增、停用恢复、变化面板HTTP、认证、多worker和真实LLM仍不在本阶段范围。
