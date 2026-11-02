# 14A-4 聊天与历史HTTP实现/联调说明

本阶段新增POST /api/v1/chat、GET /api/v1/sessions/{sid}/messages，保留GET /api/v1/health。
HTTP_API_v1.0.md的字段与保守恢复规则不变。本文件保留14A-4聊天/历史验证记录；
会话生命周期和记忆面板已分别在14A-5/14A-6实现，当前共10个HTTP路由，详见对应runbook。

## 实现边界

- api/routes.py中两个路由都是同步函数；runtime.run_sync在本次同步线程创建、使用、关闭独立SQLite连接。
- 聊天先validate_chat_request，再调用resources.coordinator.execute；无外层重复guard、turn_id分配、
  业务重跑、response补字段或绕过Coordinator直接调用chat_turn。
- completed直接返回已登记12字段response；不再调用extract/generate或电影搜索。
- 历史用storage.get_messages验证归属并按轮读取，再project_history_message；五类执行状态全部附加null。
- history没有模型调用或电影查询；合法JSON但语义损坏的快照为invalid/null，未知版本unsupported/null。
  如果数据库meta本身不是合法JSON，①get_messages会先抛解析错误，本层返回安全500，不伪造空历史或修改数据。
- 单worker、客户端自报user_id、无认证、无自动恢复的边界不变。全部测试依赖为离线Mock。

## 实际启动验证

已用Uvicorn和真实回环HTTP完成一次临时库验证：健康200、聊天200、重复POST响应完全一致、
历史200且卡片一致/状态null。验证监听127.0.0.1:57760，验证进程已停止，临时库已清理。
这个地址不是常驻服务，不能当作现在可用的API地址。

以下是该次验证实际请求与完整返回，电影选择由固定候选参数产生，不代表真实模型能力。

### POST /api/v1/chat

```json
{
  "user_id": 7,
  "session_id": 1,
  "request_id": "smoke-chat-1",
  "strategy": "no",
  "message": "演示推荐"
}
```

HTTP 200：

```json
{
  "request_id": "smoke-chat-1",
  "session_id": 1,
  "turn_id": 1,
  "strategy": "no",
  "status": "success",
  "reply": "1. The Witch：演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
  "recommendations": [
    {
      "movie_id": 140267,
      "title": "The Witch",
      "year": 2015,
      "genres": [
        "Horror"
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

### GET /api/v1/sessions/1/messages?user_id=7

HTTP 200，顺序保留：

```json
{
  "messages": [
    {
      "message_id": 1,
      "session_id": 1,
      "turn_id": 1,
      "role": "user",
      "text": "演示推荐",
      "created_at": "2026-10-23T08:44:56Z",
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
      "session_id": 1,
      "turn_id": 1,
      "role": "assistant",
      "text": "1. The Witch：演示推荐：按本轮候选顺序选择，不代表真实模型判断。",
      "created_at": "2026-10-23T08:44:56Z",
      "strategy": "no",
      "snapshot_status": "complete",
      "recommendations": [
        {
          "movie_id": 140267,
          "title": "The Witch",
          "year": 2015,
          "genres": [
            "Horror"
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

即使聊天为partial_success，历史五个执行状态也仍为null；不能用消息快照推断最终状态。

## 可执行启动步骤（本轮没有留下常驻进程）

独立venv路径为D:\ai_memory_projects.venvs\agent-memory-api。
API端口以下示例为8000，可通过AGENT_API_PORT配置；前端Origin固定采用已确认的http://127.0.0.1:8765。
不要直接无参数调用create_app --factory；它必须接收AppConfig。

先选择新的演示记忆库。以下人工创建会话是可选的后台准备方式；
当前也可在服务启动后使用14A-5_runbook.md中的POST /api/v1/sessions，无需执行手工准备。

```powershell
Set-Location D:\agent-memory
$venvPython = 'D:\ai_memory_projects.venvs\agent-memory-api\Scripts\python.exe'
$env:AGENT_MEMORY_DB = 'D:\ai_memory_projects\runtime\http-demo14a4.sqlite3'
$env:AGENT_API_HOST = '127.0.0.1'
$env:AGENT_API_PORT = '8000'
@"
import os, sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0, 'src')
from storage_memory.db import open_db
from storage_memory.store import MemoryStore
memory = Path(os.environ['AGENT_MEMORY_DB']).resolve()
memory.parent.mkdir(parents=True, exist_ok=True)
with closing(open_db(str(memory))) as conn:
    print(MemoryStore(conn).start_session(7, 'manual-demo-create-v1'))
"@ | & $venvPython -
```

记下输出的session_id，在后续聊天请求中使用，不假定它总是1。相同创建ID重试返回同一会话，
结束后的同一创建ID不会自动创建新会话；真正新的演示会话应人工换一个创建ID。
新终端启动时需设置相同环境变量，确保服务使用刚准备的同一个演示库。
启动服务：

```powershell
@"
import os, sys
from pathlib import Path
sys.path.insert(0, 'src')
import uvicorn
from strategy_recommendation.api.app import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCY_PROFILE
from strategy_recommendation.request_coordinator import ExecutionConfig
root = Path.cwd()
config = AppConfig(
    memory_db_path=Path(os.environ['AGENT_MEMORY_DB']).resolve(),
    movie_db_path=root / 'data' / 'movie_matching' / 'redial_v33.db',
    execution=ExecutionConfig(3, 31, 1, 10, MOCK_DEPENDENCY_PROFILE),
    cors_origins=('http://127.0.0.1:8765',),
    workers=1,
)
uvicorn.run(create_app(config), host=os.environ['AGENT_API_HOST'],
            port=int(os.environ['AGENT_API_PORT']), workers=1)
"@ | & $venvPython -
```

另开终端使用真实准备好的sid：

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod -Uri "$base/api/v1/health"
$payload = @{ user_id=7; session_id=1; request_id='manual-chat-1'; strategy='no'; message='演示推荐' } | ConvertTo-Json
Invoke-RestMethod -Uri "$base/api/v1/chat" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($payload))
Invoke-RestMethod -Uri "$base/api/v1/sessions/1/messages?user_id=7"
```

上面的session_id=1与URL中的1是占位示例，必须替换为准备步骤实际输出。
①记忆库与②电影库路径不能相同；根目录旧redial.db不参与演示写入。

前端API_BASE_URL应指向实际API监听地址；8765页面直接fetch('/api/v1/...')会发给前端端口。
使用new URL('/api/v1/chat', API_BASE_URL)，credentials:'omit'；CORS credentials=false。
健康返回仍是status/dependency_mode两字段，失败时模式显示未知，不默认为真实LLM。

## 控制错误

| 实测情形 | HTTP/code |
|---|---|
| 非法/缺失/未知字段、bool等非法类型、非法JSON | 400，现有安全请求错误code |
| 原ID不同payload | 409 request_conflict |
| 登记处理中 | 409 request_in_progress |
| 需恢复 | 409 request_needs_recovery |
| 同用户忙/共享guard被其他入口持有 | 409 user_busy |
| retry放行后保守收尾 | 409 retry_disabled |
| complete实际提交但回执丢失 | 503 registration_unknown；不自动重跑 |
| 旧attempt完成登记 | 409 stale_attempt；不fail覆盖 |
| 已保存response非法 | 500 invalid_stored_response |
| 助手提交但回执丢失 | 409 request_needs_recovery |
| 助手保存前的业务失败 | 500 chat_turn_failed（依据Coordinator收尾） |
| 未启动/已关闭runtime | 503 service_unavailable |
| 会话结束后新请求 | 409 session_ended；旧completed仍可查回 |
| 跨用户会话读取/聊天 | 404 session_not_found |
| 库内meta不是合法JSON | 500 internal_error，不伪造历史 |

助手确认保存但mark_used失败返回200 partial_success，recommendation_status=saved，
assistant_message=confirmed，memory_usage和usage_feedback_status=unknown，保留卡片/reply/安全failed_steps。
未确认的助手写入不会被当作已保存完整响应返回。详细人工恢复约束仍以HTTP_API_v1.0第7节为准。

## 当前后续联调

会话生命周期HTTP和记忆面板已实现，分别参照14A-5_runbook.md及14A-6_runbook.md。
所有写操作使用共享用户guard，聊天仍只由Coordinator内部持锁；无认证、自动恢复或多worker。
14A-7全局CORS覆盖允许Origin下的未预期安全500，不改变此处请求响应格式。
真实LLM接入须另行核验③正式交付并授权。
