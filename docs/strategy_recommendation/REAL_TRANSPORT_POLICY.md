# Real HTTP传输策略决策表（14B-3H）

## 当前状态（14B-3P，2026-10-27）

③最终批准提交为319ab0fcc77953d7f890bc125fe75036278d949e，Candidate采用v0.6。
③与④SafePost已完成受控离线绑定；默认仍为Mock，尚未进行真实API、
TLS握手、Uvicorn或供应商联调。当前实现依据为BOUND_SAFE_PROVIDER.md、
api/transport_binding.py和api/fixed_source_provider.py，不是旧计划。

## 当前生产绑定政策

| 项目 | 当前已实施策略 | 证据边界 |
|---|---|---|
| 目标/重定向 | 精确HTTPS白名单、禁自动重定向、PreparedRequest及发送参数复核 | Fake Adapter，不是真实供应商/TLS |
| 代理/netrc | trust_env=False；无隐式代理/netrc；显式代理须policy批准 | 合成配置，不读取真实设置 |
| TLS/CA | 验证开启、拒绝verify=False；自定义CA须批准路径和摘要复核 | 不证明真实证书链/企业代理可用 |
| 重试 | ③每阶段总尝试3次；异常仅前两次sleep；④无额外重试 | 实际③+Fake，不消除重复计费 |
| 超时/费用 | 120秒为每次连接/读取超时，不是整轮deadline；最多抽取3+推荐3次应用尝试 | 不等于费用或整轮耗时上界 |

当前实现及配置以BOUND_SAFE_PROVIDER.md及transport_binding.py为准。
真实凭据导入和网络须单独授权，不能以旧默认requests行为代替安全绑定。

## 以下为14B-3H历史设计原文，不代表当前实施状态

下文旧commit、未生效标记、sleep规则及测试计划只描述当时批次。
原日期和历史测试陈述保留；不得用下文“当前/未实施”描述3N-B之后代码。

日期：2026-10-25。本文是待批准策略，不改变当前传输行为。没有读取代理值、netrc、实际CA路径、凭据，没有连接网络或运行测试。固定③候选commit为62fe36d7aba77cc42cf8c0fd9eb233c670ba1af7，尚非最终契约确认。

## 源码基线与证据等级

固定src/memory_extractor/llm_utils.py的call_llm使用requests.post(URL, headers=..., data=UTF8 JSON bytes, timeout=120)。没有显式proxies、auth、verify、cert或allow_redirects。requests.api.request每次创建Session；当前requests 2.34.2的Session默认trust_env=True、verify=True、auth=None、proxies={}。这是静态源码事实，不代表本机实际代理、认证和CA取值已检查。

下表的“既有测试”指14B-3D固定源码+Fake requests.post及直接ASGI测试，非本轮执行；该Fake在Session准备之前截获请求。因此验证了传入post的URL/头/字节/timeout，未验证PreparedRequest和真实TLS、代理或重定向。

| 项目 | 源码事实 | 既有测试证据 | 尚未验证 | 建议政策（未生效） | 需③确认 / 需单独授权 |
|---|---|---|---|---|---|
| 环境和系统代理 | sessions.py:492/845及utils.get_environ_proxies读取代理配置；Windows urllib.request.getproxies在无环境代理时可回落注册表；当前未传proxies | Fake只接受固定目标URL；没有读取实际代理 | 实际路由、代理认证、CONNECT与出口 | 默认拒绝隐式代理；确需代理时显式批准地址、协议、出口与认证生命周期，禁止凭据日志；不能以proxies={}假定禁用环境代理 | ③确认传输接口责任；显式Session/传输注入及合成测试另获实现授权；真实代理测试另授权 |
| netrc/认证 | Session.prepare_request在无显式auth且trust_env时调用get_netrc_auth；已有Authorization头不阻止该路径。HTTPBasicAuth可覆盖Bearer；redirect rebuild_auth也可能重新应用netrc | Fake确认传入post的Bearer格式，未验证最终PreparedRequest | 最终发送的Authorization、重定向后认证 | 禁止隐式netrc，明确认证来源；只在批准HTTPS终点发送Bearer；不读取真实netrc做核验 | ③确认允许传输配置方式；合成netrc/环境替身的PreparedRequest测试需另轮实施 |
| TLS/CA | verify=True；merge_environment_settings可用REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE替代默认；adapters.cert_verify否则使用certifi的默认CA；证书要求CERT_REQUIRED | 无TLS握手测试 | 企业代理、证书链、主机名、有效CA及安装证书字节完整性 | 必须验证TLS；允许经审批且固定哈希的CA材料，不得verify=False；证书错误安全失败，不自动换CA/降级 | ③确认部署支持边界；读取实际配置/证书及网络握手需单独授权 |
| 重定向 | allow_redirects默认True，最多30次；301/302/303可能将POST改GET/清除body；307/308通常保留body。rebuild_auth会按主机/端口/协议规则移除认证，不能阻止body被转发 | Fake只观察初始URL，无redirect链 | Location出口、307/308泄露body、协议降级、附加请求 | 优先禁止自动重定向并安全拒绝3xx；若业务必需，显式同源HTTPS及目标白名单、次数预算，禁止跨主机/降级转发 | ③确认供应商是否需要redirect；生产改动需单独批准，本轮不改固定源码 |
| 超时与重试 | scalar timeout=120变成connect/read各120秒，不是整轮deadline；HTTPAdapter默认retry=0，但③每阶段最多3次总尝试 | Fake验证120、总尝试及Fake sleep；无真实慢连接/读流 | DNS、分段慢读、请求已收取但响应丢失、供应商计费 | 保留现有待确认算法，不自动重跑业务；明确调用次数预算、前端等待策略及未知状态核查 | ③确认3次、sleep与计费语义；deadline/取消/重试改动需单独批准 |

trust_env=False会同时影响环境代理、netrc和环境CA，不能只修改一个开关就宣称传输全部安全。当前代码没有实施上述建议，不应在启动指南中写成已经禁用这些默认行为。

## 后续无网络测试设计（尚未实施）

使用requests真实Session准备流程和严格Fake HTTPAdapter.send，而不是仅替换requests.post。合成代理/CA/netrc提供器只返回测试值；禁止访问真实文件、环境秘密或注册表；socket及DNS保持独立阻断计数。禁止通过放行loopback验证。

- 断言PreparedRequest.method、URL、Authorization的预期类型及body字节；不打印值。
- 测试合成netrc认证是否覆盖显式Bearer，并验证批准策略能拒绝/排除该来源。
- 对合成环境代理、显式代理、trust_env选择及CA优先级观察传输kwargs；不声称验证TLS握手。
- Fake返回301/302/303/307/308及跨主机、HTTPS到HTTP的Location；逐跳断言次数、目标、方法、认证和body，越界立即失败。
- 通过Fake连接/读取异常检验分类及次数；保留③算法。网络阻断器计数与Fake调用数分开报告。
- 不创建第二套JSON/Candidate解析器；仍执行固定③真实函数。
- Session层Fake只能证明本地参数和请求准备，真实供应商、代理、TLS与费用仍需单独联调。

## 重试、费用与敏感信息

源码call_llm：非200、空/None content、finish_reason=length、content非法JSON均continue，不sleep；传输或响应包装解析异常进入广泛except，sleep(1)，包括最后一次。每阶段最多3个应用层post，完整聊天最多抽取3+推荐3=6；抽取耗尽时不执行推荐。redirect额外请求不受这个6次上界约束，不能把6称为底层网络请求上界或费用上界。timeout不是6×120秒整轮硬上限。

重试可能在供应商已处理后重复发送，request_id登记不提供供应商幂等。客户端等候超时不等于同步任务停止，不允许因此换新ID或并发重跑。费用和供应商幂等支持未验证。

③只打印异常类型但仍返回内部error内容；④Adapter不公开原错误。requests/urllib3日志配置及http.client调试输出可能记录URL、请求字节；生产禁止wire debug、完整头/body及原始异常。既有测试只证明本轮捕获日志和合成标记未泄露，不能证明部署日志、代理日志或供应商日志。

静态依据：venv Lib/site-packages/requests/{api.py,sessions.py,auth.py,utils.py,adapters.py}，E:/python/Lib/urllib/request.py的getproxies及http/client.py的debuglevel发送输出；未调用这些配置发现函数。相关边界见REAL_DEPLOYMENT_CHECKLIST.md。
