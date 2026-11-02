# 独立安全单次HTTP传输（14B-3M）

## 当前范围

新增api/safe_transport.py及tests/test_safe_transport_offline.py；未绑定Provider、Loader、Adapter、Coordinator或HTTP路由。默认Mock不变。未引入③新版本，不执行③、dotenv、真实网络或凭据读取。本文不是Real启用许可。

## 组件与调用

TransportPolicy是frozen dataclass。必须由应用提供完整批准HTTPS端点元组，没有默认供应商端点；默认禁止代理，使用批准环境的默认CA，连接/读取超时均120，禁止重定向。URL采用严格规范形式，拒绝非ASCII、空白/控制字符、userinfo、query、fragment、百分号编码、反斜杠、点路径、重复斜杠和IP/替代数字主机。非默认端口只有被完整URL显式批准才允许；显式默认端口等非规范写法拒绝，不静默修正。

SafeTransportFactory(policy).create()仅构造SafePost callable，不导入requests、不创建Session、不读CA或环境。实际调用：

~~~python
post = SafeTransportFactory(policy).create()
response = post(url, headers=headers, data=body_bytes, timeout=120)
~~~

签名兼容③post_func(url, headers=..., data=..., timeout=...)。仅接受Authorization: Bearer及Content-Type: application/json两项输入头，正文必须为非空bytes；不解析或修正JSON/Prompt/Candidate。返回requests响应对象，支持③所用status_code及json()。响应及其request对象本身仍含敏感数据，调用方不得打印或记录它们。

timeout可以是与批准值完全相等的正有限scalar或(connect, read)元组，范围(0,120]，拒绝bool、NaN、无穷、零、负数及策略不一致。默认允许③当前scalar120；不同连接/读取值需显式传对应元组。该超时不是整轮deadline。

## 真正发送前的落实

每次HTTP尝试新建局部Session，trust_env=False；拒绝已有auth、Cookie、代理、params、客户端证书、非默认verify及response hooks。仅设置局部白名单头，不改requests全局函数。

Session生成PreparedRequest后，安装_SendGuard包装批准的底层Adapter。实际调用adapter.send之前再次检查：

- URL必须等于本次批准地址且在精确白名单中；
- method=POST、body为原bytes且逐字一致；
- 最终头集合及值完全匹配，包括Authorization和Content-Length；
- Cookie、额外认证头及response hooks不得存在；
- stream=False、cert=None、proxy映射、verify及timeout完全匹配；
- Session仍保持trust_env=False且无认证/Cookie/代理等污染；
- 企业CA文件仍存在且SHA256一致；
- 本调用底层Adapter尚未发送过，最多委托一次，即使委托抛异常也不重试。

Session.send的allow_redirects固定传False，不允许调用参数覆盖。requests会为部分3xx准备Response.next，但不会发送第二跳；单次委托guard进一步阻止第二次底层发送。该flag在requests到Adapter之间被消费，不是Adapter.send本身的参数，不能声称在那里检查了不存在的allow_redirects键。测试分别验证固定调用和五类3xx无第二跳。

成功和异常路径均finally关闭Session及Adapter，包装Adapter的关闭幂等。响应使用非流式读取后返回；默认HTTPAdapter(max_retries=0)，没有组件外层重试，没有普通requests.post回退。

SafePost接受可选session_factory/adapter_factory以供受信任应用测试注入。它们是Python可信代码扩展点，不能由HTTP请求提供；组件不能证明任意恶意Callable内部不联网或不窃取数据。正式默认工厂使用requests.Session和HTTPAdapter。

## 代理与CA

代理模式disabled为默认；explicit只允许策略内规范http/https代理URL，不支持userinfo代理凭据、SOCKS、环境或系统自动发现。HTTPS请求只传批准的https代理映射；环境/netrc/系统发现哨兵一旦调用即使测试失败。未测试真实CONNECT或代理认证。

CA默认模式传verify=True，trust_env=False排除REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE。它信任已批准安装环境的默认CA，不证明当前安装目录/CA内容完整。approved模式要求显式绝对Path及SHA256；实际调用前及Adapter委托前读取并校验。测试只使用临时合成文件，未读取真实企业证书。哈希检查到TLS库读取文件仍存在TOCTOU窗口，部署必须控制文件写权限/不可变材料；本组件不声称消除此窗口。

策略digest仅包含非凭据配置的规范JSON SHA256，未接入现有dependency_profile或请求指纹；未来绑定时需另行审批。路径和目标本身属于受控部署配置，不应填入秘密。

## 错误与隐私

SafeTransportError只允许固定code：invalid_transport_policy、invalid_transport_request、transport_policy_violation、invalid_approved_ca、transport_failed。实际I/O边界和关闭失败不输出原始异常，使用from None抑制默认链式打印。组件不写日志。未知异常也只在这个独立I/O边界转成安全transport_failed，不生成成功/200或合法空结果。

③未来可能捕获该异常并执行其原重试，本模块只限制一次调用的发送次数，不替③改变重试、费用或状态机。捕获日志的无合成标记证据不等于任意代理、服务器、调试器和供应商日志都安全。

## 运行与本轮结果

使用现有venv，脚本自行创建合成环境子进程，不复制父进程环境；禁止③和dotenv导入，拒绝敏感文件、socket/DNS和注册表访问。

执行前将 `<approved-venv-python>` 替换为已批准Python环境的解释器绝对路径。

~~~powershell
$python = '<approved-venv-python>'
& $python -B -X utf8 tests/test_safe_transport_offline.py --import-only
& $python -B -X utf8 tests/test_safe_transport_offline.py
& $python -B -X utf8 tests/test_safe_transport_offline.py --regression
& $python -B -X utf8 tests/test_requests_transport_offline.py
~~~

2026-10-26本轮最终执行：

| 组 | 结果 | 阻断及Fake计数 |
|---|---|---|
| 导入/Factory探针 | 通过 | requests导入0，环境读取被哨兵禁止，socket/网络/Fake均0 |
| 新专项 | 27通过，失败0、错误0、跳过0 | Fake发送18；socket创建阻断1，其余连接/DNS阻断0 |
| 相关既有回归 | 194通过，失败0、错误0、跳过0 | Fake发送0；socket创建阻断1，其余连接/DNS阻断0 |
| 14B-3J库行为回归 | 25通过，失败0、错误0、跳过0 | Fake适配器38；socket创建阻断1，其余连接/DNS阻断0 |

上述socket创建阻断是urllib3导入阶段IPv6能力探测：构造器抛OSError，没有创建socket。不能写成总阻断次数0。专项验证篡改PreparedRequest及send参数时，Fake底层发送次数为0；同时验证默认requests.post被失败哨兵替换仍成功，以及传输错误不触发第二次发送。

194项覆盖既有HTTP89、Mock、共享guard、请求依赖绑定、配置加固、两个Real Adapter、Loader和Coordinator；HTTP89包含于194，不重复累计。使用已有offline_asgi的直接同步执行器，不是生产线程池、Uvicorn、TCP或取消测试。没有运行需要导入③的固定源码全链路、完整④/①/②套件；不引用历史完整回归冒充本轮结果。

调试轮次：专项首轮27项有1错误，因执行器过度禁止trust_env=False下的纯代理映射；修正为只允许该模式并保留实际发现阻断。相关回归首轮194项有121错误，因合成进程缺默认临时目录及socket函数替身不兼容既有patch；仅修正新增执行器，临时资源固定在可写测试根目录，socket类接口保留但构造仍拒绝。未放宽网络、删除失败用例或修改既有测试。最终均重新执行通过。

## 尚未证明及后续

没有真实TLS/CA解析、DNS、代理CONNECT、真实服务或供应商验证；HTTPAdapter实际网络发送未执行。没有验证恶意Python工厂、系统注入或进程崩溃防护。

正式绑定需单独授权：确认③类型检查及certainty边界后的新commit/哈希；选择性引入两个③源文件；更新FixedSourceProvider签名/来源校验；通过post_func和llm_call_func显式绑定本组件，必要时扩展RealModelLoaders；把无秘密传输摘要纳入现有profile声明；补充固定③+安全传输+Fake Adapter+真实路由/SQLite验收。不得因本模块通过测试而读取Key、启用Real或自动执行真实API。
