'use strict';
// Browser-only UI copy. Never changes form values, messages, API bodies or model settings.
(function(root){
  const key='yingji:ui-language',sources=new WeakMap(),attributes=new WeakMap();
  let language='zh';try{if(localStorage.getItem(key)==='en')language='en';}catch{}
  const zh={
    'After a timeout or disconnect, query the original request status. A confirmed completed response can be retrieved without resending. Keep pending requests until the backend confirms their state. Partial success retains completed results.':'超时或断连后，可查询原请求状态。已确认完成的回执可以直接取回，无须重新发送。状态未确认前请保留待确认请求，部分成功的操作结果也会保留。',
    'Inspect local confirmations and query the original request status without resending.':'查看本地确认记录，查询原请求状态，无须重新发送。',
    'user_message':'用户消息保存',
    'skipped':'已跳过',
    'Query request status':'查询请求状态',
    'Original request status':'原请求状态',
    'Original response confirmed. No message was resent.':'已确认原始回执，没有重新发送消息。',
    'The original response was retrieved without generating a new turn.':'已取回原始回执，没有生成新轮次。',
    'The original request is retained. This query does not retry or cancel it.':'原请求仍被保留，本次查询不会重试或取消请求。',
    'Effective memory status':'有效记忆状态',
    'Active for this session':'对当前会话有效',
    'Not active for this session':'不对当前会话生效',
    'Explicit exclusion remains active until corrected':'明确排除条件继续生效，直至被纠正',
    'Preference strength follows the saved evidence':'偏好强度依据已保存证据处理',
    'Viewing fact currently excludes this movie':'这条观影事实目前会排除该影片',
    'This fact does not currently exclude this movie':'这条事实目前不导致排除该影片',
    'Viewing events and memories keep their own history. Recommendations use their effective state after corrections.':'观影事件和记忆分别保留历史，推荐使用纠正后的有效状态。',
    'Effective status is unavailable. The stored source record is shown below.':'暂时无法查询有效状态，下面展示已保存的原始记录。',
    'Evidence:':'依据：',
    'Processing':'处理中','Completed':'已完成','Backend review required':'需要检查后端状态',
    'registration':'请求登记','extraction':'偏好抽取','intent':'意图判断','memory_write':'记忆保存','memory_retrieval':'记忆选择','recall':'候选召回','selection':'模型选片','validation':'事实核验','reply':'回复生成','assistant_message':'回复保存','memory_usage':'使用反馈','receipt':'回执保存','history':'会话上下文','running':'处理中','confirmed':'已确认','failed':'失败',
    'Personal viewing supports catalog search, wanted films, viewing dates, rewatches and opinions on updated services. Manual memory entry and text preview/save are available in My Memory. Pause/restore, task continuation and permanent session deletion remain unavailable.':'个人观影支持片库搜索、想看、观看日期、重看及评价。我的记忆支持手动录入和文字预览保存；暂不支持暂停／恢复记忆、延续任务或永久删除会话。',
    'Preview text':'文字抽取预览',
    'Add memories directly or preview text and save selected facts.':'可手动录入记忆，或先预览文字抽取结果，再勾选保存。',
    'Add memories directly or preview text and save selected facts. Soft-delete retains history. Pause and memory restore are unavailable.':'可手动录入记忆，或预览文字抽取后勾选保存。软删除会保留历史，暂不支持暂停或恢复记忆。',
    'User ID':'用户编号',
    'Real service unavailable · Read-only':'真实服务暂不可用 · 只读',
    'The real movie service is not ready. Start the real backend, then refresh status.':'真实电影服务尚未就绪。请启动真实后端，再点击刷新状态。',
    'This app connects directly to the real movie service. Choose No Memory, All Memory or Selective Memory for each turn.':'页面直接连接真实电影服务，每轮可选择无记忆、全部记忆或选择性记忆。',
    'Your conversations, saved preferences and viewing records belong to the selected user. Review extracted preferences in My Memory.':'对话、已保存偏好和观影记录均属于当前用户，可在“我的记忆”核对提取结果。',
    'Saved':'已保存',
    'Yingji':'映迹','CINEMA & MEMORY':'电影与记忆','Yingji · Cinema & Memory':'映迹 · 电影与记忆',
    'Movie Chat':'电影对话','My Memory':'我的记忆','Watchlist':'观影清单','Collection':'片库',
    'Mode':'模式','Demo':'演示','Demo user':'演示用户','Demo user A':'演示用户 A','Demo user B':'演示用户 B',
    'Interface language':'界面语言','Language':'界面语言',
    'Interface language only. Replies follow your input language.':'仅切换界面语言，模型继续跟随输入语言回答。',
    'Yingji, return to movie chat':'映迹，返回电影对话','Main navigation':'主导航',
    'How it works':'使用说明','Got it':'知道了','Close dialog':'关闭弹窗','Close conversation history':'关闭历史对话',
    'Conversation history':'历史对话','Start a new conversation':'新建对话','Search conversations':'搜索对话',
    'Enter a conversation title':'输入对话标题','No past conversations yet':'暂无历史对话',
    'Connecting to your movie companion…':'正在连接你的电影助手…','Motion: On':'动效：开启','Motion: Off':'动效：关闭',
    'My avatar':'我的头像','User connection':'用户连接','Choose your chat avatar':'选择聊天头像','Your cinema companion':'你的电影伙伴',
    'CHOOSE YOUR EXPLORER':'选择你的电影伙伴','Who will join your next story?':'谁将陪你开启下一段电影故事？',
    'Choose a companion for your next film.':'为下一部电影选择一位伙伴。','Close avatar picker':'关闭头像选择',
    '10 companions':'10 位伙伴','Chat preview':'聊天预览','I feel like an imaginative film tonight.':'今晚想看一部充满想象力的电影。',
    'Saved in this browser, separately for each user and mode.':'头像保存在当前浏览器中，每位用户和每种模式分别保存。',
    'A curious explorer':'充满好奇的探索者','A steady navigator':'沉稳可靠的领航员','A gentle robotic companion':'温柔贴心的机器人伙伴',
    'A cat roaming the galaxy':'漫游银河的太空猫','A traveler chasing moonlight':'追逐月光的旅行者','A navigator collecting stories':'收集故事的领航员',
    'A pilot full of inspiration':'灵感满满的飞行员','A nimble lunar explorer':'灵巧的月球探索者','Your late-night movie companion':'陪你深夜看电影的伙伴','Let your curiosity grow':'让好奇心不断生长',
    'Avatar updated. Browser storage is unavailable, so it may reset on refresh.':'头像已更新，浏览器暂时无法保存，刷新后可能重置。',
    'Preview':'预览','Use this avatar':'使用此头像','Cancel':'取消','Save':'保存','Close':'关闭','Delete':'删除',
    'backend4 User ID':'Backend4 用户 ID','Connect user':'连接用户','Strategy':'记忆策略','Strategy guide':'策略说明',
    'No Memory':'无记忆','All Memory':'全部记忆','Selective Memory':'选择性记忆','Refresh status':'刷新状态',
    'Connection settings':'连接设置','Local backend address':'本地后端地址','Connect':'连接',
    'Separate state for each address, user and mode.':'不同服务地址、用户和模式的数据分别保存。',
    'Real dependencies':'真实模型服务','Real model':'真实模型','Mock simulation':'模拟演示','Mock simulation · Test only':'模拟演示 · 仅供测试',
    'Service unconfirmed':'尚未确认服务状态','No session selected':'尚未选择会话','Connect a user to begin':'连接用户后开始',
    'Mock backend':'模拟后端','Simulated picks, without real LLM extraction or web search':'模拟片单，不进行真实偏好抽取或联网搜索',
    'Review model results; Health alone does not verify model availability':'请核对模型结果；仅有健康状态不能证明模型可用',
    'Sessions':'历史会话','Session details':'会话详情','Activity & requests':'操作与请求','Available features':'可用功能',
    'Hidden sessions':'已隐藏会话','Hide session':'隐藏会话','Restore session':'恢复会话','Restore':'恢复','Hide':'隐藏',
    'View or resume session':'查看或继续会话','Choose a session':'选择会话','New session':'新建会话','End session':'结束会话',
    'Review and end again':'核对后再次结束','Retry original creation':'重试原创建请求','New conversation':'新建对话',
    'Ended':'已结束','Open':'进行中','Ended · Read-only':'已结束 · 只读','Ended · History retained':'已结束 · 保留历史',
    'Failure archived · History retained':'失败已归档 · 保留历史','Failure archived · This session is read-only':'失败已归档 · 此会话只读',
    'Find your next great film':'发现下一部好电影','Start with what you love. Make every pick more personal.':'从你喜欢的开始，让每次选片更贴近你。',
    'A favorite is where your next story begins':'喜欢过的电影，是下一段故事的起点',
    'Memory strategy for this turn':'本轮记忆策略','Switch each turn. Pending requests retain their original strategy.':'每轮都可切换；待确认请求保留原策略。',
    'Personalized movie picks':'个性化电影推荐','Try personalized recommendations':'体验个性化推荐',
    'Customize your interests':'自定义个人兴趣',
    'This turn skips saved memories and can still save new preferences.':'本轮不读取历史记忆，仍可保存新表达的偏好。',
    'This turn uses all applicable memories for the current viewer.':'本轮使用当前观影对象的全部适用记忆。',
    'This turn selects the saved memories most relevant to your request.':'本轮只选取与当前请求最相关的历史记忆。',
    'Choose a genre or share what you feel like watching.':'选择类型，或说说你现在想看什么。',
    'This connection returns simulated picks. Connect the real model to use your preferences.':'当前连接返回模拟片单，连接真实模型后可使用你的偏好。',
    'Use real recommendations':'使用真实推荐','Recommend films':'推荐电影','Try simulated picks':'体验模拟推荐','Updating…':'正在更新…',
    'Chat':'对话','Picks':'推荐','PICKED FOR YOU':'为你挑选','Picked for you':'为你挑选','films':'部电影',
    'Manage preferences':'管理偏好','Share your taste or review saved preferences in My Memory.':'告诉我你的口味，或到“我的记忆”查看已保存偏好。',
    'No recommendations this turn':'本轮暂无新推荐','Make tonight a good story':'让今晚有个好故事',
    'Adjust your request in chat and start a new turn.':'可以继续聊天、更新偏好，或在需要时请求推荐。',
    'Share a favorite genre to get your first set of picks.':'告诉我你喜欢的类型，开始第一次选片。',
    'Updating your picks…':'正在更新推荐…','Why this pick':'推荐理由','No poster':'暂无海报','Memory references':'记忆引用',
    'Generated by a real model. Check film details and preferences.':'由真实模型生成，请核对影片信息和偏好。',
    'Mock recommendations, without real preference extraction or web search.':'模拟推荐，不进行真实偏好抽取或联网搜索。',
    'Posters, collection browsing and viewing feedback are unavailable here.':'此模式暂不提供海报、片库浏览和观影反馈。',
    'Send message':'发送消息','Movie preferences, up to 10,000 Unicode characters':'电影偏好，最多 10,000 个字符',
    'Share your taste, or what you feel like watching…':'说说你的口味，或现在想聊、想看的内容…',
    'Start a new session to keep chatting':'新建会话后继续聊天',
    'A LITTLE MEMORY. A BETTER MOVIE.':'记住一点喜好，找到更好的电影。','What would you like to watch?':'今天想看什么？',
    'Start with what you love.':'从你喜欢的开始。','I love imaginative sci-fi':'我喜欢充满想象力的科幻片',
    'A light comedy for tonight':'今晚想看一部轻松喜剧','Tell me why these films fit':'说说这些电影为什么适合我',
    'Use my remembered preferences':'参考我已保存的偏好','Try sharing a lasting preference':'试着分享一个长期偏好',
    'Describe what you feel like watching':'说说你现在想看什么','Review films and memory references':'查看影片和记忆依据',
    'Compare three memory strategies':'比较三种记忆策略','Mock checks messages and API flow only':'模拟模式仅检查消息与接口流程',
    'Remember a lasting preference':'记录长期偏好','Set conditions for this session':'设置本次选片条件',
    'Keep planned and watched films separate':'分开记录想看与看过的电影','Try memory across conversations':'体验跨会话记忆',
    'I like sci-fi films. Recommend a few movies.':'我喜欢科幻片，请推荐几部电影。',
    'Recommend a few films and explain why.':'请推荐几部电影，并说明理由。',
    'Recommend films using my long-term preferences.':'请按我的长期偏好推荐电影。',
    'Share your movie taste. A real model will try to extract preferences and recommend films.':'分享电影口味，真实模型会尝试提取偏好，并按需推荐。',
    'Review the results in My Memory; the model can misunderstand.':'模型可能理解有误，请在“我的记忆”核对结果。',
    'You are using a simulated Mock backend.':'当前正在使用模拟后端。',
    'Try chat and memory management without real preference extraction.':'可体验聊天和记忆管理流程，不进行真实偏好抽取。',
    'Explore the demo with quick prompts or add preferences in My Memory.':'使用快捷提示体验演示，或在“我的记忆”添加偏好。',
    'Session conditions apply only to this search. You control every memory.':'本次条件只用于当前选片，每条记忆都由你掌控。',
    'Find your next film':'寻找下一部电影','Choose a genre, add a little context, or use your saved preferences.':'选择类型，补充需求，或参考已保存的偏好。',
    'Preferred genre':'偏好类型','Avoid this genre':'排除类型','Any genre':'不限类型','No exclusion':'不排除',
    'Anything else? (optional)':'补充需求（可选）','A film you loved, your mood, or what you would like to avoid…':'喜欢的电影、现在的心情，或想避开的内容…',
    'Get recommendations':'获取推荐','Your choices are sent as a chat request. The model may miss a constraint; review the film details and reasons.':'选择将作为聊天请求发送，模型可能遗漏条件，请核对影片与理由。',
    'Mock checks the interface only and may ignore your choices. Connect the real model for personalized picks.':'模拟模式仅检查界面，可能不采用这些条件；连接真实模型后可体验个性化推荐。',
    'Review pending requests before asking for new picks.':'请先核对待确认请求，再发起新推荐。',
    'Connect a user above and confirm the service status to begin.':'在上方连接用户并确认服务状态后开始。',
    'Science fiction':'科幻','Sci-Fi':'科幻','Comedy':'喜剧','Animation':'动画','Mystery':'悬疑','Thriller':'惊悚',
    'Drama':'剧情','Action':'动作','Romance':'爱情','Horror':'恐怖','Adventure':'冒险','Documentary':'纪录片',
    'You decide what is remembered, for how long, and when it is used.':'由你决定记住什么、保留多久，以及何时使用。',
    'Keep your taste. Keep your choices.':'保留你的口味，保留你的选择。','How memory evolves':'记忆如何变化',
    'Soft-delete memory':'软删除记忆',
    'Messages, recommendations and logs will remain. Memory restore is not available in this mode.':'软删除会保留消息、推荐和日志，当前模式下无法恢复此记忆。',
    'Why are you removing this memory?':'为什么要删除这条记忆？',
    'Short-term':'短期','Long-term':'长期','Event':'事件','Active':'有效','Expired':'已过期','Forgotten':'已遗忘','Soft-deleted':'已软删除',
    'Short-term memories':'短期记忆','Long-term memories':'长期记忆','Event memories':'事件记忆','Active memories':'有效记忆',
    'Short-term memory':'短期记忆','Long-term memory':'长期记忆','Event memory':'事件记忆',
    'Within current server filters':'基于当前后端筛选结果','Filter memories':'筛选记忆','Status':'状态','Layer':'层级','About':'归属',
    'All statuses':'全部状态','All layers':'全部层级','Everyone':'所有人','Me':'本人','Partner':'伴侣','Child':'孩子','Friend':'朋友','Family':'家人','Other':'其他人',
    'Search this result':'搜索当前结果','Subject, source or memory ID':'内容、来源或记忆 ID','Sort by':'排序方式',
    'Confidence':'置信度','Recently updated':'最近更新','Subject':'内容','Reset filters':'重置筛选',
    'Refresh memories':'刷新记忆','Export this result':'导出当前结果','Memory result unavailable':'记忆结果暂不可用',
    'Check the service and refresh memories to try this filter again.':'请检查服务并刷新记忆后重试。',
    'No matching memories':'暂无匹配记忆','Adjust your filters or share a preference in chat. Mock does not perform real extraction.':'调整筛选条件，或在对话中分享偏好；模拟模式不进行真实抽取。',
    'Edit the four supported fields. Soft-delete active, expired or forgotten records while retaining history. Manual entry, pause and restore are unavailable.':'可编辑四个支持的字段，或软删除有效、过期和遗忘记录并保留历史。此模式不支持手动新增、暂停及恢复记忆。',
    'Memory source and details':'记忆来源与详情','Details & references':'详情与引用','Edit memory':'编辑记忆','Soft-delete':'软删除',
    'Sentiment':'态度','Seen':'是否看过','like':'喜欢','dislike':'不喜欢','want':'想看','neutral':'中立','yes':'是','no':'否','unknown':'未知',
    'short':'短期','long':'长期','event':'事件','active':'有效','expired':'已过期','forgotten':'已遗忘','deleted':'已删除',
    'Current session; expires when the session ends.':'仅用于当前会话，会话结束时过期。',
    'Across sessions; unused memories can decay and be forgotten.':'跨会话保留，长期未使用的记忆可能衰减并被遗忘。',
    'Specific film events; kept separately from long-term preferences.':'具体电影事件，与长期偏好分别保存。',
    'Memory layers':'记忆层级','References in loaded history':'已加载历史中的引用','All returned fields and original source':'全部返回字段与原文',
    'No references were found in the loaded history window. Earlier turns may contain more.':'已加载的历史中暂无引用，更早的轮次可能包含更多。',
    'Full past changes are not exposed by this service. Activity lists only receipts confirmed in this browser.':'当前服务不提供完整变更历史，操作记录仅列出本浏览器已确认的回执。',
    'View local activity':'查看本地操作记录','Enter a number from 0 to 1.':'请输入 0 到 1 之间的数字。',
    'Reason (optional)':'原因（可选）','Explain this correction':'说明此次修正的原因',
    'Only active memories can be edited. A specific film must stay in the event layer.':'只能编辑有效记忆，具体电影记录必须保留在事件层。',
    'The backend manages memory automatically. These are its rules, not a reconstructed history for a particular record.':'后端自动管理记忆。以下是处理规则，不是某条记录的完整变化历史。',
    'Learn & reinforce':'学习与强化','Promote & organize':'提升与整理','End a session':'结束会话',
    'Clear statements can create memories. Repeated evidence can strengthen them; changed attitudes can update them.':'明确表达可以形成记忆；重复证据可以强化记忆，态度变化可以更新记忆。',
    'Repeated evidence across sessions can promote eligible short-term preferences. Film events remain separate.':'跨会话的重复证据可提升符合条件的短期偏好，电影事件仍单独保存。',
    'Short-term memories expire. Eligible unused long-term memories decay and can become forgotten.':'短期记忆会过期；符合条件且未使用的长期记忆会衰减，并可能被遗忘。',
    'See current values in My Memory, and confirmed changes in Activity. A complete backend timeline is not available through this service.':'在“我的记忆”查看当前值，在操作记录中查看已确认变更。当前服务不提供完整的后端时间线。',
    'Choose a memory strategy':'选择记忆策略','Use No Memory':'使用无记忆','Use All Memory':'使用全部记忆','Use Selective Memory':'使用选择性记忆',
    'Recommend without reading historical memories or watched history.':'推荐时不读取历史记忆和已看记录。',
    'Pass all valid, in-scope memories to the recommender.':'向推荐器提供适用范围内的全部有效记忆。',
    'Retrieve a relevant selection of valid memories for the current request.':'根据本轮需求检索相关的有效记忆。',
    'Chat & strategies':'对话与策略','Sessions & history':'会话与历史','Memory management':'记忆管理','Available':'可用','Not available':'暂不可用',
    'Send messages and choose No, All or Selective each turn.':'发送消息，每轮可选择无记忆、全部记忆或选择性记忆。',
    'Create, end, view, hide and restore sessions. Hiding retains messages and memories; ended sessions stay read-only.':'创建、结束、查看、隐藏和恢复会话。隐藏后保留消息和记忆，已结束会话保持只读。',
    'Filter, inspect, edit supported fields and soft-delete records.':'筛选、查看、编辑支持的字段，并软删除记录。',
    'Inspect local confirmations, pending requests and recovery exports.':'查看本地确认回执、待确认请求和恢复导出。',
    'Explore strategies':'了解策略','View sessions':'查看会话','Manage memories':'管理记忆','Review activity':'查看操作记录',
    'Use every operation exposed by the connected service. Mock simulates the workflow; real dependencies can extract preferences and generate picks.':'使用当前服务提供的功能。模拟模式用于体验流程，真实模型可抽取偏好并生成推荐。',
    'Service limitations':'服务限制','Full memory timeline':'完整记忆时间线','Collection & viewing actions':'片库与观影操作',
    'Manual memory entry':'手动录入记忆','Pause, restore & reopen':'暂停、恢复与重新打开','Final request-state lookup':'查询请求最终状态',
    'Stored internally, but complete log queries are not exposed by this service.':'后端内部保留记录，但当前接口不提供完整日志查询。',
    'No movie browsing, poster, watchlist or viewing-feedback interface is exposed.':'当前接口不提供电影浏览、海报、观影清单或观影反馈。',
    'No manual-add or text-preview/save interface is exposed. Chat extraction remains available with real dependencies.':'当前接口不提供手动新增或文本预览保存，真实模型仍可通过聊天抽取记忆。',
    'No memory pause/restore, task continuation, session reopening or physical session deletion is exposed.':'当前接口不提供暂停或恢复记忆、延续任务、重新打开会话及物理删除会话。',
    'No read-only lookup or public recovery action is exposed. History alone cannot settle an unknown request.':'当前接口不提供只读状态查询或公开恢复操作，仅凭历史不能确认未知请求的最终状态。',
    'Not ended':'尚未结束','Refresh details':'刷新详情','Export full history':'导出完整历史',
    'Ending retains messages and recommendations. To chat after ending, start a new session.':'结束后保留消息与推荐，需要继续聊天时请新建会话。',
    'Hiding removes this session from your history list while keeping its messages and memories. It does not end the session. Restore it from Hidden sessions.':'隐藏只将会话移出历史列表，仍保留消息和记忆，也不会结束会话。可在“已隐藏会话”中恢复。',
    'Execution status':'执行状态','Unknown':'未知','success':'成功','partial_success':'部分成功','failed':'失败',
    'complete':'完整','legacy':'旧版','missing':'缺失','unsupported':'不支持','invalid':'无效','Picks from this turn':'本轮推荐',
    'This turn has no recommendations.':'本轮没有新推荐。','The recommendation snapshot is missing or unavailable. It cannot be treated as an empty result.':'推荐快照缺失或不可用，不能将其视为空结果。',
    'Load earlier':'加载更早记录','Pending requests':'待确认请求','Export recovery details':'导出恢复资料',
    'Confirmed':'已确认','Confirmed local receipts':'本地已确认回执','Unknown history status':'历史状态未知',
    'These responses were confirmed in this browser. Execution states in backend history remain unknown.':'这些回执已在本浏览器确认，后端历史中的执行状态仍为未知。',
    'Processing. The original request is retained until the result is confirmed.':'正在处理，确认结果前会保留原请求。',
    'Response received.':'已收到回复。',
    'Partial success: reply, picks and execution states retained. The turn will not rerun automatically.':'部分成功：回复、片单和执行状态已保留，本轮不会自动重跑。',
    'This turn partly succeeded. The reply and picks are retained; do not resubmit the whole turn.':'本轮部分成功，已保留回复和片单，请勿重新提交整轮。',
    'Message':'消息','Memory write':'记忆写入','Reply & picks':'回复与片单','Memory usage':'记忆使用',
    'Not attempted':'未执行','not_attempted':'未执行','confirmed':'已确认','Awaiting confirmation':'等待确认',
    'Review history':'核对历史','Review pending request':'核对待确认请求','Review failed request':'核对失败请求','Retrieve original response':'获取原请求结果',
    'This session has an unconfirmed request':'本会话存在待确认请求','This request failed · Review to continue':'请求失败 · 核对后继续',
    'An unconfirmed request exists. Keep the original ID.':'存在尚未确认的请求，请保留原请求 ID。',
    'Review history first. History has no request_id and cannot confirm the final state. A missing message does not prove it was never processed.':'请先核对历史。历史不含 request_id，不能确认请求最终状态；消息缺失也不代表从未处理。',
    'The backend confirmed this request failed. Review its saved data, archive the failure, and start a new session for this same user.':'后端已确认请求失败。请核对已保存的数据，归档失败记录后为同一用户新建会话。',
    'The error or changed dependency mode requires stopping retries. Ask a maintainer to review the original ID and body.':'由于错误或依赖模式变化，需要停止重试，请让维护者核对原 ID 与请求内容。',
    'Original request body':'原始请求内容','Original request and last error':'原始请求与最近错误','Review and manually submit the original request':'核对并手动提交原请求',
    'Submit original ID and body once':'按原 ID 和内容提交一次','Continue with this user':'继续使用此用户',
    'Archive failure and start a new session':'归档失败并新建会话','Failed request and server error':'失败请求与服务错误',
    'Only responses confirmed in this browser are listed. This is not the backend\'s complete change history; clearing browser storage removes these local receipts.':'仅列出本浏览器已确认的回执，并非后端完整变更历史；清除浏览器存储会移除这些本地回执。',
    'Export local activity':'导出本地操作记录','Chat confirmations':'聊天确认回执','Memory operations':'记忆操作','Session-end confirmations':'会话结束回执',
    'No local chat confirmations yet.':'暂无本地聊天确认回执。','No local memory-operation receipts yet.':'暂无本地记忆操作回执。',
    'No local session-end receipts yet.':'暂无本地会话结束回执。','No unresolved requests are stored for this address and user.':'此地址和用户下暂无待确认请求。',
    'No changes were returned.':'未返回变更。','No values changed; the backend returned change = null.':'字段未改变，后端返回 change = null。',
    'For a responsive page, up to 200 turns are shown. Export full history for earlier content.':'为保证页面流畅，最多显示 200 轮；更早内容请导出完整历史。',
    'user_id':'用户 ID','session_id':'会话 ID','turn_id':'轮次','request_id':'请求 ID','strategy':'记忆策略',
    'recommendation_status':'推荐状态','usage_feedback_status':'使用反馈状态','write_status':'写入状态','failed_steps':'失败步骤',
    'memory_id':'记忆 ID','source_text':'来源原文','created_at':'创建时间','updated_at':'更新时间','last_used_at':'上次使用时间',
    'started_at':'开始时间','last_active_at':'最近活动时间','ended_at':'结束时间','turn_count':'轮数',
    'about':'归属','layer':'层级','type':'类型','value':'值','sentiment':'态度','seen':'是否看过','confidence':'置信度','status':'状态',
    'New movie conversation':'新的选片对话','Your movie memories':'你的电影记忆','Your watchlist':'你的观影清单',
    'Your preferences':'你的偏好','Not set':'尚未设置','Choose a genre or runtime':'选择类型或片长',
    'Long-term memory available':'可使用长期记忆','Movie preferences':'电影偏好',
    'Share your taste for more personal recommendations.':'说说你的口味，让推荐更贴近你。','Add preferences':'添加偏好',
    'Start exploring':'开始探索','Fictional films for demonstration only':'虚构影片，仅用于演示',
    'Retained across conversations':'跨会话保留','Only for its movie session':'仅用于对应选片会话',
    'Viewing records':'观影记录','Plans, viewing history and feedback':'想看、看过与观影反馈',
    'Paused memories':'已暂停记忆','Keep the content without using it':'保留内容，暂不使用',
    'Viewing history':'观影历史','Paused':'已暂停','History':'历史','Replaced':'已替换','Retracted':'已撤回',
    'No matching memories yet':'暂无匹配记忆','Share a favorite genre or add a memory manually.':'分享喜欢的类型，或手动添加记忆。',
    'Keep films you want to watch separate from those you have seen.':'分开记录想看的电影和已经看过的电影。',
    'No matching films yet':'暂无匹配电影','Choose Want to watch or Watched on a film card, or add a record manually.':'在电影卡片上选择“想看”或“看过”，也可以手动添加记录。',
    'Discover a story and find your next film.':'发现一个故事，寻找下一部电影。','All films':'全部电影','Demo collection':'演示片库',
    'Add a viewing record':'添加观影记录','Add a condition':'添加条件','Continue these preferences':'沿用这些偏好',
    'Film feedback':'观影反馈','Search memories…':'搜索记忆…','Search films':'搜索电影','Search film titles':'搜索片名','Search collection':'搜索片库',
    'No films found':'未找到电影','Try another title or genre.':'试试其他片名或类型。','Edit':'编辑','Add':'添加','Edit memory':'编辑记忆',
    'Memory entry method':'记忆录入方式','From text':'从文本提取','Manual entry':'手动录入',
    'What would you like to remember?':'想要记住什么？','Enter Chinese text for demo extraction, or use Manual entry.':'演示抽取请输入中文，也可以选择手动录入。',
    'Enter preferences, a demo film title or conditions for this session':'输入偏好、演示片名或本次选片条件',
    'Extract memories':'提取记忆','Memory category':'记忆类别','Memory subject':'记忆内容','Relation':'关系','Save memory':'保存记忆',
    'Original text':'来源原文','Only its movie task':'仅用于对应选片任务','All conversations for this user':'此用户的全部会话',
    'Retained until you edit, pause or delete it':'保留到你编辑、暂停或删除为止','Keep exploring':'继续探索','View source ↗':'查看来源 ↗',
    'Search memories':'搜索记忆','Add memory':'添加记忆','Add a memory':'添加记忆','Memory source':'记忆来源',
    'Long-term preferences':'长期偏好','Session conditions':'本次条件','Watched':'看过','Want to watch':'想看','Like':'喜欢','Dislike':'不喜欢','Rate':'评价',
    'All':'全部','Search':'搜索','Clear':'清除','Clear filters':'清除筛选','Filter':'筛选','Records':'记录','Runtime unavailable':'暂无片长信息',
    'A new session will be created':'将创建新会话','Follow your curiosity to a new film':'跟随好奇心，发现新的电影',
    'The next film to watch. Every film you have seen.':'下一部想看的电影，以及每一部看过的电影。',
    'YOUR CINEMA JOURNEY':'你的观影旅程','EXPLORE THE COLLECTION':'探索片库','Stories end. Memories stay.':'故事会落幕，记忆会留下。',
    'Let your next film take you somewhere new.':'让下一部电影带你去往新天地。',
    'Build your movie journey, from your watchlist to your viewing history.':'从想看清单到观影历史，记录你的电影旅程。',
    'Start with a genre or title and find a world for tonight.':'从类型或片名开始，找到属于今晚的电影世界。',
    'WELCOME ABOARD':'欢迎登舱','Discover your next great film with Yingji.':'与映迹一起发现下一部好电影。',
    'Explore the world of Yingji':'探索映迹的世界','Films and memory':'电影与记忆','Edit and manage':'编辑与管理',
    'Crystals, spacecraft and explorers: the Yingji space atlas.':'晶体、飞船与探索者：映迹的太空图鉴。',
    'One interface, separate data. Demo includes a collection, watchlist and rule-based recommendations. Backend4 connects to a separate service with No, All and Selective strategies per turn.':'同一界面，不同数据。演示模式提供片库、观影清单与规则推荐；Backend4 连接独立服务，每轮可选择无记忆、全部记忆或选择性记忆。',
    'Mock does not extract real preferences. Real means dependencies are configured, not that model availability is verified. Review extracted results in My Memory.':'模拟模式不抽取真实偏好。“真实”表示已配置真实依赖，不代表已确认模型可用，请在“我的记忆”中核对抽取结果。',
    'After a timeout or disconnect, review history and export recovery details first. History is not a request-status endpoint. Do not clear pending requests or use a new ID automatically. Partial success retains completed results.':'超时或断线后，请先核对历史并导出恢复资料。历史不是请求状态查询接口，请勿清除待确认请求或自动更换 ID；部分成功时会保留已完成结果。',
    'History starts with the latest 20 turns and can expand to 200. Export the full history for earlier turns. Cursor pagination is not available.':'历史默认显示最近 20 轮，可扩展到 200 轮；更早内容请导出完整历史，当前不支持游标分页。',
    'For a responsive page, up to 200 turns are shown.':'为保证页面流畅，最多显示 200 轮。',
    'Backend4 does not support collection browsing, watchlists, manual memories, text import, pause/restore, task continuation or permanent session deletion.':'Backend4 暂不支持片库浏览、观影清单、手动记忆、文本导入、暂停与恢复、任务延续及永久删除会话。',
    'Hidden sessions stay saved with their messages and memories. Restore a session to show it in your history again.':'隐藏的会话仍保留消息和记忆，恢复后会重新显示在历史列表中。',
    'No hidden sessions.':'暂无已隐藏会话。','No visible sessions.':'暂无可见会话。',
    'Hide from history; keep messages and memories':'从历史列表隐藏，保留消息和记忆','Delete conversation':'删除对话',
    'movie':'电影','genre':'类型','actor':'演员','director':'导演','style':'风格','context':'情境','trait':'特征','constraint':'条件',
    'Films and navigation':'电影与导航','Interface controls':'界面控件','Your companions':'你的伙伴',
    'The page could not finish loading':'页面未能完成加载','Reload page':'重新加载页面','Technical details':'技术详情',
    'Your saved conversations, drafts and pending requests are retained. Reloading does not resend messages.':'已保存的对话、草稿和待确认请求都会保留，刷新不会重发消息。'
  };
  const reverse=new Map(Object.entries(zh).map(([en,cn])=>[cn,en]));
  const english=text=>reverse.get(text)||(text.includes(' · ')?text.split(' · ').map(english).join(' · '):text);
  const format=text=>{
    if(Object.hasOwn(zh,text))return zh[text];
    let m;
    if((m=text.match(/^([＋↺◷◫✧✳↻]\s*)(.+)$/)))return m[1]+format(m[2]);
    if(text.includes(' · '))return text.split(' · ').map(format).join(' · ');
    if(text.includes('. ')){const parts=text.split(/(?<=\.)\s+/);if(parts.length>1){const translated=parts.map(format);if(translated.some((t,i)=>t!==parts[i]))return translated.join(' ');}}
    if((m=text.match(/^(Session|User|Turn|Memory|Film ID)\s*(#?\d+)(.*)$/))){const name={Session:'会话',User:'用户',Turn:'第',Memory:'记忆', 'Film ID':'电影 ID'}[m[1]];return name+' '+m[2]+(m[1]==='Turn'?' 轮':'')+format(m[3]);}
    if((m=text.match(/^Latest (\d+) turns$/)))return `最近 ${m[1]} 轮`;
    if((m=text.match(/^Loaded (\d+) messages$/)))return `已加载 ${m[1]} 条消息`;
    if((m=text.match(/^Load earlier (\d+) turns$/)))return `加载更早的 ${m[1]} 轮`;
    if((m=text.match(/^Showing (\d+) of (\d+) fetched memories$/)))return `显示已获取记忆中的 ${m[1]} / ${m[2]} 条`;
    if((m=text.match(/^(\d+) (turns|films|items|memories|saved turns|pending)$/)))return `${m[1]} ${{turns:'轮',films:'部电影',items:'项',memories:'条记忆','saved turns':'轮已保存',pending:'项待确认'}[m[2]]}`;
    if((m=text.match(/^Total (\d+) films$/)))return `共 ${m[1]} 部电影`;
    if((m=text.match(/^(Edit memory|Soft-delete memory|Delete memory) #(\d+)(\?)?$/)))return `${{ 'Edit memory':'编辑记忆','Soft-delete memory':'软删除记忆','Delete memory':'删除记忆'}[m[1]]} #${m[2]}${m[3]?'？':''}`;
    if((m=text.match(/^(Execution status|Sentiment|Seen|Confidence|Current sentiment|Local receipt|Memory references|Original strategy|Latest memory operation|Status|Build|Mode):\s*(.*)$/)))return (zh[m[1]]||{'Local receipt':'本地回执','Original strategy':'原策略','Current sentiment':'当前态度','Latest memory operation':'最近记忆操作','Build':'版本'}[m[1]]||m[1])+'：'+format(m[2]);
    if((m=text.match(/^(Started|Last active|Ended|Archived) (.+)$/)))return {Started:'开始于', 'Last active':'最近活动于',Ended:'结束于',Archived:'归档于'}[m[1]]+' '+m[2];
    if((m=text.match(/^Session details (.*)$/)))return '会话详情 '+m[1];
    if((m=text.match(/^Connected to (.+)$/)))return '已连接 '+m[1];
    if((m=text.match(/^(Hide|Restore) session (\d+)$/)))return `${m[1]==='Hide'?'隐藏':'恢复'}会话 ${m[2]}`;
    if((m=text.match(/^Backend mode: (.*)$/)))return '后端模式：'+format(m[1]);
    return text;
  };
  const skip='script,style,textarea,input,pre,code,blockquote,dd,[data-i18n-skip],.assistant-text,.bubble,.movie-heading h3,.poster-caption strong,.movie-tagline,.memory-card h3,.session-delete-title';
  function protectedText(node){
    const el=node.parentElement;if(!el||el.closest(skip))return true;
    if(el.closest('.recommend-rationale')&&!el.matches('.recommend-rationale p>span'))return true;
    return false;
  }
  function applyText(node){
    if(protectedText(node))return;
    let state=sources.get(node);
    if(!state||node.nodeValue!==state.last)state={source:node.nodeValue,last:node.nodeValue};
    const match=state.source.match(/^(\s*)([\s\S]*?)(\s*)$/);
    const next=match[1]+(language==='zh'?format(match[2]):english(match[2]))+match[3];
    if(node.parentElement.tagName==='OPTION'&&!node.parentElement.hasAttribute('value'))node.parentElement.setAttribute('value',state.source.trim());
    state.last=next;sources.set(node,state);if(node.nodeValue!==next)node.nodeValue=next;
  }
  function applyAttribute(el,name){
    if(el.closest('[data-i18n-skip],.assistant-text,.bubble,pre,code,dd'))return;
    let map=attributes.get(el);if(!map){map={};attributes.set(el,map);}
    const current=el.getAttribute(name);let state=map[name];
    if(!state||current!==state.last)state={source:current,last:current};
    const next=language==='zh'?format(state.source):english(state.source);
    state.last=next;map[name]=state;if(current!==next)el.setAttribute(name,next);
  }
  function translate(scope=document.body){
    const walk=document.createTreeWalker(scope,NodeFilter.SHOW_TEXT);let node;
    while((node=walk.nextNode()))applyText(node);
    for(const el of scope.querySelectorAll('[placeholder],[title],[aria-label]'))
      for(const name of ['placeholder','title','aria-label'])if(el.hasAttribute(name))applyAttribute(el,name);
    document.title=language==='zh'?'映迹 · 电影与记忆':'Yingji · Cinema & Memory';
  }
  function setLanguage(value,persist=true){
    if(!['zh','en'].includes(value))return;
    language=value;document.documentElement.lang=value==='zh'?'zh-CN':'en';
    const select=document.querySelector('#ui-language-select');if(select)select.value=value;
    if(persist)try{localStorage.setItem(key,value);}catch{document.querySelector('#ui-language-status').textContent=value==='zh'?'界面已切换，但未能保存语言偏好。':'Language changed, but the preference could not be saved.';}
    translate();root.dispatchEvent(new CustomEvent('ui-language-change',{detail:{language:value}}));
  }
  root.AppI18n={get language(){return language;},setLanguage,translate,t:text=>language==='zh'?format(text):english(text)};
  const select=document.querySelector('#ui-language-select');if(select)select.onchange=()=>setLanguage(select.value);
  let queued=false;
  new MutationObserver(()=>{if(!queued){queued=true;queueMicrotask(()=>{queued=false;translate();});}})
    .observe(document.body,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['placeholder','title','aria-label']});
  setLanguage(language,false);
})(globalThis);
