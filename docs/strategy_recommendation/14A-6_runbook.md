# 14A-6 记忆面板HTTP联调

沿用14A-4_runbook.md的独立venv、应用工厂配置和单worker启动方式。
先按14A-5_runbook.md用会话HTTP创建会话。API示例端口8000，前端Origin8765。
本轮没有网页首页；服务未常驻启动。没有增加依赖或真实LLM调用。
MockExtractor只返回合法空抽取，新用户记忆列表为空是正常结果。
正式HTTP没有新增记忆入口；下面非空响应来自隔离临时SQLite、公开apply_candidates准备的数据，
不是Mock自动抽取能力，也不要求向正式用户数据库手工插入数据。

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/api/v1/users/7/memories?status=active&layer=long&about=self"
$mid = 1 # 必须替换为上一步实际返回的memory_id
$body = @{user_id=7;fields=@{sentiment='dislike';confidence=0.8};reason='用户纠正'} | ConvertTo-Json
Invoke-RestMethod "$base/api/v1/memories/$mid" -Method Patch -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
Invoke-RestMethod "$base/api/v1/memories/$mid`?user_id=7&reason=manual-delete" -Method Delete
```

列表status默认active，可选active/expired/forgotten/deleted/all；layer可选short/long/event；
about可选self/partner/child/friend/family/other。无匹配为memories=[]；保留①排序。
PATCH仅允许sentiment、seen、layer、confidence；reason可省略。DELETE使用Query，不从Body读取身份。
同值编辑不新增日志，重复删除不新增日志，change=null。删除不删除会话、消息或历史卡片。
未知/非本人记忆统一memory_not_found/404；非active编辑not_active/409。
字段非法invalid_field/400，值非法invalid_value/400，身份类型非法invalid_user_id/400。
共享guard忙为user_busy/409；底层未知异常为安全internal_error/500，不含数据库路径或异常原文。
单进程单worker；user_id是客户端自报身份，不提供认证。无If-Match版本控制，无自动重试或恢复。
所有写入口共享用户guard；不同用户可以并行，查询不获取写锁且不保证跨多个GET的事务快照。

## 实际临时SQLite响应

### GET /api/v1/users/7/memories?status=active&layer=long&about=self

HTTP 200

```json
{
  "memories": [
    {
      "memory_id": 1,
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
      "confidence": 0.6,
      "status": "active",
      "source_text": "喜欢comedy",
      "session_id": 1,
      "created_at": "2026-10-23T09:18:17Z",
      "updated_at": "2026-10-23T09:18:17Z",
      "last_used_at": null
    }
  ]
}
```

### PATCH /api/v1/memories/1

HTTP 200

```json
{
  "memory": {
    "memory_id": 1,
    "user_id": 7,
    "about": "self",
    "layer": "long",
    "type": "genre",
    "value": "comedy",
    "movie_id": null,
    "movie_title": null,
    "movie_year": null,
    "seen": "unknown",
    "sentiment": "dislike",
    "confidence": 0.8,
    "status": "active",
    "source_text": "喜欢comedy",
    "session_id": 1,
    "created_at": "2026-10-23T09:18:17Z",
    "updated_at": "2026-10-23T09:18:17Z",
    "last_used_at": null
  },
  "change": {
    "log_id": 3,
    "memory_id": 1,
    "session_id": null,
    "op": "update",
    "before": {
      "sentiment": "like",
      "confidence": 0.6
    },
    "after": {
      "sentiment": "dislike",
      "confidence": 0.8
    },
    "reason": "用户纠正",
    "created_at": "2026-10-23T09:18:17Z"
  }
}
```

### DELETE /api/v1/memories/1?user_id=7&reason=manual-delete

HTTP 200

```json
{
  "memory": {
    "memory_id": 1,
    "user_id": 7,
    "about": "self",
    "layer": "long",
    "type": "genre",
    "value": "comedy",
    "movie_id": null,
    "movie_title": null,
    "movie_year": null,
    "seen": "unknown",
    "sentiment": "dislike",
    "confidence": 0.8,
    "status": "deleted",
    "source_text": "喜欢comedy",
    "session_id": 1,
    "created_at": "2026-10-23T09:18:17Z",
    "updated_at": "2026-10-23T09:18:17Z",
    "last_used_at": null
  },
  "change": {
    "log_id": 4,
    "memory_id": 1,
    "session_id": null,
    "op": "delete",
    "before": {
      "status": "active"
    },
    "after": {
      "status": "deleted"
    },
    "reason": "manual-delete",
    "created_at": "2026-10-23T09:18:17Z"
  }
}
```
