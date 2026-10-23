# HTTP基础设施（14A-2至14A-7当前状态）

当前已实现health、chat、会话创建/结束/列表/详情、消息历史及记忆列表/编辑/软删除，共10个HTTP路由。
使用Mock Extractor和Mock Recommender，尚未集成真实LLM，也没有身份认证。正式字段以HTTP_API_v1.0.md为准。

## 环境

独立venv：`D:\ai_memory_projects.venvs\agent-memory-api`，基于 `E:\python\python.exe` 创建。
依赖声明位于 requirements-api.txt 和 requirements-api-dev.txt；不安装到全局Python。
本轮验证版本：FastAPI 0.161.1、Starlette 1.9.0、Pydantic 2.14.1、Uvicorn 0.54.0、
HTTPX 0.28.1、pytest 8.4.2。pip check通过。
Starlette的TestClient对HTTPX发出弃用警告，当前组合测试可用，未更改授权版本范围。

## 应用工厂与配置

调用 `strategy_recommendation.api.app.create_app(config, movie_module=..., dependencies=...)`。
`AppConfig`必须显式提供记忆库、电影库绝对路径及ExecutionConfig；默认不放行任何CORS Origin。
路径应由启动程序以部署根目录解析，电影库相对位置为 `data/movie_matching/redial_v33.db`。
不要将根目录旧redial.db用作记忆库。两个路径必须不同，已有文件也检查硬链接别名。
CORS Origin由⑤提供准确的协议/主机/端口；拒绝通配符，不默认启用credentials。

lifespan在服务接收请求前初始化电影缓存和记忆Schema，随后才发布app.state.runtime。
启动连接显式关闭。初始化失败不发布runtime，健康检查不能误报ready。
关闭时清除app.state.runtime。服务需先等待执行结束；runtime拒绝关闭仍在使用的连接。

## SQLite及同步业务执行

现有同步路由使用 `runtime.run_sync(operation)`，或在同一同步线程内使用
`with runtime.execution() as resources:`。每次建立独立连接，成功、异常及依赖构造失败均关闭。
资源包含真实MemoryStore、StorageAdapter、MovieAdapter、Mock依赖及RequestCoordinator。
不要跨线程/await保存这些资源，不要返回时仍有后台写入任务。
电影匹配回调仅在matched时向MemoryStore提供movie_id，否则为None；不改变②的匹配算法。

聊天必须调用resources.coordinator.execute，不能绕过请求登记，也不能在外层再次获取用户guard。
其他会话及记忆写入口使用 `with acquire_user_guard(user_id):`，覆盖同步操作和收尾。
guard按user_id非阻塞获取；忙时固定user_busy，不排队或自动重试。必须在获取线程释放。
Coordinator在内部继续获取guard，指纹、begin/complete/fail语义不变。
现有会话创建/结束、记忆编辑/删除与Coordinator共用guard；绕过该入口的外部写入不受此锁保护。

## Mock与错误边界

MockExtractor只接收本轮message，返回empty/source_text/candidates=[]/current_request={}，每次新对象。
MockRecommender读取实际JSON Prompt候选，按输入顺序生成至多max_recommendations条推荐；
理由明确标注演示性质，used_memory_ids为空。现有Validation仍执行。
默认dependency_profile为mock-empty-extractor-v1+candidate-order-recommender-v1，
注入工厂的profile必须匹配配置；可替换工厂，但调用方必须提供真实固定profile。

HTTP错误只有固定code/message，不输出原始异常、details、Prompt、密钥或内部context。
request_conflict/in_progress/needs_recovery/user_busy等映射409，registration_unknown映射503；
映射遵循HTTP_API_v1.0.md。未知异常以安全500响应处理。
unknown不改写为confirmed，不自动重跑业务。

## 部署限制

仅单进程、单worker。AppConfig校验workers=1，但无法检查外部启动器实际上启动了几个进程。
运维启动参数也必须限制一个worker，不使用多副本共享记忆库。不要把reload重启当作请求恢复。
用户锁注册表随见过的用户数增长；没有跨进程锁、自动retry、stale接管或业务写入attempt围栏。
电影模块是全局单路径缓存：启动预加载，运行期间禁止直接configure及替换电影库。
user_id仍是客户端自报身份；参数和归属校验、CORS均不等于身份认证。


## 全局CORS与历史损坏边界

CORS包裹完整FastAPI ASGI调用，而非通过add_middleware放在ServerErrorMiddleware内侧。
允许Origin下正常响应、业务错误及未预期安全500均能被浏览器读取；不允许Origin不获得授权头。
credentials=false，Origin仍由AppConfig显式配置，无Origin的本地请求不被拒绝。
应用工厂继续返回FastAPI实例，state、OpenAPI及测试路由注册方式不变；lifespan透传。
启动使用现有create_app(config)及Uvicorn workers=1，不能无参数--factory启动。
历史快照语义无效按invalid/unsupported降级；数据库meta本身不是合法JSON时可能整体返回安全500。
这不表示已实现自动修复或请求恢复。14A-4/5/6_runbook.md提供现有启动与联调步骤。
