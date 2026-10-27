# requests真实传输路径的无网络测试（14B-3J）

## 运行入口

从D:\agent-memory使用既有venv：

执行前将 `<approved-venv-python>` 替换为已批准Python环境的解释器绝对路径。

~~~powershell
& '<approved-venv-python>' -B -X utf8 tests/test_requests_transport_offline.py
~~~

独立脚本入口创建全新子进程；不要把run_child导入服务运行。该套件使用unittest动态装载，不依赖pytest自动发现。没有新增依赖。

本批次2026-10-25最终结果：25项通过、失败0、错误0、跳过0，退出码0。subTest不另加测试数。Fake适配器调用38，合成策略拒绝3；网络阻断器1次，其中socket构造阻断1次、其余连接/DNS等阻断0次。urllib3导入时进行IPv6能力探测，socket构造始终抛OSError，因此无真实socket创建；没有放行loopback。不得把此结果写成“阻断器0次”。

## 安全隔离及辅助工具修正

子进程从创建时就只接收固定合成环境，不复制父进程os.environ；在临时目录设置合成HOME/USERPROFILE/NETRC。真实③及dotenv禁止导入，已有缓存导致拒绝。首次requests导入前安装审计钩子和socket/DNS阻断；winreg访问也拒绝。默认HTTPAdapter.send被失败关闭拦截，只有本套件显式挂载的FakeAdapter可返回Response。

配置发现函数替身仅提供合成环境/代理数据：requests Session的prepare_request、merge_environment_settings、resolve_redirects、rebuild_auth和rebuild_method仍执行已安装库真实实现，没有全局改写其语义。requests自己的Windows proxy_bypass_registry及urllib的代理发现替换为合成来源；这是隔离真实系统配置，不是生产策略。Windows回落测试把已安装标准库getproxies函数体绑定到两个合成提供器，验证环境优先、空环境才回落；未读取注册表。

初次辅助工具执行因urllib3 socket能力探测被BaseException阻断，未进入用例。随后工具执行发现requests有独立注册表发现路径、静态断言误读了被替换方法，以及两项合成输入/异常断言不准确。均仅修正本轮新增测试：socket构造仍始终拒绝，预期能力不可用采用OSError；注册表发现替身补全；保留原方法用于静态断言；使用真正非法netrc token和实际ValueError。没有放宽网络隔离、修改库或生产代码，也未删除失败用例。最终25项全绿不掩盖上述辅助工具调试轮次。

临时文件只在本轮TemporaryDirectory内创建/清理，不触碰既有用户成果。日志仅捕获本轮root logging；断言不打印Authorization或正文。未验证任意生产日志配置；测试隔离不是针对恶意代码的操作系统沙箱。

## 覆盖矩阵

| 分类 | 直接执行及观察结果 | 证据边界 |
|---|---|---|
| PreparedRequest | 固定合成URL、POST、Bearer、UTF8字节正文；默认verify=True、cert=None、timeout=120；Session trust_env=True，max_redirects=30 | 未调用③，按其post调用形式构造；无真实HTTP发送 |
| 代理优先级 | 显式request代理优先于环境；环境优先于Session代理；proxies={}不能关闭环境代理；trust_env=False隔离环境代理 | 配置发现为合成替身，无真实Windows设置 |
| Windows系统代理 | 已安装stdlib函数体：环境非空不访问回落提供器；环境为空才访问合成系统提供器 | 没有验证实际系统代理、PAC、企业网络或CONNECT |
| netrc位置 | NETRC显式合成路径、默认合成HOME下.netrc均被读取；缺失文件不失败 | 审计限制netrc文件只在本套件临时目录 |
| 认证优先级 | netrc Basic覆盖仅显式Authorization头；显式auth参数优先于netrc；跨主机redirect可应用新目标自己的netrc | 不代表业务已禁止隐式netrc |
| 非法netrc | 默认忽略语法错误并继续；raise_errors=True抛NetrcParseError | 默认不是fail-closed，需生产策略另行决策 |
| CA选择 | 默认True；REQUESTS_CA_BUNDLE优先CURL_CA_BUNDLE；显式CA路径优先环境；trust_env=False忽略环境CA | 合成路径只观察传输kwargs，不打开真实CA、不验证握手 |
| CA/代理异常 | cert_verify遇不存在合成CA路径抛OSError；畸形IPv6代理URL解析抛ValueError，没有连接 | 未验证真实证书链、代理认证和网络故障 |
| 301/302/303 | POST转GET且body清空；同源Authorization保留 | Session真实重定向流程+Fake Response |
| 307/308 | POST及body保留；跨主机认证剥离，但body仍可转发；HTTPS降HTTP也可转发body | 默认无目标allowlist，不是安全策略已生效 |
| redirect配置 | allow_redirects=False只发送一次；max_redirects限制触发TooManyRedirects；各跳保留timeout=120和verify=True | 不代表固定③已传allow_redirects=False |
| 合成策略 | 仅测试FakeAdapter中HTTPS固定目标白名单与verify必须为True；未知主机/降级或非True验证参数拒绝 | 仅测试模型，未接入任何业务传输 |
| timeout | Session到Fake的实际kwargs为120；HTTPAdapter源码确认scalar绑定connect/read；urllib3 Timeout对象验证两者120、total=None | scalar映射部分是静态源码+对象验证，没有执行真实HTTPAdapter.send或慢连接；不是整轮deadline |

全部域名使用.example.invalid，认证、正文和路径均为合成值。未调用verify=False请求，也未用关闭TLS验证解决测试失败。合成策略检查只验证其拒绝分支，不声称requests默认禁止verify=False。

## 已证实与未证实

已证实：当前requests 2.34.2在上述合成配置下的请求准备、认证合并、CA参数选择、重定向及解析错误行为。

业务安全策略：本轮没有任何生产实现或启用。合成严格Fake仅是可执行策略示例，不能计为真实业务策略验收。固定③仍没有显式配置代理、netrc、CA和redirect，详细源码事实见REAL_TRANSPORT_POLICY.md。

未验证：供应商、真实TLS/CA内容、系统代理/PAC、DNS、TCP、企业网关、requests实际网络适配器发送、Uvicorn/线程池、客户端取消及费用。此次不是固定③或业务全链路重跑；既有HTTP、①②④完整回归本轮未执行。

## 发现问题与后续授权

1. 高：默认netrc可能覆盖Bearer；需明确禁止隐式认证或明确注入认证来源。
2. 高：默认redirect可向不批准目标或HTTP降级转发body；需禁止自动redirect或逐跳执行HTTPS目标白名单。
3. 中：环境/系统代理与环境CA可影响真实出口；需要明确trust_env、代理和CA政策，不能仅传proxies={}。
4. 中：非法netrc默认忽略，不保证配置异常统一安全失败；应在明确配置初始化阶段验证并拒绝。
5. timeout不是业务总时限，重定向可能增加底层请求；内部重试和重复计费仍待③确认。

建议后续单独授权设计受控Session/传输注入及fail-closed配置验收，不在本轮修改FixedSourceProvider、RealModelLoaders或固定源码。③需确认正式commit、支持的传输注入接口、参数/重试及模型用途；④可自行提出代理/netrc/CA/redirect工程政策，但实施仍需授权。

本轮未读取真实环境凭据、代理配置、netrc或CA文件，未导入③、执行dotenv、安装依赖、联网、启用Real或执行Git写操作。
