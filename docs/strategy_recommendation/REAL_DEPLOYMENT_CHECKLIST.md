# Real部署与启用门禁清单（14B-3H）

日期2026-10-25。当前默认Mock；没有启用Real、启动服务器或运行测试。本文包含待实施/待批准项，不是生产上线许可。

## 当前状态（14B-3P，2026-10-27）

③最终批准提交为319ab0fcc77953d7f890bc125fe75036278d949e，Candidate采用v0.6。
③与④SafePost已完成受控离线绑定；默认仍为Mock，尚未进行真实API、
TLS握手、Uvicorn或供应商联调。当前实现依据为BOUND_SAFE_PROVIDER.md、
api/transport_binding.py和api/fixed_source_provider.py，不是旧计划。

## 阶段边界

~~~mermaid
flowchart TD
 A[无密钥静态预检] --> B[Real配置与profile一致性]
 B --> C[新请求执行阶段 Provider延迟加载]
 C --> D[导入③时dotenv初始化及凭据缓存]
 D --> E[真实requests HTTP]
 E --> F[解析 Adapter Validation 持久化及请求收尾]
~~~

| 阶段 | 当前实现与副作用 | 证据及门禁 |
|---|---|---|
| 静态预检 | real_preflight.preflight_real_dependencies读取四文件/模块spec/缓存来源和包版本元数据；不导入③、不查询Key；独立函数，未接lifespan | 3G预检21项历史通过；static_preflight_passed仅静态结果，model/transport availability仍not_checked，real_activation未执行 |
| 配置/profile | dependency_binding.ModelSettings、RealDependencyConfig.profile、recommendation_prompt_digest；real-config-v2规范JSON+SHA256；ExecutionConfig核对profile | 配置声明一致不证明任意Callable实际使用配置。Prompt内容摘要绑定当前实现；版本标签不等于③正式批准 |
| 延迟导入 | runtime.run_chat验证身份并绑定每请求不可变RequestContext；Coordinator begin_turn只有new进入chat_turn；Deferred代理首次extract/generate才调用RealModelLoaders及FixedSourceProvider | completed及非聊天路径不构造模型；固定源码、缓存origin、函数路径/签名/引用检查有历史Fake测试；不能证明任意import hook、字节码、第三方库或运行时全局完整性 |
| 凭据初始化 | 固定llm_utils导入即执行load_dotenv()并缓存API_KEY；不是在post前另有无副作用阶段 | 生产Provider第一次调用前就必须获得独立凭据/导入授权。静态预检不会触发；离线测试以no-op dotenv和虚拟值替代，不是生产凭据行为证明 |
| HTTP | 生产批准路径显式注入④SafePost；不得回退默认requests.post | 已有真实③函数+Fake底层Adapter证据；真实网络、TLS、代理、认证和费用未验证。详见BOUND_SAFE_PROVIDER.md |
| 结果与持久化 | ③解析及物理修正→ExtractorAdapter白名单→Candidate存储→检索→推荐Adapter取parsed→Validation→v1 assistant保存→mark_used→complete_turn/fail_turn | 历史直接ASGI+临时SQLite全链路通过；不证明生产线程池/TCP/取消/崩溃。不是整轮事务，失败前Candidate仍可能已写入 |

health实际为status=ok、dependency_mode=mock或real（api/app.py）。real仅表示配置模式，不表示供应商连接成功、Key有效或正式授权。健康失败时前端不得猜测真实模型可用。

## 启动前清单（尚未执行）

- [x] ③最终来源和v0.6已确认并离线绑定；保留批准四文件摘要，不自动更新hash。
- [ ] 从D:/agent-memory作为仓库根目录；解释器使用批准venv；包路径同时使仓库根可解析src.memory_extractor、src可解析strategy_recommendation。显式部署配置，不依赖偶然工作目录。拒绝同名缓存污染。
- [ ] 按REAL_DEPENDENCY_REPRODUCIBILITY.md在新环境复现并验收完整API/test闭包；包元数据检查不替代wheel/安装文件完整性。
- [ ] 使用TransportPolicy、approved_real_configuration(policy)、SafeTransportFactory(policy)、FixedSourceProvider、RealModelLoaders.factories及匹配ExecutionConfig后传给create_app；预检必须传入同一transport_policy。当前没有可直接称为已验证生产Real命令的一键入口；14A启动说明主要是Mock程序化入口。
- [ ] 无密钥预检通过后仍保持Mock，等待凭据初始化和网络调用的分别授权；不要把预检接入lifespan视为本轮已实现。
- [ ] 电影库固定data/movie_matching/redial_v33.db；记忆库专用独立绝对路径，不能使用根目录旧redial.db，不得与电影库同文件/硬链接。
- [ ] MovieAdapter启动初始化一次，进程内禁止切换路径；runtime每次同步业务使用独立SQLite连接并finally关闭。
- [ ] 单进程、单worker；禁用多worker、进程重叠滚动部署以及开发reload造成的并行执行窗口。AppConfig的workers检查不能阻止外部进程重复启动。
- [ ] 共享user_id guard覆盖聊天及生命周期/记忆写入；聊天外层不重复获取。它不跨进程，不是身份认证，也不保护其他进程或直接存储调用。
- [ ] CORS只批准Origin，credentials=false；客户端user_id自报不是认证。无身份系统时仅限可信实验环境，不宣称安全多用户公网服务。
- [ ] 独立批准传输政策、合成PreparedRequest测试及实际网络联调，再安排极小合成数据冒烟，次数/费用/停止条件先定，不使用真实用户数据。

## 执行、超时与关停

Starlette同步路由使用AnyIO线程池；一个长模型调用会占用共享线程池槽位。同用户guard在同步业务和登记全部结束后释放，不允许客户端超时后提前释放。不同用户可并行，但线程池、SQLite及供应商限流仍限制吞吐。

已有等待超时测试证明调用线程继续时guard仍持有、没有自动重试；直接ASGI测试把同步端点放在调用线程，不等于生产线程池验证。HTTP取消、真实TCP断开、Uvicorn调度、强制终止和进程崩溃均未运行验证。

关停建议：先停止接收新业务，保留正在执行的线程与guard直到complete/fail登记结束，再关闭资源；设置足够排空时间。强杀、超时杀进程或机器故障后不能宣称已取消供应商请求或回滚业务写入。重启前核查遗留请求，不启动stale自动接管。不得以清空锁或修改数据库状态作为自动修复。

## 未知状态人工核查

| 信号 | 安全动作 | 禁止推断 |
|---|---|---|
| completed | 现有Coordinator可返回已登记完整原响应；确保指纹配置一致 | 不重新执行模型；消息历史不是完整请求响应 |
| request_in_progress / in_progress | 确认原执行线程/进程是否仍运行；保留ID并显示处理中，后端授权只读核查 | 不自动换ID，不把超时当终止 |
| request_needs_recovery / needs_recovery | 停止重跑，核查请求记录与assistant、用户消息、processed turn及Candidate副作用 | 返回控制错误可能是stale推断，不能断言DB已持久化同名终态 |
| registration_unknown | 核查完成登记是否已经落库及原执行是否停止；可能已completed | 它是Coordinator控制错误，不是必然的DB状态；不能盲目fail覆盖可能的completed |
| failed / request_failed / retry_disabled | 依现有终态展示；业务和供应商副作用独立核查 | 没有assistant不证明没有Candidate写入或供应商收费；不能自动重跑 |

begin_turn不是只读查询，会登记、分配或更新retry attempt。当前没有专门HTTP请求状态查询/恢复接口；不得把反复POST作为无副作用轮询。原ID查回只能遵循现有Coordinator状态机，遇未知状态先后端核查。人工核查只读可信ID与状态/存在性，不输出响应body、消息或Key；任何状态修复需单独审批，禁止直接UPDATE伪造完成。attempt只围栏请求登记，不能阻止旧执行者append_message/apply_candidates/mark_used；不允许自动接管。

## 日志与凭据生命周期

禁止记录API Key、Authorization、完整模型请求/响应、raw_parsed、原始异常、代理认证信息或用户原文到普通操作日志。仅安全固定错误码、阶段、必要请求关联标识及计数；访问日志、调试器、HTTP wire debug和外部代理均需单独审查。业务message/evidence/reason按协议可持久化，现有投影不是通用内容脱敏器，不能保证恶意模型把秘密写进reason后仍被识别。

③导入时dotenv可向父目录查找，环境值和Key缓存生命周期需明确审批。Key轮换应采用受控进程生命周期，不在请求期间任意reload或路径切换。不得将Key放profile。profile已覆盖批准传输policy摘要和源码摘要，不覆盖任意运行时全局或全部依赖字节；配置一致不证明真实TLS和供应商行为。

## 历史证据与剩余验收

14B-3D：固定专项32、HTTP89、④完整625、①545、②28通过；包含关系不累加。Fake传输74、网络阻断0、拒绝传输0。14B-3G：预检21、HTTP89、允许回归子集631通过（排除15项③执行测试）。本轮不运行这些测试。

归档和安全绑定已有对应批次授权；仍需独立授权：后续安装/变更依赖、凭据初始化、Uvicorn/真实网络、真实API次数和费用；③文字确认不能代替。静态审查已就绪；供应商连接、真实模型和生产故障恢复均未验收。依据api/{app,config,runtime,routes,dependency_binding,real_preflight,fixed_source_provider,real_loaders}.py、request_coordinator.py、user_guard.py、storage_memory/store.py及OFFLINE_FIXED_SOURCE_TESTS.md。
