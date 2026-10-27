# ⑤前端14A联调交付指南

适用基线：`5fda76be5792eb9fd86342620e7963560e022869`，分支`feat/strategy-recommendation`。
日期：2026-10-23。本文面向⑤使用已实现接口，不增加或修改HTTP契约。

## 1. 当前能力与Mock标识

14A已实现健康、聊天、会话生命周期、消息历史及首轮记忆面板，共10个HTTP路由。
消息、请求登记、会话及记忆使用①真实SQLite；电影查询使用②MovieAdapter和v3.3电影库。
抽取和推荐使用离线Mock，**不是③真实模型能力**：

- MockExtractor返回合法空抽取，不会从聊天自动新增记忆。
- MockRecommender按实际电影候选顺序给出推荐，理由明确标注“演示推荐”。
- 默认推荐的used_memory_ids为空；切换策略不会让Mock突然具备真实个性化能力。
- 现有Validation、快照、请求登记及三策略流程仍执行。

`GET /api/v1/health`成功200的实际结构只有两字段，来源：正式协议第8节：

```json
{
  "status": "ok",
  "dependency_mode": "mock"
}
```

健康失败、网络失败或格式未知时显示“运行模式未知”；不要默认真实LLM已连接。
没有mode/extractor/recommender四字段health版本。

## 2. Windows PowerShell启动

以下命令供启动后端的同学执行；⑤通过HTTP联调，**不直接访问SQLite**。
启动前由操作者明确填写批准的独立venv路径；不要扫描个人目录自动寻找环境。
不向全局Python安装依赖；环境不存在或pip check失败时联系④，不自行更改依赖范围。
依赖声明为仓库根目录requirements-api.txt和requirements-api-dev.txt。
已验证版本：FastAPI 0.161.1、Starlette 1.9.0、Pydantic 2.14.1、Uvicorn 0.54.0、HTTPX 0.28.1、pytest 8.4.2。

在PowerShell终端A执行。先将<approved-venv-python>替换为批准解释器的绝对路径，
将<approved-memory-db-path>替换为独立记忆库绝对路径；占位符不能原样执行。
地址、端口和其他执行参数沿用正式协议第9节示例，HTTP契约未改变：

```powershell
Set-Location D:\agent-memory
$venvPython = '<approved-venv-python>'
if (-not (Test-Path -LiteralPath $venvPython)) { throw '请先由④确认独立venv环境。' }
& $venvPython -m pip check
if ($LASTEXITCODE -ne 0) { throw '依赖检查失败，停止启动。' }
$env:AGENT_MEMORY_DB = '<approved-memory-db-path>'
$env:AGENT_API_HOST = '127.0.0.1'
$env:AGENT_API_PORT = '8000'
@"
import os, sys
from pathlib import Path
import uvicorn
sys.path.insert(0, 'src')
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCY_PROFILE
from strategy_recommendation.request_coordinator import ExecutionConfig
root = Path.cwd()
memory = Path(os.environ['AGENT_MEMORY_DB']).resolve()
memory.parent.mkdir(parents=True, exist_ok=True)
config = AppConfig(
    memory_db_path=memory,
    movie_db_path=root / 'data' / 'movie_matching' / 'redial_v33.db',
    execution=ExecutionConfig(10, 31, 5, 10, MOCK_DEPENDENCY_PROFILE),
    cors_origins=('http://127.0.0.1:8765',),
    workers=1,
)
uvicorn.run(create_app(config), host=os.environ['AGENT_API_HOST'],
            port=int(os.environ['AGENT_API_PORT']), workers=1)
"@ | & $venvPython -
```

这里**显式设置**API端口为8000，来源是既有启动示例，不是探测到的当前监听端口。
如果④使用了不同AGENT_API_PORT，以实际启动配置和Uvicorn监听输出为准，同步修改前端API_BASE_URL。
不能因为浏览器打开了8765就认定后端也在8765。本文生成时未启动常驻服务。

记忆运行库与电影库必须不同，不把根目录旧redial.db或电影库配置为记忆库。
不要求执行14A-4中可选的后台手工建会话步骤，现已支持创建会话HTTP。
应用工厂需要AppConfig，不能直接双击app.py或无参数使用create_app --factory。
保持终端A运行；只启动一个进程、一个worker，不用reload或多个副本共享记忆库。
服务启动失败时先检查路径、环境和终端错误，不向前端暴露内部异常信息。

## 3. API Base URL与CORS

- 已确认前端Origin：`http://127.0.0.1:8765`。
- API Base URL：后端的实际监听地址。仅当采用上节配置时，为`http://127.0.0.1:8000`。
- localhost与127.0.0.1不是同一Origin；协议、主机或端口变化都需确认白名单。
- CORS credentials=false；fetch使用`credentials: 'omit'`，不发送身份Cookie。
- 允许GET、POST、PATCH、DELETE和Content-Type；OPTIONS预检由中间件处理。
- 全局CORS覆盖允许Origin下的安全500；不允许Origin不会获得授权跨域读取响应头。
- CORS及user_id归属检查都不是身份认证。

来源：正式协议第9节。下面8000仅对应上节启动配置：

```javascript
const API_BASE_URL = 'http://127.0.0.1:8000'; // 必须与实际后端监听地址一致
const response = await fetch(new URL('/api/v1/health', API_BASE_URL), {
  credentials: 'omit'
});
const health = await response.json();
```

8765页面中的`fetch('/api/v1/chat')`会请求8765前端服务器，不会自动转到8000。
所有后端请求应从API_BASE_URL构造，或由⑤明确配置开发代理；当前交付不包含已验证的前端代理。
后端根路径没有聊天网页，`/docs`也未开放；用health验证后端，而不是访问API根路径看页面。

## 4. 十个HTTP路由总览

下表与正式协议及已实现路由一致；所有ID为正整数。JSON拒绝bool、数字字符串或浮点数冒充ID。
Path/Query使用正十进制整数；JSON Body拒绝未知键。

| HTTP方法 | 路径 | 请求位置 | 成功响应 | 成功码 |
|---|---|---|---|---|
| GET | /api/v1/health | 无身份参数 | status、dependency_mode | 200 |
| POST | /api/v1/chat | Body五字段，见第5节 | 固定12字段 | 200 |
| POST | /api/v1/sessions | Body user_id、request_id | 六字段Session | 首次201，重复200 |
| POST | /api/v1/sessions/{sid}/end | Path sid；Body user_id | session_id、changes | 200 |
| GET | /api/v1/sessions | Query user_id | sessions数组包装 | 200 |
| GET | /api/v1/sessions/{sid} | Path sid；Query user_id | 六字段Session | 200 |
| GET | /api/v1/sessions/{sid}/messages | Path sid；Query user_id、可选last_n | messages数组包装 | 200 |
| GET | /api/v1/users/{uid}/memories | Path uid；可选Query status、layer、about | memories数组包装 | 200 |
| PATCH | /api/v1/memories/{mid} | Path mid；Body user_id、fields、可选reason | memory、change | 200 |
| DELETE | /api/v1/memories/{mid} | Path mid；Query user_id、可选reason | memory、change | 200 |

PATCH和DELETE不是创建记忆入口。结束会话不是删除会话。

## 5. 聊天请求、12字段响应与推荐卡片

来源：正式协议第3节。每次请求只发送这五个字段：

```json
{
  "user_id": 7,
  "session_id": 3,
  "request_id": "chat-7-001",
  "strategy": "no",
  "message": "推荐一部电影"
}
```

- session_id必须替换为创建/列表接口实际返回值，不能假定始终为3。
- request_id由前端生成，非空且最长128个Python Unicode字符；建议UUID，不强制格式。
- message非空，最长10000个Python Unicode字符，不自动trim或改写。
  JavaScript字符串length按UTF-16计数；前端字符计数需要覆盖Unicode字符，而后端校验是最终依据。
- 不发送turn_id、attempt、候选数量、seed、k、温度等后端执行参数。
- 只发送当前轮消息，不把页面历史串到message中补上下文。

成功响应示例直接复用正式协议，不承诺启动后固定推荐同一电影：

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

固定12字段：

| 字段 | 前端规则 |
|---|---|
| request_id | 关联原操作；不要生成替代ID覆盖未知状态 |
| session_id | 当前会话ID |
| turn_id | 后端分配的轮次，不由前端自增提交 |
| strategy | no/all/selective，展示本轮实际策略 |
| status | success/partial_success/failed；当前聊天业务200为success或助手已保存的partial_success |
| reply | 字符串或null；展示返回的实际内容 |
| recommendations | 六字段卡片数组；保留原顺序，空数组合法 |
| used_memory_ids | 实际引用的保序去重集合，不是全部检索记忆 |
| recommendation_status | not_started/failed/generated/saved；当前已登记业务200为saved |
| usage_feedback_status | skipped/confirmed/unknown，不能把unknown改成confirmed |
| write_status | user_message、candidates、assistant_message、memory_usage；各为not_attempted/confirmed/unknown |
| failed_steps | 安全step/code数组；不要展示原始内部对象 |

卡片固定六字段：movie_id:int、title:str、year:int或null、genres:list[str]、reason:str、used_memory_ids:list[int]。
year=null显示年份未知，genres=[]按缺失类型展示；不编造导演、海报、演员或时长。
聊天响应没有user_id、memory_changes、Memory/Candidate、原始LLM输出或Prompt字段。
卡片非空不能单独证明持久化/使用反馈成功，以实际状态为准。

## 6. 会话创建、201/200和新建对话

来源：正式协议第4节。创建请求：

```json
{
  "user_id": 7,
  "request_id": "create-7-001"
}
```

首次HTTP 201，使用同一user_id/request_id再次提交为200，两种响应结构相同：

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

前端在两种成功码下都读取session_id。重复查回的是当前详情，last_active_at、turn_count不保证始终等于首次。
创建幂等由SQLite持久化，不依赖浏览器或后端进程缓存。重复创建ID可以返回已结束的原会话，不会重开。
创建新意图才使用新创建ID；创建结果未知时保留原ID，按正式协议人工确认，不能自动换ID产生第二个会话。

列表请求`GET /api/v1/sessions?user_id=7`，返回sessions数组；按started_at降序、session_id降序。
详情请求`GET /api/v1/sessions/3?user_id=7`，返回同样六字段Session；替换实际sid。
turn_count是有消息的轮数，不是已完成推荐数。ended_at非null的会话仍可查看详情和历史。

结束请求`POST /api/v1/sessions/3/end`，Body来源：正式协议第4节：

```json
{
  "user_id": 7
}
```

HTTP 200响应来源：正式协议第4节：

```json
{
  "session_id": 3,
  "changes": []
}
```

changes是①真实结束整理结果，不是聊天memory_changes。首次无变化和重复结束都可能为[]。
重复结束不重复应用记忆变化；不删除消息、记忆历史或推荐快照。

“新建对话”的顺序：禁用旧会话发送 → 结束旧会话并确认成功 → 用新的创建request_id创建 → 成功后切换sid。
结束失败/结果未知时不自动创建；结束成功但创建失败时，旧会话已结束，不声称回滚，创建单独确认。
结束和创建不是整组原子事务。

## 7. request_id幂等、冲突与发送状态

- 聊天登记唯一范围为(user_id,request_id)，跨session也不能复用同一聊天ID。
- 同一有效请求重发必须保留原user_id、session_id、strategy、message和request_id。
- 已确认completed直接返回保存的完整响应，不重复抽取、电影搜索或推荐生成。
- 相同ID改动message、strategy、session或服务器执行配置可返回request_conflict；不覆盖原记录。
- 创建会话的request_id保存在独立的创建记录中，不把它当作聊天登记ID；前端为每个新操作单独生成ID更清晰。
- 模型profile或执行配置升级也可能导致旧聊天ID冲突，前端不能自行改配置伪造查回。
- 当前没有只读请求结果查询/恢复接口；不要用循环POST作状态轮询。
- 正在处理或结果未知时保留原请求和ID；网络失败、超时或用户取消等待不证明后端未写入。
- 不设置自动换request_id重试、自动重跑、stale接管或后台并发发送。
- 用户写入操作跨会话共享锁；前端应防止同一用户连点发送、结束、创建和面板修改。
  user_busy表示本次没有进入执行，不表示另一个操作已失败。

## 8. 三策略逐轮切换

每轮POST /api/v1/chat显式选择`no`、`all`或`selective`；没有会话默认策略。
同一会话下一轮可以切换。每个新轮次使用新的聊天request_id，不能把旧ID配上新策略再次发送。

- no：不把历史记忆送入推荐，used_memory_ids为空；不读取历史消息补本轮请求。
- all：使用该轮选中的全部有效记忆；实际使用引用经校验后才反馈。
- selective：按本轮current_request检索相关记忆，默认k=10，执行参数由服务器固定。

策略切换不清空或重置SQLite记忆；同一共享会话顺序切换适合交互演示，不是隔离的公平配对实验。
Mock推荐当前总是不引用记忆，三策略输出相近不表示真实模型策略已经评测通过。

## 9. 历史消息与null执行状态展示

请求`GET /api/v1/sessions/3/messages?user_id=7`；可加last_n正整数，按轮数而非消息条数取最近窗口。
来源：正式协议第4节完整历史响应：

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

保留消息顺序和卡片顺序，使用message_id作为已保存消息标识，assistant的text就是保存的reply。
历史没有独立reply字段，不重新调用推荐或电影查询补内容。

历史五项执行状态固定为null：status、recommendation_status、usage_feedback_status、write_status、failed_steps。
前端应显示“历史执行状态未记录/未知”，或不显示该状态区域；不能填success、confirmed或[]。
即使当时聊天为partial_success，单凭历史消息也不能恢复最终状态。

| snapshot_status | 展示规则 |
|---|---|
| complete | 按完整六字段卡片展示；recommendations=[]是已保存的合法空推荐 |
| legacy | 仅展示实际恢复的信息；可能只有movie_id/reason/used_memory_ids，不编造title/year/genres |
| missing | 无助手快照；recommendations=null，不伪装成已确认空推荐 |
| unsupported | 未支持版本，不自行解读或重建推荐 |
| invalid | 快照结构无效，提示无法恢复卡片，不重新生成 |

user消息不伪造strategy或推荐。已结束会话仍可读取历史。
合法JSON但快照语义无效会安全降级；若数据库meta本身不是合法JSON，该次历史读取可能整体返回安全500。
遇到此情况保留界面已有内容并提示后端核查，不宣称历史为空，不修改原记录。

## 10. 记忆面板：列表、编辑、软删除

来源：正式协议第5节及14A-6_runbook.md。⑤只调用HTTP，不读取或修改SQLite。

### 列表

`GET /api/v1/users/7/memories?status=active&layer=long&about=self`

- status默认active，支持active/expired/forgotten/deleted/all。
- layer可选short/long/event，about可选self/partner/child/friend/family/other；省略即不限制。
- 保留后端confidence降序、updated_at降序、memory_id顺序。
- 已有用户无匹配时返回合法空数组；未知用户返回user_not_found/404。

正式协议的非空响应示例；不表示空抽取Mock会产生这条记忆：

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

### 编辑

`PATCH /api/v1/memories/7`；替换实际mid。正式协议请求与无变化响应示例：

```json
{
  "user_id": 7,
  "fields": {
    "sentiment": "like"
  },
  "reason": "用户确认当前偏好"
}
```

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

仅允许sentiment（like/dislike/want/neutral）、seen（yes/no/unknown）、layer（short/long/event）、
confidence（有限数值0到1，拒绝bool），fields必须非空；reason为可选字符串。
仅active可编辑，具体电影仅允许event层。value、type、about、status、movie_id等不能直接修改。
有变化时change是实际日志；同值编辑change=null，不新增日志。没有版本号/If-Match或自动冲突合并。

### 软删除

`DELETE /api/v1/memories/7?user_id=7&reason=manual-delete`

身份及reason使用Query，reason含中文时用URLSearchParams或encodeURIComponent编码，不用DELETE JSON Body。
reason可省略，默认“用户手动删除”。正式协议重复删除的响应示例：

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

首次软删除change为真实日志；已经deleted时再次删除change=null，不重复写日志。
删除后从默认active列表消失，但可在status=deleted/all查询；不是物理擦除或停用。
不修改历史消息、日志或历史推荐卡片引用。跨用户/不存在记忆统一memory_not_found/404。
编辑/删除成功后可重新读取列表；未知错误时不要乐观宣称数据库已回滚。

## 11. 错误码与前端处理

错误格式来源：正式协议第2节，仅code和message：

```json
{
  "code": "request_in_progress",
  "message": "当前状态不允许执行此请求。"
}
```

根据HTTP状态和code处理，不用message字符串做业务分支。不要向用户展示内部路径、Prompt或堆栈。

| HTTP | code/情形 | 前端建议 |
|---|---|---|
| 400 | invalid_request/missing_request_fields/unknown_request_fields | 检查Body字段或JSON，不补传turn_id/执行参数 |
| 400 | invalid_user_id/invalid_session_id/invalid_request_id/invalid_message/invalid_strategy | 修正明确非法输入，不猜测已登记请求可重放 |
| 400 | invalid_value/invalid_field | 修正筛选或编辑字段；不能据此推断整轮无副作用 |
| 404 | user_not_found/memory_not_found/session_not_found/request_not_found | 提示记录不存在；不绕过归属检查 |
| 404/405 | not_found/method_not_allowed | 检查API_BASE_URL、路径及方法 |
| 409 | request_conflict | 保留原请求；不要覆写或自动换号。仅新意图使用新ID |
| 409 | request_in_progress | 显示处理中、保留ID，不并发重跑或POST轮询 |
| 409 | request_needs_recovery | 停止重试，提示后端核查 |
| 409 | user_busy | 提示同用户其他操作处理中；忙结束后可人工原样重试，不自动循环 |
| 409 | retry_disabled/request_failed | 不重跑；查看已有历史并核查副作用，不自动换号 |
| 409 | stale_attempt/request_state_invalid/turn_conflict | 停止操作，交后端核查 |
| 409 | session_ended | 旧会话可查看历史；新意图创建新会话，不在旧sid重新生成 |
| 409 | not_active/duplicate_memory | 刷新记忆面板、修正操作，不自动编辑 |
| 413 | response_too_large | 不重跑、不由前端截断后端响应，交后端核查 |
| 500 | invalid_stored_response/assistant_message_missing | 不重新生成或覆盖，交后端核查 |
| 500 | invalid_chat_result/chat_turn_error/chat_turn_failed/internal_error | 保留请求ID及已显示内容，不能声称无副作用或回滚 |
| 503 | registration_unknown | 登记结果未知；不得自动换号或重跑，后端确认状态 |
| 503 | service_unavailable | 健康/只读可人工重试；聊天是否可重试取决于真实登记状态 |
| 无可靠HTTP响应 | 网络异常/超时/取消等待（不是后端code） | 状态未知，保留原请求，禁止自动换ID重提 |

只有已确认completed，且身份、会话、内容、策略与execution配置一致时，人工同POST才可直接返回原响应。
这不是专门的查询接口，不允许用begin_turn或POST循环轮询。
创建/结束/删除按各自幂等语义人工确认，不能与聊天整轮重跑混为一谈。

### partial_success不是普通失败

来源：正式协议第3节，助手已保存但使用反馈失败的响应：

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

展示保留的reply和推荐，同时提示“记忆使用反馈未确认”。recommendation_status保持saved，
assistant_message为confirmed，memory_usage和usage_feedback_status为unknown；不重新发送整轮聊天。
默认Mock没有实际引用，这个示例用于正确处理协议与核心已有能力，不保证正常Mock会触发该场景。
推荐已生成但助手写入unknown时，Coordinator不会把内存卡片当成已登记成功响应返回，
前端按对应控制错误处理，不凭历史存在或卡片存在推断completed。

## 12. Mock模式最小联调流程

1. 后端按第2节启动；确认实际API Base URL。
2. ⑤页面从http://127.0.0.1:8765访问；health明确返回dependency_mode=mock。
3. 创建会话；记录实际sid与创建request_id；首次201，同ID重复200且sid相同。
4. 发送五字段no请求；保存这次完整payload和聊天request_id，检查12字段及六字段卡片。
5. 仅在已确认本次完成后人工原样重复POST，响应相同，不追加第二轮内容。
6. 读取历史；确认顺序、卡片一致，五类执行状态为null。
7. 查询记忆；新用户在空抽取Mock下通常为空，不把空列表当错误。
8. 用新request_id分别发送all/selective轮次，检查逐轮策略展示；不要求Mock推荐有差异。
9. 结束会话后读取历史；确认历史仍在。旧sid不再发送新聊天。
10. 有④提供的授权测试记忆时再验证编辑/软删除；没有记忆时只验空态，不伪造记忆或直写数据库。

PowerShell终端B可验证最小主链路；仅当终端A采用第2节8000配置时使用以下base。
示例沿用协议/runbook的参数和步骤，sid、request_id由实际创建结果或本次操作生成；任何错误停止后续步骤。

```powershell
$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod -Uri "$base/api/v1/health"
$createBody = @{user_id=7;request_id=[guid]::NewGuid().ToString()} | ConvertTo-Json
$session = Invoke-RestMethod "$base/api/v1/sessions" -Method Post -ContentType 'application/json' -Body $createBody
$sid = $session.session_id
$payload = @{user_id=7;session_id=$sid;request_id=[guid]::NewGuid().ToString();strategy='no';message='推荐一部电影'} | ConvertTo-Json
$bytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
Invoke-RestMethod "$base/api/v1/chat" -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes
# 仅在上一条已明确成功后，人工验证原样completed查回；保持同一bytes，不生成新ID。
Invoke-RestMethod "$base/api/v1/chat" -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes
Invoke-RestMethod "$base/api/v1/sessions/${sid}/messages?user_id=7"
Invoke-RestMethod "$base/api/v1/users/7/memories"
Invoke-RestMethod "$base/api/v1/sessions/${sid}/end" -Method Post -ContentType 'application/json' -Body '{"user_id":7}'
Invoke-RestMethod "$base/api/v1/sessions/${sid}/messages?user_id=7"
```

检查201/200及预检详情可用浏览器开发者工具Network；不要把所有2xx都误写成首次201。
不要启动旧的演示后端代替本次API：以本文health、路由、五字段请求及12字段响应作为联调识别依据。

## 当前状态（14B-3P，2026-10-27）

③最终批准提交为319ab0fcc77953d7f890bc125fe75036278d949e，Candidate采用v0.6。
③与④SafePost已完成受控离线绑定；默认仍为Mock，尚未进行真实API、
TLS握手、Uvicorn或供应商联调。当前实现依据为BOUND_SAFE_PROVIDER.md、
api/transport_binding.py和api/fixed_source_provider.py，不是旧计划。

## 13. 尚未提供的功能与已知限制

- ③批准源码与④SafePost已完成离线绑定；默认仍为Mock，真实API尚未联调。Real需后端显式配置与独立凭据/网络授权，不是前端开关。
- 无认证登录；user_id为客户端自报值，参数及归属检查不能防冒充。
- 无多worker/多副本保证、自动重试、崩溃恢复、stale接管或只读请求结果查询接口。
- 无手动新增、停用/恢复、变化面板、记忆版本回滚、删除会话或“延续本次条件”接口。
- 同用户所有写入口非阻塞互斥；不同用户允许并行；读接口不保证跨多个GET形成同一事务快照。
- 创建201/200判断限单进程单worker、全部写入口共用guard、没有外部写入者的部署范围。
- 电影库进程内路径固定，不在请求期间重配；记忆库与电影库独立。
- 历史消息不是完整请求结果恢复；反馈结果未知不能从快照猜测。
- TestClient存在HTTPX弃用警告，当前验证组合通过；这不是要求⑤升级或安装其他依赖。

## 14. 权威关系、来源及核对差异

本指南是⑤操作入口，不替代或修改[HTTP_API_v1.0.md](HTTP_API_v1.0.md)。
请求/响应字段、错误码及恢复规则以正式协议为准；如出现新差异，先记录并协调，不在前端猜测补字段。
所有JSON请求和响应示例直接复用正式协议；它们是结构示例，不是固定输出或真实用户记录。
命令、路径、Origin、8000端口配置来自既有正式协议/runbook，运行时仍以实际配置为准。

来源：

- [HTTP_API_v1.0.md](HTTP_API_v1.0.md)：正式五字段请求、12字段响应、十路由与保守恢复规则。
- [14A-4_runbook.md](14A-4_runbook.md)：启动方式、聊天与历史验证。
- [14A-5_runbook.md](14A-5_runbook.md)：会话创建/结束和201/200。
- [14A-6_runbook.md](14A-6_runbook.md)：面板操作及真实临时库响应。
- [http_infrastructure.md](http_infrastructure.md)：独立venv、共享guard、全局CORS和部署边界。
- 当前api/app.py、api/config.py：工厂、lifespan、显式Origin白名单与单worker配置。

核对发现的描述差异：正式协议文件头仍保留“941246c…及14A-2至14A-7未提交成果”的编写时基线；
当前14A已在5fda76be5792eb9fd86342620e7963560e022869本地提交。本文记录该差异，不修改正式协议。
未发现需要改变冻结字段的接口冲突。本文没有启动常驻服务，也不保证当前8000或8765已有监听。
