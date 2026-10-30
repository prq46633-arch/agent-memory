# 最终③源码与SafePost绑定（14B-3N-B）

本批次：2026-10-27。默认Mock、HTTP字段、Coordinator、chat_turn及三策略未修改。此文更新当前接入状态；14B-3M等文档描述的是此前独立组件批次。

## 批准来源与配置

③commit：319ab0fcc77953d7f890bc125fe75036278d949e。

- extractor.py：ce02f7ccef1cfeb80275cfc6f1de40ee84a2a70ba285a8843ca39cae998f649f
- llm_utils.py：fcb29de0fded03a9098c40a8d6e927128129527743507e131ab4421b77315372
- 两个空__init__.py：e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855

transport_binding.py集中声明来源、v0.6、固定3次及safe-post-v1。approved_real_configuration(policy)生成现有RealDependencyConfig，沿用real-config-v2算法；call_policy_version的摘要覆盖commit、四文件摘要、v0.6、3次及policy.digest；模型和Prompt摘要等仍由原配置字段覆盖。秘密、Prompt原文和模型响应不进入profile。

配置示例只构造对象，不执行模型：

~~~python
from pathlib import Path
from strategy_recommendation.api.safe_transport import TransportPolicy, SafeTransportFactory
from strategy_recommendation.api.transport_binding import approved_real_configuration, API_URL
from strategy_recommendation.api.fixed_source_provider import FixedSourceProvider
from strategy_recommendation.api.real_loaders import RealModelLoaders

policy = TransportPolicy((API_URL,))
config = approved_real_configuration(policy)
provider = FixedSourceProvider(Path(r"D:\agent-memory"), config, SafeTransportFactory(policy))
dependencies = RealModelLoaders(config, provider).factories()
~~~

调用方必须将config.profile用于AppConfig中的ExecutionConfig。静态预检新增transport_policy参数，必须与config匹配；缺失、不一致或非批准协议标签安全拒绝。预检不创建SafePost、不导入③、不执行dotenv，不读CA或Key；通过不是模型可用证明。

上述默认policy的摘要为：
3e6bb48ade958a8fb41e0f7d561800275a7c1d8aaf7965ed96e2bc14c373ba0b。

对应call_policy_version：
safe-post-v1-742ed3f262eb25294734ea855b9454e4405407c9a6e65be3f12bdbdc05ab5a3f。

当前默认temperature=0时config.profile：
real-config-v2-0e253de817154f13aa12404a37eb07481658a2dae31c14148e94c11b4a8dcf9d。
该示例取决于当前Prompt实现；不要硬编码到未来配置中。

## 实际调用链

Coordinator.begin_turn只允许new进入chat_turn。请求级Deferred Adapter首次extract/generate才调用RealModelLoaders和Provider。

Provider先查源码路径/哈希、配置/传输摘要、模块缓存来源和依赖，再导入③；保留函数来源/签名、extractor.call_llm引用和Prompt身份检查。新签名必须存在post_func和llm_call_func，默认None；配置中的attempts必须严格int且等于3。旧源码、错误签名、错误来源或缺失SafeTransportFactory不会回退普通requests或Mock。

加载后Provider每次创建独立SafePost，类型必须正确，导出不携带用户身份的绑定函数：

- 抽取：bound_extract→③extract_memories(max_attempts=3,llm_call_func=bound_call)→③call_llm(post_func=SafePost)。
- 推荐：bound_call→③call_llm(max_attempts=3,post_func=SafePost)。

两阶段均复用③真实Prompt、JSON解析、修正和重试；④没有外层模型重试。SafePost自身只持有policy，每次HTTP尝试新建并关闭Session。Provider导出的profile和transport_digest由Loader核对。

真实依赖加载仍会触发③导入时的dotenv/Key缓存。只有隔离离线测试获得本轮许可，生产导入、凭据及真实API调用仍须单独授权。Generic Fake provider和任意应用注入Python Callable仍是受信任代码边界；声明核对不能证明任意Callable诚实。正式来源使用FixedSourceProvider，不能用任意Fake替代。

## 传输及状态语义

安全传输保持原实现不变：精确HTTPS端点、trust_env=False、无隐式代理/netrc、默认CA验证开启、重定向关闭、最终PreparedRequest/发送参数复核。自定义CA/代理必须由policy批准；policy变化改变profile，原request_id不能复用不同指纹。

③每阶段最多3次：非200（包括3xx）、非法JSON、空/截断内容重试但不sleep；连接/响应包装异常在前两次sleep(1)，末次不sleep。安全策略拒绝也可能被③尝试3次，但均在底层发送前失败。120是每次连接/读取超时，不是整轮截止时间。此绑定不消除重复计费或供应商已处理但响应丢失的风险。

completed返回持久化响应，SafeTransportFactory.create和底层发送均不增加；配置变化依既有request_conflict语义处理。失败依原complete/fail规则收尾，不自动恢复、换ID或重跑业务。attempt不围栏全部业务写入。

## Candidate及隐私

③强制source_text等于当前输入，同时raw_parsed保留原始source_text及修正前候选。缺失、bool、NaN、无穷、越界或非法certainty修正0.5；strength/movie层级/intent/seen修正归③。④不再修正，严格校验后投影；raw含非字典Candidate仍被④拒绝。empty与error保持区别，raw/原始包装/凭据不进入HTTP、正常消息或快照。

本轮隐私断言覆盖实际捕获的HTTP、SQLite消息/快照和测试日志，不宣称任意生产日志、代理或调试器均安全。

## 隔离测试

执行前将 `<approved-venv-python>` 替换为已批准Python环境的解释器绝对路径。

~~~powershell
$python = '<approved-venv-python>'
& $python -B -X utf8 tests/run_offline_tests.py fixed
& $python -B -X utf8 tests/run_offline_tests.py http
& $python -B -X utf8 tests/run_offline_tests.py all
& $python -B -X utf8 tests/run_offline_tests.py storage
& $python -B -X utf8 tests/run_offline_tests.py movie
& $python -B -X utf8 tests/test_safe_transport_offline.py
~~~

runner先创建仅含合成环境的独立子进程，拒绝已有③缓存；导入③之前安装socket/DNS及敏感文件审计，dotenv为no-op，Key查询仅返回虚拟值。requests.post、Session.request和HTTPAdapter.send均为失败哨兵；只允许SafePost guard后的Fake底层Adapter。Fake返回外层HTTP包装，③实际执行解析、修正和重试。无真实网络、凭据或生产DB写入。

| 本轮组 | 通过 | 失败/错误/跳过 |
|---|---:|---|
| 绑定/固定源码专项 | 48 | 0/0/0 |
| HTTP专项 | 89 | 0/0/0 |
| ④完整离线回归 | 664 | 0/0/0 |
| ①完整check_step1—10 | 545 | 0/0/0 |
| ②完整pytest | 28 | 0/0/0 |
| 原SafePost专项 | 27 | 0/0/0 |

fixed和HTTP包含在④完整664内，不重复累计；SafePost独立脚本的27项不由unittest discover收集。①按检查断言计数，与unittest方法数不是同一口径。完整④Fake底层调用105，默认传输哨兵调用0，连接/DNS阻断0。每个子进程有1次urllib3 IPv6 socket构造被拒绝，未创建socket；不能写总阻断次数0。

执行的是已有直接ASGI同步驱动和临时SQLite，不是生产线程池/Uvicorn/TCP测试。三策略同当前消息、Selective相关负面偏好、电影/引用Validation、失败登记/guard/连接释放、完成重放、profile冲突、raw/凭据隔离均有实际断言。不同请求的SafePost和Session身份不同且关闭后无Session认证/Cookie污染。

调试记录：首轮完整662项有1个旧测试错误，旧用例假设任意协议标签可通过预检；按本轮严格配置要求改为拒绝并不回显。随后664项有1个缺失策略错误分类断言失败；显式补充预检类型校验后最终664全绿。没有放宽源码、网络或TLS检查，也未修改③或safe_transport。

## 部署边界

默认仍为Mock，health的real仅是配置模式。真实TLS、CA内容、代理CONNECT、供应商费用、Uvicorn、TCP取消、生产线程池及崩溃恢复未验证。单进程单worker及进程内user guard限制保留，不能自动接管stale请求。CA文件TOCTOU、③模块级Key缓存和任意可信Python注入边界仍存在。

本轮未安装依赖、改归档或requirements、改数据库/Schema、启动服务、读取真实凭据或执行Git写操作。正式模型冒烟必须另行授权。
