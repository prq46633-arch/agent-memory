# DeepSeek 在线接入与三策略评估

日期：2026-10-29。前端业务代码基于 `d9d1bddfbedad98ba3f712b1a6be1a30914e580b`，分支 `frontend-unified-runtime`。

结论：**本机凭据格式问题已修复，DeepSeek实际连通；在线小样本6/6通过，真实页面9/9通过。** 模型为④现有绑定中的 `deepseek-chat`，温度0，使用批准的固定源码、SafePost传输和片库副本。没有改④原工作区或冻结HTTP协议，没有使用响应替身。

## 认证问题与处理

首次配置非空，但密钥值混入额外字符。8002可启动，业务首轮实际返回500 `chat_turn_failed`；独立单次供应商探测返回401。

原请求body/ID未覆盖或换号重发。只读核对本轮独立运行库，原记录终态为failed，只有1条用户消息、0条助手消息和0条记忆。原评估文件及账本保留，不重试该失败ID。

根据用户随后提供的密钥内容，核对本机配置，只保留其中唯一完整密钥。独立探测实际返回200并取得预期JSON；通过 `--resume` 重启8002，使新进程读取修正配置，保留原数据库和失败记录。凭据没有输出或进入Git。

## 在线评估：6/6通过

两条固定偏好分别用三个独立用户：长期喜欢科幻、长期排斥恐怖。每个先发真实聊天建立记忆，结束后新建会话，用相同中性请求推荐三部电影。No是无历史记忆对照，不按历史偏好约束判失败。

| 偏好 | 策略 | 结果 | 推荐轮耗时 | 已完成原ID重放 |
|---|---|---|---:|---:|
| 喜欢科幻 | No | 不引用记忆，返回3部候选 | 2108ms | 20ms，一致 |
| 喜欢科幻 | All | 引用正确记忆，3部均含Sci-Fi | 2313ms | 15ms，一致 |
| 喜欢科幻 | Selective | 引用正确记忆，3部均含Sci-Fi | 2122ms | 25ms，一致 |
| 排斥恐怖 | No | 不引用记忆，返回3部候选 | 2488ms | 14ms，一致 |
| 排斥恐怖 | All | 引用正确记忆，3部均不含Horror | 2065ms | 31ms，一致 |
| 排斥恐怖 | Selective | 引用正确记忆，3部均不含Horror | 1946ms | 18ms，一致 |

共12个成功的新聊天轮次（6次建立记忆、6次推荐评估），另对6次已完成推荐用完全相同body/ID各重放一次，响应一致。不是失败后的整轮重试。所有种子记忆的类型、对象、层级、值、态度正确，返回候选非空，引用ID完整，响应保存成功，部分成功/未知状态没有被冒充为成功。

本次六个推荐轮端到端耗时1946–2488ms，中位数2115ms；已完成回执重放14–31ms。只是这一轮观测，不用于推断吞吐、稳定延迟或策略性能排名。

## 真实浏览器：9/9通过

使用实际8765页面和8002服务，Playwright/Edge不拦截HTTP：

1. real服务与原8000 Mock同时可用。
2. 页面读取已结束的真实模型会话，推荐正常，历史执行状态null仍显示未知。
3. 新建获得后端实际新sid，使用独立创建请求。
4. 同一会话用No发送实际新一轮：成功、无记忆引用、卡片展示、对应pending清除。
5. 同一会话切All：正确引用既有科幻记忆，成功保存和展示。
6. 同一会话切Selective：正确引用记忆，成功保存和展示。
7. 刷新恢复相同会话、3条本地回执及真实抽取的科幻记忆。
8. 切demo仍有12部片库，切回backend4恢复8002的独立用户/会话/回执。
9. 结束后6条历史保留，输入变为只读，浏览器JavaScript错误为0。

浏览器另产生3个成功的新聊天轮次，三策略的request_id各不相同，且只有前一轮确认完成后才发送下一轮。该成功流程最终无遗留pending。最初失败评估的原材料独立保留，且已核对为failed终态。

截图已人工查看：中文实际正常显示，真实记忆及引用编号可见。部分旧终端的中文输出编码不匹配，不是服务响应或页面乱码。

## 证据与复现

可追溯摘要：[在线结果JSON](deepseek-online-results-20261029.json)。原始材料仅保存在本机 `D:/课程作业/agent memory/outputs/unified_runtime_20261029/`：

- `deepseek-evaluation-01.json`、`deepseek-connectivity-01.json`：首次失败及401，保留原记录。
- `deepseek-connectivity-02.json`：格式修复后的200探测。
- `deepseek-evaluation-02.json`：实际6案例的原始响应、记忆、检查、耗时和已确认操作。
- `deepseek-server-resume-20261029.txt`：静态门禁及复用运行库启动记录。
- `deepseek-browser-01/results.json`：9项实际浏览器检查、原请求及响应。
- `deepseek-browser-01/real-chat.png`、`real-memory.png`：实际界面截图。

继续体验：打开 http://127.0.0.1:8765，选择backend4，连接设置为 `http://127.0.0.1:8002`。可用测试用户 `17932474229261` 查看科幻记忆及会话14；该验收会话已结束，可新建继续。原8000仍是Mock，demo仍为原规则演示，两者都不自动变成真实模型。

复现先按 [DeepSeek本地运行说明](deepseek-local-runbook.md) 恢复8002，再执行评估。新的评估输出不得覆盖旧文件。浏览器复现：

```powershell
$env:NODE_PATH='C:/Users/123/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules'
$env:BROWSER_CHANNEL='msedge'
$env:DEEPSEEK_EVALUATION='D:/课程作业/agent memory/outputs/unified_runtime_20261029/deepseek-evaluation-02.json'
$env:DEEPSEEK_LIVE_OUTPUT='local-real/another-deepseek-browser-run'
node scripts/check_deepseek_live.cjs
```

复现浏览器会再发3个明确的新聊天轮次并结束测试会话，会产生实际模型调用。

## 仍需优化

- 一个“科幻/Selective”案例的3条推荐理由全部为英文，中文输入下的语言一致性有改进空间；前端按原返回展示，没有擅自翻译或改写理由。需后续与④讨论prompt语言约束，不能私改批准源码或profile。
- 每个用户仅一条明确偏好，无法证明Selective在大量、矛盾或跨时间记忆中的筛选优势。下一轮应扩展多偏好、反向偏好、模糊表达、长记忆及重复试验。
- 本轮无人工盲评、用户满意度、token成本或联网影片事实核验。No/All/Selective均通过对应契约，不代表效果相同或某策略最佳。
- 仍受v1.0没有请求状态查询、游标分页和公开恢复接口的限制；本轮没有为此修改后端。原有61项demo、117项契约、31项浏览器契约及13项实际Mock联调保留于 [实现报告](unified-runtime-report-20261029.md)。
