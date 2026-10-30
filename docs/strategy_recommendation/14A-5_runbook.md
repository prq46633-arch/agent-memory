# 14A-5 会话联调

沿用14A-4_runbook.md的venv、create_app配置与单worker启动命令，无需更改依赖。
启动后可直接创建会话，无需先执行手工Python准备会话步骤。服务没有网页首页。
前端Origin为http://127.0.0.1:8765，API示例为http://127.0.0.1:8000。

```powershell
$base = 'http://127.0.0.1:8000'
$body = @{user_id=7;request_id='create-session-001'} | ConvertTo-Json
$session = Invoke-RestMethod "$base/api/v1/sessions" -Method Post -ContentType 'application/json' -Body $body
$sid = $session.session_id
Invoke-RestMethod "$base/api/v1/sessions?user_id=7"
Invoke-RestMethod "$base/api/v1/sessions/$sid`?user_id=7"
Invoke-RestMethod "$base/api/v1/sessions/$sid/end" -Method Post -ContentType 'application/json' -Body '{"user_id":7}'
Invoke-RestMethod "$base/api/v1/sessions/$sid/messages?user_id=7"
```

首次创建201，原user_id/request_id重复为200，JSON结构相同，session_id相同。
详情/列表保留真实时间、ended_at及turn_count，不添加推断字段。
结束返回{"session_id":sid,"changes":[]}或①实际变化日志；重复结束不重复整理。
跨用户详情和结束统一session_not_found/404；未知用户列表user_not_found/404。
同用户写入忙为user_busy/409，无自动重试。错误只包含code/message。
同用户创建、结束、聊天共享锁；不同用户可并行。只支持单进程单worker，
外部绕过guard写入不在201/200判断保证内。user_id为客户端自报身份，不是认证。
新对话必须先明确结束成功，再用新的创建request_id；结束和创建不是一个原子事务。
