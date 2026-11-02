# 会话隐藏与恢复

当前本地 Real 8002 应用新增隐藏与恢复接口。隐藏仅控制历史列表是否显示；不删除会话、消息、推荐、记忆、来源原文或请求账本，不结束会话，不触发短期过期或长期衰减。恢复不会重开已结束会话，也不会重发聊天。

## 前端使用

刷新页面，在 **Conversation history / Sessions** 中点击会话旁的 **Hide**。当前会话被隐藏后回到未选择会话状态，不自动创建新会话。草稿和原请求材料保留。

点击同一历史抽屉中的 **Hidden sessions**，再点击 **Restore session …** 找回。会话详情也提供 **Hide session**。有未确认聊天或结束请求时，前端阻止隐藏，先处理原请求；隐藏和恢复失败时会显示错误，重新刷新列表可核对服务器状态。

## HTTP 扩展

接口沿用本机 Backend4 的用户归属校验和 CORS。数字 user_id 仍是原有的本地测试身份机制，不新增登录认证。

| 操作 | 请求 | 返回 |
|---|---|---|
| 隐藏 | `POST /api/v1/sessions/{sid}/hide`，body `{"user_id":7}` | `{"session_id":3,"hidden":true}` |
| 恢复 | `POST /api/v1/sessions/{sid}/restore`，body `{"user_id":7}` | `{"session_id":3,"hidden":false}` |
| 默认列表 | `GET /api/v1/sessions?user_id=7` | 仅显示未隐藏会话 |
| 隐藏列表 | `GET /api/v1/sessions?user_id=7&visibility=hidden` | 仅显示已隐藏会话 |
| 全部列表 | `GET /api/v1/sessions?user_id=7&visibility=all` | 返回全部会话 |

两项写操作均幂等，重复调用返回当前目标状态；列表 Session 仍保持原有六字段，不增加 hidden 字段。可显式传 `visibility=visible`。未知参数、重复参数和错误类型返回 400；不存在或不属于该用户的会话统一 404；用户写操作占用时返回 409 user_busy。隐藏会话的原详情、历史及原请求回执仍可按原接口读取。

## 存储与兼容

隐藏标记保存在同一 SQLite 文件的新表 `app_hidden_sessions`，以 session_id 为主键，包含 user_id、hidden_at。恢复只删除该标记。服务启动以 `CREATE TABLE IF NOT EXISTS` 创建表和索引，旧数据默认全部可见，状态可跨刷新和重启保留。

扩展在 `scripts/backend4_sessions.py` 实现，经 `backend4_policy.create_app` 接入，原固定导出后端、存储和模型源码不修改。旧核心 HTTP v1.0 不会自动获得这些应用扩展；未使用该应用工厂的独立 Mock 服务需相同接入后才支持隐藏操作。Demo 保持其既有删除语义。

## 验证

- `test_session_visibility.py`：临时真实 SQLite + ASGI，覆盖隐藏/恢复/幂等、归属与参数校验、用户锁与 CORS、跨应用重启；隐藏前后全部原业务表逐行一致，三类记忆、原文、历史、完成回执均保留。
- `test_session_visibility_client.cjs`：客户端路径、用户身份及回执校验。
- `test_session_visibility_ui.cjs`：浏览器覆盖当前/其他会话隐藏、刷新与草稿恢复、失败、未决请求阻止、响应丢失、375px 布局与键盘恢复。

上线前备份及重启后业务表一致性证据位于 `outputs/session_visibility_20261030/`。真实服务冒烟仅使用独立诊断用户，不隐藏现有用户的会话，不执行真实聊天调用。

本次结果：后端 53 项（含新增 4 项）、客户端与日志 129 项、启动 10 项全部通过；新增浏览器隐藏场景 6/6、既有会话/请求场景 31/31、失败恢复 8/8 全部通过。已在实际 8765 页面连接实际 Real 8002，以独立用户完成隐藏、刷新后保持隐藏和恢复，诊断会话随后正常结束；`live-verification.json` 保存该次结果。重启前的 8 张既有业务表行数与内容哈希完全一致，见 `after-restart.json`。
