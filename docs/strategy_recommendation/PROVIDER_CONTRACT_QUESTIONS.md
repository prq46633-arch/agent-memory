# 给③的正式契约确认清单（14B-3H）

日期2026-10-25。本文件仅准备协调内容，没有发送消息、确认最终契约或授权真实调用。

## 已解决及仍待确认（14B-3P）

| 项目 | 当前结论 |
|---|---|
| 最终源码 | 已确认319ab0fcc77953d7f890bc125fe75036278d949e；摘要见BOUND_SAFE_PROVIDER.md |
| Candidate协议 | 已确认v0.6，v0.7草案不是当前接入规范 |
| source_text | 严格等于current_message，③覆盖、④严格校验；recent_dialogue显式None |
| strength/layer/intent/seen | 已确认修正归③；④不重复修正 |
| certainty | 批准源码对缺失、bool、非有限、越界及非法类型置0.5 |
| 非字典Candidate | ③丢弃已确认；④仍检查raw_parsed并拒绝含非法Candidate结果 |
| raw_parsed | 在覆盖source_text及修正前深拷贝；仅供评估，不进正常存储/HTTP |
| 注入 | post_func与llm_call_func存在；方案A绑定安全post，保留③解析和重试 |
| max_attempts | ③支持配置；④批准总尝试固定3次，不开放前端参数 |
| 仍待确认 | 供应商幂等/重复计费、官方Python/平台/依赖支持范围、服务端参数接受范围及凭据生命周期运维约定 |

当前默认Mock，真实API未验收。③确认不替代凭据初始化、生产导入、
网络/Uvicorn及费用预算的独立授权。工程绑定不是供应商验证。

## 历史提问原文（14B-3H；已解决项以上表为准）

1. 最终正式commit是否仍为62fe36d7aba77cc42cf8c0fd9eb233c670ba1af7？请确认四文件：
   - src/__init__.py与src/memory_extractor/__init__.py：SHA256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
   - extractor.py：790d041c99a7c327fbeaaabdfe38b7a1e52b0b33d51a855f53c0c06dbb298715
   - llm_utils.py：738f2a89e0bd507ca150ee2432cef5a5e14ebc6d9240ab009ce3fd718e23d7cf
   如变更，请重新提供版本与hash，不能静默替换。
2. 正式Candidate协议是v0.6还是当前v0.7草案？请给完整字段、枚举、必填/空值规则及status=ok/empty/error边界。current_request缺失或None是否正式允许？④目前仅在Adapter边界规范化为{}。
3. source_text是否保证与current_message逐字一致？④要求严格一致，不接受模型改写或从历史补全。recent_dialogue=None是否正式保证只抽取本轮？
4. 缺失strength补medium、movie强制event、非法intent改assert、seen等修正规则是否正式批准？请逐条确认，特别是英文线索修正seen与中文输入的责任边界。④目前不重复修正。
5. 非dict Candidate被③跳过、非法字段/value/evidence等可能引发异常的处理是否是预期？哪些应返回error、哪些应拒绝？不得把非法Candidate静默解释为合法empty。
6. raw_parsed是否指物理修正前的深拷贝JSON，而不是原始HTTP包装？它只供离线评估，④不传入MemoryStore、快照或HTTP；如未来要保存评估数据需另行批准。
7. extract_memories(user_id,session_id,current_message,recent_dialogue=None)和call_llm(prompt,system_prompt=None,temperature=0.0,max_attempts=3)是否为正式同步接口？call_llm是否正式支持④推荐Prompt，而不仅是抽取？success包装parsed的合法类型和失败语义是什么？
8. deepseek-chat、max_tokens=8192、stream=False、抽取temperature=0.0、推荐temperature可接受范围是否正式支持？哪些硬编码参数未来可配置？不得为未提供参数编造映射。
9. max_attempts=3是否确指总尝试3次？timeout=120是否为每次requests连接/读取超时？非200/非法JSON/空或截断不sleep，异常sleep(1)包括最后次是否预期？推荐同样最多3次，整轮最多6个应用post（redirect可能额外请求）是否接受？
10. 供应商端是否有幂等键或用量核查能力？超时/连接断开后可能已处理并计费，重试可能重复计费；请确认已知边界，不能凭本地请求ID承诺免费或无重复。
11. 官方支持的Python、位数及requests/python-dotenv版本是什么？本地观察环境为3.13.7 32位Windows，requests2.34.2、python-dotenv1.2.4；这是观察到的兼容环境，不替代③支持声明。请提供依赖清单与离线测试建议。
12. 导入时load_dotenv及Key缓存是否正式初始化约定？是否允许后续通过批准的传输注入控制代理/netrc/TLS/redirect？任何源码变化应重新审查，不能在④暗中修补候选代码。

## ④可以独立决定的工程事项

- 依赖与wheel长期归档、哈希锁、解释器记录、无密钥预检报告和安装验收清单。
- 请求级不可变身份、延迟构造、completed不调用模型、单进程共享用户guard及前端未知状态提示。
- HTTP白名单投影、不输出raw_parsed或内部错误、日志保密清单。
- 提出显式代理/netrc/CA/redirect策略并设计合成传输测试；不代表已获生产改动或真实联网许可。
- 部署单worker、排空关停、只读人工核查流程文档。

这些决定不应修改Candidate语义、③内部修正/重试、Coordinator状态机或供应商费用承诺。工程实现仍受每轮授权范围约束。

## 必须单独获得用户授权

安装或更换依赖、修改锁文件/生产传输、读取真实凭据或触发dotenv的生产导入、启动Uvicorn及网络联调、实际API调用和费用预算、数据库/状态机修改。③回复不能代替这些授权。

## 历史建议顺序（当前源码及离线绑定阶段已完成）

先固定正式源码/协议→复核profile与参数映射→批准可复现归档与合成PreparedRequest测试→离线重新验收→分别批准凭据初始化和严格预算的合成数据真实冒烟。只用合成消息，先1轮并明示最多应用调用次数与redirect风险；供应商计费/超时未知立即停，不自动换request_id或扩大样本。不得把health real或static_preflight_passed当调用许可。

依据：固定extractor.py、llm_utils.py，④adapters/real_extractor.py、real_recommender.py，api/dependency_binding.py、fixed_source_provider.py、real_loaders.py及OFFLINE_FIXED_SOURCE_TESTS.md。本轮为静态检查，没有执行模型函数或测试。
