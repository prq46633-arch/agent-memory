'use strict';
const $=s=>document.querySelector(s), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names={preference:'长期偏好',temporary:'临时条件',watched:'观影经历',plan:'想看清单',feedback:'具体反馈'};
const statuses={active:'有效',paused:'已停用',expired:'已过期',superseded:'已被替代',retracted:'已撤回'};
let state={memories:[],sessions:[],changes:[],movies:[],genres:[]}, user=localStorage.getItem('yingji:demo:user')||'demo', sid=null, current=null, messages=[],page='chat',filter='all',search='',busy=false,lab=null,draft='';
if(!['demo','guest'].includes(user)) user='demo';
if(['chat','memory','watch','library'].includes(location.hash.slice(1))) page=location.hash.slice(1);
async function api(path,method='GET',body){return MovieAPI.request(path,method,body)}
const base=()=>'/api/v1/'+user;
let toastTimer, mobileTab='chat', watchFilter='seen', watchSearch='', pendingRequest=null, demoLimit=20,demoHasMore=false,contextEpoch=0,followBottom=true;
const demoJournal=()=>new MovieAPI.DemoRequests(localStorage,user);
function toast(t){$('#toast').textContent=t;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),3500)}
function modal(html){$('#modal-content').innerHTML=html;decorateOrbitDialog();if(!$('#modal').open)$('#modal').showModal()}
const close=()=>$('#modal').close();
function time(t){return new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
function active(){return state.memories.filter(m=>m.status==='active'&&(!m.task_id||m.task_id===current?.task_id))}
async function refresh(){
 const selectedUser=user,selectedSid=sid,token=++contextEpoch;
 const [next,detail]=await Promise.all([api(base()+'/state'),sid?api(base()+'/sessions/'+sid+'?last_n='+demoLimit):Promise.resolve(null)]);
 if(token!==contextEpoch||selectedUser!==user||selectedSid!==sid)return;
 state=next;if(detail){current=detail.session;messages=detail.messages;demoHasMore=detail.has_more===true}
 pendingRequest=sid?demoJournal().get('pending:'+sid):null;render();
}
async function newSession(continued=false){
 if(busy)return;if(sid&&demoJournal().get('pending:'+sid)){toast('当前会话有未决请求，请先核对并取回原响应');return}
 busy=true;render();$('#history').close();
 try{const s=await api(base()+'/sessions','POST',{continue_session_id:continued?sid:null});sid=s.id;localStorage.setItem('yingji:demo:session:'+user,sid);page='chat';draft='';pendingRequest=null;demoLimit=20;followBottom=true;await refresh();toast(continued?'已在新对话中继续本次选片':'已开始新的选片，保留长期记忆')}
 finally{busy=false;render()}
}
function demoDownload(name,value){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function demoPendingView(){
 if(!pendingRequest)return '';
 const meta=demoJournal().get('pending-meta:'+sid);
 return `<section class="backend-warning"><strong>本会话有尚未确认的请求</strong><p>${esc(pendingRequest.content)}</p><p>请求 ID：${esc(pendingRequest.request_id)}</p><p>刷新不会清除原请求。先核对历史，历史文字不能证明请求终态。</p>${meta?.error?`<p>${esc(MovieAPI.explain(meta.error))}</p>`:''}<button class="button" data-action="check-pending" ${busy?'disabled':''}>查看历史供核对</button>${MovieAPI.replayAllowed(meta?.error)?`<button class="button" data-action="retry-pending" ${busy?'disabled':''}>核对后取回原响应</button>`:''}<button class="button" data-action="export-pending">导出核对材料</button><details><summary>原始请求</summary><pre>${esc(JSON.stringify(pendingRequest,null,2))}</pre></details></section>`;
}
function demoHistoryTools(){return messages.length?`<div class="backend-history-tools"><span>最近 ${demoLimit} 轮以内 · ${messages.length} 条消息</span>${demoHasMore&&demoLimit<200?`<button class="button" data-action="load-older" ${busy?'disabled':''}>加载更早20轮</button>`:''}<button class="button" data-action="export-history" ${busy?'disabled':''}>导出完整历史</button>${demoHasMore&&demoLimit>=200?'<small>页面最多载入200轮，更早内容可完整导出。</small>':''}</div>`:''}

function navigation(){document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));$('#page-label').textContent={chat:'对话选片',memory:'我的记忆',watch:'观影清单',library:'片库'}[page];$('#nav-count').textContent=state.memories.filter(m=>m.status==='active').length;$('#user-select').value=user;$('#session-list').innerHTML=state.sessions.map(s=>`<div class="session-row ${sid===s.id?'selected':''}" data-title="${esc(s.title)}"><button class="session" data-session="${s.id}" title="${esc(s.title)}" ${sid===s.id?'aria-current="true"':''}><span>${esc(s.title)}</span><small>${time(s.created_at)}</small></button><button class="session-delete" data-delete-session="${s.id}" aria-label="删除会话：${esc(s.title)}" title="删除会话"><svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 10v7M14 10v7"/></svg></button></div>`).join('')||'<div class="empty-inline">还没有历史对话</div>';filterSessions()}
function render(){const previous=$('#messages'),oldTop=previous?.scrollTop||0,atBottom=followBottom||!previous||previous.scrollHeight-previous.scrollTop-previous.clientHeight<80;navigation();$('#view').innerHTML=page==='chat'?chatView():page==='memory'?memoryView():page==='watch'?watchView():libraryView();if(page==='chat'){const box=$('#messages');box.scrollTop=atBottom?box.scrollHeight:oldTop;$('#message-input').value=draft;if(pendingRequest){$('#message-input').disabled=true;$('#chat-form .send').disabled=true}}if(page==='memory')$('#memory-search').value=search;decorateOrbitUI();followBottom=false}

function head(title,subtitle,buttons=''){return MovieUI.head(title,subtitle,buttons)}
function welcome(){return MovieUI.welcome()}
function icon(name){return MovieUI.icon(name)}
function movieCard(m,index=0,record=false){
const facts=state.memories.filter(f=>f.status==='active'&&f.target===m.title);
const has=p=>facts.some(f=>f.predicate===p),seen=has('seen'),wanted=has('wants');
const rating=has('likes')?'喜欢':has('dislikes')?'不喜欢':'评价';
const reasons=(m.reasons||[]).filter(r=>r!=='从演示片库中探索不同选择');
const feedbackButton=(predicate,label,glyph,primary=false)=>`<button class="movie-action ${primary?'movie-action-primary ':''}${has(predicate)?'selected':''}" data-feedback="${predicate}" data-movie="${esc(m.title)}" aria-label="${esc(m.title)}：${label}${has(predicate)?'（已记录）':''}" ${busy?'disabled':''}>${icon(glyph)}<span>${label}</span></button>`;
return `<article class="feature-card" data-movie-card="${esc(m.id)}">
  <div class="poster poster-art" aria-hidden="true"><img src="/static/posters/${encodeURIComponent(m.id)}.svg" width="240" height="360" alt="" loading="lazy"><div class="poster-caption"><strong>${esc(m.title)}</strong><small>映迹 · 虚构影片</small></div></div>
  <div class="movie-body"><div class="movie-heading"><h3>${esc(m.title)}</h3></div>
    <div class="movie-meta"><span class="movie-genre">${esc(m.genre)}</span><span>${esc(m.year)}</span><span>${m.duration?esc(m.duration)+' 分钟':'时长待确认'}</span>${seen?'<span class="movie-status">已看过</span>':''}</div>
    <p class="movie-tagline">${esc(m.tagline)}</p>
    ${record?'':`<div class="recommend-rationale">${icon('spark')}<p><span>${reasons.length?'推荐理由':'探索推荐'}</span>${esc(reasons.slice(0,2).join(' · ')||'换一种题材，发现新的故事。')}</p></div>`}
  </div>
  <div class="movie-footer"><div class="movie-actions">
    ${feedbackButton('wants',wanted?'已加入想看':'想看',wanted?'check':'plus',true)}
    ${feedbackButton('seen',seen?'已看过':'看过','check')}
    <details class="movie-rating" ${busy?'inert':''}><summary aria-label="评价《${esc(m.title)}》${rating==='评价'?'':'，已记录'+rating}" class="${rating==='评价'?'':'has-rating'}">${icon('heart')}<span>${rating}</span>${icon('down')}</summary><div class="rating-options" role="group" aria-label="对《${esc(m.title)}》的评价">${feedbackButton('likes','喜欢','heart')}${feedbackButton('dislikes','不喜欢','down')}</div></details>
  </div>${record==='library'?'':record?`<button class="reason-link" data-record="${esc(m.title)}" ${busy?'disabled':''}>记录与来源${icon('arrow')}</button>`:`<button class="reason-link" data-reason="${esc(m.id)}" aria-label="为什么推荐《${esc(m.title)}》" ${busy?'disabled':''}>为什么推荐${icon('arrow')}</button>`}</div>
</article>`;
}
function recommendationPanel(cards,latest,long){
const stale=latest&&state.memories.some(m=>(!m.task_id||m.task_id===current?.task_id)&&new Date(m.updated_at)>new Date(latest.created_at));
return `<aside class="recommend-panel" aria-labelledby="recommend-title">
  <div class="recommend-head"><div><div class="recommend-eyebrow">PICKED FOR YOU</div><div class="recommend-title-row"><h2 id="recommend-title">为你挑选</h2><span class="recommend-count">${String(cards.length).padStart(2,'0')} 部</span></div></div>${cards.length?`<button class="button refresh-recommendations" data-send="换一批" ${busy?'disabled':''}>${icon('refresh')}换一批</button>`:''}</div>
  <div class="preference-summary">${icon('spark')}<p>${long.length?esc(long.slice(0,2).map(m=>m.content).join(' · '))+(long.length>2?` <span>等 ${long.length} 条偏好</span>`:''):'聊聊你的口味，让推荐更懂你。'}</p><button data-page="memory" ${busy?'disabled':''}>${long.length?'管理偏好':'添加偏好'}${icon('arrow')}</button></div>
  ${stale?`<div class="recommend-update"><span>偏好或条件已变化，当前为上轮推荐</span><button data-send="推荐几部电影" ${busy?'disabled':''}>更新推荐${icon('refresh')}</button></div>`:''}
  <div class="recommend-list">${cards.length?cards.map((m,i)=>movieCard(m,i)).join(''):`<div class="recommend-empty"><div class="empty-icon">${icon('spark')}</div><h3>${latest?'暂时没有合适的电影':'把今晚，留给好故事'}</h3><p>${latest?'试着放宽类型或时长，看看还有哪些故事。':'说说喜欢的类型，第一组电影就从这里开始。'}</p><button class="button primary" data-send="推荐几部电影" ${busy?'disabled':''}>${latest?'重新推荐':'开始探索'}${icon('arrow')}</button></div>`}</div>
  <p class="recommend-disclaimer">虚构影片，仅用于功能演示</p>
</aside>`;
}
function latestRecommendation(){return [...messages].reverse().find(m=>m.role==='assistant'&&Object.hasOwn(m.payload,'recommendations'))}

function msgView(m){if(m.role==='user')return `<div class="msg user"><div class="bubble">${esc(m.content)}</div><span class="avatar">我</span></div>`;const p=m.payload;return `<div class="msg assistant"><div class="assistant-label"><span>✳</span> 映迹 <small>${time(m.created_at)}</small></div><div class="assistant-text">${esc(m.content)}</div>${p.recommendations?.length?`<div class="message-meta"><button data-round="${m.id}">查看此轮 ${p.recommendations.length} 部候选 ↗</button></div>`:''}<div class="message-meta">${p.memory_changes?.length?`<button data-page="memory">✓ ${p.memory_changes.length} 条记忆已更新</button>`:''}</div></div>`}

function chatView(){const temp=active().filter(m=>m.kind==='temporary'),long=active().filter(m=>m.kind==='preference'),latest=latestRecommendation(),cards=latest?.payload.recommendations||[];
return `<div class="page">${demoPendingView()}${head('今晚，遇见一部好电影','从一句喜欢开始，让每一次推荐更了解你。')}<div class="request-strip"><small>本次需求</small>${temp.map(m=>`<button data-edit="${m.id}">${esc(m.content)} ✎</button>`).join('')||'<small>尚未设置 · 可以告诉我类型和时长</small>'}<button data-action="add-condition">＋ 添加条件</button></div>${MovieUI.chatLayout({mobileTab,count:cards.length,top:`<strong>◫ ${esc(current?.title||'新的选片对话')}</strong><span class="pill">长期记忆可用</span>`,messages:demoHistoryTools()+(messages.length?messages.map(msgView).join(''):welcome())+(busy?'<div class="busy-label">正在整理记忆与挑选电影…</div>':''),form:`<form id="chat-form" class="composer"><div class="compose-box"><label class="sr-only" for="message-input">观影需求</label><textarea id="message-input" maxlength="2000" placeholder="聊聊你的喜好，或者今天想看什么…" ${busy?'disabled':''}></textarea><button class="send" aria-label="发送消息" ${busy?'disabled':''}>↑</button><div class="composer-tools"><button type="button" class="button" data-action="continue" ${busy?'disabled':''}>↪ 延续本次条件</button><button type="button" class="button" data-action="new" ${busy?'disabled':''}>＋ 新建对话</button></div></div></form>`,panel:recommendationPanel(cards,latest,long)})}</div>`}
function memoryView(){let valid=state.memories.filter(m=>m.status==='active');let list=state.memories.filter(m=>(filter==='all'||filter==='history'&&!['active','paused'].includes(m.status)||filter==='paused'&&m.status==='paused'||filter===m.kind)&&m.content.includes(search));return `<div class="page">${head('我的记忆','记住什么、保留多久、何时使用，由你决定。','<button class="button primary" data-action="add-memory">＋ 添加记忆</button>')}<div class="statistics">${[[valid.filter(m=>m.kind==='preference').length,'长期偏好','跨对话保留'],[valid.filter(m=>m.kind==='temporary').length,'临时条件','仅对所属选片有效'],[valid.filter(m=>['watched','plan','feedback'].includes(m.kind)).length,'观影记录','计划、经历与反馈分开'],[state.memories.filter(m=>m.status==='paused').length,'停用记忆','保留内容，暂停调用']].map(([n,t,s])=>`<div class="stat"><span>${t}</span><strong>${n.toString().padStart(2,'0')}</strong><small>${s}</small></div>`).join('')}</div><div class="toolbar"><div class="filters">${[['all','全部'],['preference','长期偏好'],['temporary','临时条件'],['watched','观影经历'],['plan','想看'],['paused','已停用'],['history','历史']].map(([v,l])=>`<button class="filter ${filter===v?'active':''}" data-filter="${v}">${l}</button>`).join('')}</div><input id="memory-search" class="search" placeholder="搜索记忆…" aria-label="搜索记忆"></div><div class="memory-grid">${list.length?list.map(m=>`<article class="memory-card"><div class="card-top"><span class="tag ${m.kind==='temporary'?'orange':''}">${names[m.kind]}</span><span class="tag ${m.status==='active'?'':'gray'}">${statuses[m.status]}</span></div><h3>${esc(m.content)}</h3><p>${m.task_id?'仅所属选片 · '+(m.task_id===current?.task_id?'当前任务':'其他任务'):'适用范围：所有对话'}</p><p>更新于 ${time(m.updated_at)}${m.expires_at?' · 到期 '+time(m.expires_at):''}</p><blockquote>“${esc(m.source)}”</blockquote><div class="card-actions"><button data-source="${m.id}">来源</button>${['active','paused'].includes(m.status)?`<button data-edit="${m.id}">修改</button><button data-toggle="${m.id}">${m.status==='active'?'停用':'恢复'}</button>`:''}<button data-delete="${m.id}">删除</button></div></article>`).join(''):'<div class="empty-state"><div style="font-size:32px">▤</div><h3>这里还没有符合条件的记忆</h3><p>聊聊喜欢的电影类型，或手动添加一条记忆。</p><button class="button" data-action="add-memory">＋ 添加第一条记忆</button></div>'}</div></div>`}
function watchView(){const records=state.memories.filter(m=>m.status==='active'&&((watchFilter==='seen'&&m.kind==='watched'&&m.predicate==='seen')||(watchFilter==='wants'&&m.kind==='plan')));const titles=new Set(records.map(m=>m.target));const list=state.movies.filter(m=>titles.has(m.title)&&m.title.includes(watchSearch));return `<div class="page">${head('观影清单','想看的故事，与确认看过的电影，分别记录。')}<div class="toolbar"><div class="filters"><button class="filter ${watchFilter==='seen'?'active':''}" data-watch="seen">已看</button><button class="filter ${watchFilter==='wants'?'active':''}" data-watch="wants">想看</button></div><input class="search" id="watch-search" aria-label="搜索电影" placeholder="搜索电影名称" value="${esc(watchSearch)}"></div><div class="watch-grid">${list.map(m=>movieCard(m,0,true)).join('')||'<div class="empty-state"><h3>还没有符合条件的电影</h3><p>在推荐卡片上点击“想看”或“看过”，也可以手动添加记录。</p><button class="button" data-action="add-record">＋ 添加观影记录</button></div>'}</div></div>`}
let libraryGenre='all',librarySearch='';
function libraryView(){const list=state.movies.filter(m=>(libraryGenre==='all'||m.genre===libraryGenre)&&m.title.includes(librarySearch));return `<div class="page">${head('片库','发现故事，也找到下一部想看的电影。')}<div class="toolbar"><div class="filters">${['all',...state.genres].map(g=>`<button class="filter ${g===libraryGenre?'active':''}" data-genre="${esc(g)}">${g==='all'?'全部影片':esc(g)}</button>`).join('')}</div><input id="library-search" class="search" aria-label="搜索片库" placeholder="搜索电影名称" value="${esc(librarySearch)}"></div><p class="library-count">共 ${list.length} 部影片 · 演示片库</p><div class="library-grid">${list.map(m=>movieCard(m,0,'library')).join('')||'<div class="empty-state"><h3>没有找到符合条件的电影</h3><p>试试其他片名或电影类型。</p></div>'}</div></div>`}

async function send(text,retry=false){
 if(busy||(!retry&&!text?.trim()))return;
 const journal=demoJournal(),selected=sid,selectedUser=user,existing=journal.get('pending:'+sid);
 if(existing&&!retry){toast('当前有未决请求，请先核对原请求');return}
 if(retry&&!existing)return;
 if(!retry)draft=text.trim();
 busy=true;render();
 try{
  if(!navigator.locks)throw new Error('当前浏览器不支持跨标签页写保护，请使用新版Edge或Chrome');
  await navigator.locks.request(journal.prefix+'write',{ifAvailable:true},async lock=>{
   if(!lock)throw new Error('另一个标签页正在处理，请等待并核对历史');
   if(!retry&&journal.get('pending:'+selected))throw new Error('另一标签页已有未决请求，请刷新核对');
   const body=retry?journal.get('pending:'+selected):journal.prepare(selected,draft),prior=journal.get('pending-meta:'+selected,{uncertain:retry});
   if(!body||retry&&!MovieAPI.replayAllowed(prior.error))throw new Error('原请求需维护者核查，请停止提交');
   pendingRequest=body;journal.set('pending-meta:'+selected,{uncertain:true,started_at:prior.started_at||new Date().toISOString()});
   let result;
   try{result=await api('/api/v1/'+selectedUser+'/sessions/'+selected+'/messages','POST',{content:body.content,request_id:body.request_id})}
   catch(error){journal.set('pending-meta:'+selected,{uncertain:true,error:{status:error.status,code:error.code,message:error.message}});if(error.status===422&&!prior.uncertain){journal.clear('pending:'+selected);journal.clear('pending-meta:'+selected)}throw error}
   journal.complete(selected,body,result);journal.clear('draft:'+selected);
   if(sid===selected&&user===selectedUser){draft='';pendingRequest=null;followBottom=true;await refresh()}
  });
 }catch(error){pendingRequest=journal.get('pending:'+selected);toast(error.message+(pendingRequest?'；原请求和输入已保留':'；输入已保留'))}
 finally{busy=false;render();$('#message-input')?.focus()}
}

function sourceDialog(m){modal(`<h2>这条记忆从哪里来</h2><span class="tag">${names[m.kind]} · ${statuses[m.status]}</span><h3>${esc(m.content)}</h3><p>原始表达</p><blockquote>${esc(m.source)}</blockquote><p>记录时间：${time(m.created_at)}<br>适用范围：${m.task_id?'仅所属选片任务':'当前用户的所有对话'}<br>${m.expires_at?'到期时间：'+time(m.expires_at):'保留至你修改、停用或删除'}</p><div class="dialog-actions"><button class="button primary" data-action="close">知道了</button></div>`)}
let extractedFacts=[];
function editDialog(m,initialKind=null){extractedFacts=[];modal(`<h2>${m?'修改':'添加'}记忆</h2>${m?'':`<div class="entry-tabs" role="group" aria-label="记忆录入方式"><button class="active" data-entry="text">文字录入</button><button data-entry="manual">手动选择</button></div><form id="extract-form"><label class="field" for="memory-text">想记住什么？</label><textarea id="memory-text" maxlength="2000" rows="4" required placeholder="例如：我喜欢科幻片，想看《星海回声》，今晚只看90分钟以内的电影。"></textarea><div class="extract-actions"><span>输入喜好、片库中的片名或本次观影条件</span><button class="button primary">提取记忆</button></div><div id="extract-result" aria-live="polite"></div></form>`}<form id="memory-form" data-id="${m?.id||''}" ${m?'':'hidden'}><label class="field">记忆类别<select id="fact-kind">${Object.entries(names).map(([k,n])=>`<option value="${k}" ${m?.kind===k?'selected':''}>${n}</option>`).join('')}</select></label><label class="field">记忆对象<select id="fact-target"></select></label><label class="field"><span id="predicate-label">关系</span><span id="predicate-field"></span></label><div class="dialog-actions"><button type="button" class="button" data-action="close">取消</button><button class="button primary">保存记忆</button></div></form>`);if(initialKind){$("#fact-kind").value=initialKind;$("#extract-form").hidden=true;$("#memory-form").hidden=false;document.querySelectorAll("[data-entry]").forEach(b=>b.classList.toggle("active",b.dataset.entry==="manual"))}fillFactOptions(m)}
function fillFactOptions(m){const kind=$('#fact-kind').value;let targets=['watched','plan','feedback'].includes(kind)?state.movies.map(m=>m.title):kind==='temporary'?[...state.genres,'duration']:state.genres;$('#fact-target').innerHTML=targets.map(t=>`<option value="${esc(t)}" ${m?.target===t?'selected':''}>${t==='duration'?'时长上限':esc(t)}</option>`).join('');fillPredicate(m)}
function fillPredicate(m){let kind=$('#fact-kind').value;$('#predicate-label').textContent=['watched','plan'].includes(kind)?'观影状态':$('#fact-target').value==='duration'?'时长上限（分钟）':'偏好 / 条件';if($('#fact-target').value==='duration'){$('#predicate-field').innerHTML=`<input id="fact-predicate" type="number" min="1" max="600" value="${m?.target==='duration'?esc(m.predicate):90}" required aria-label="时长上限（分钟）">`;return}const states=[['wants','想看'],['seen','看过'],['not_seen','没看过']];const opts={preference:[['likes','喜欢'],['dislikes','不喜欢']],feedback:[['likes','喜欢'],['dislikes','不喜欢']],watched:states,plan:states,temporary:[['requires','本次只看'],['excludes','本次不看']]};$('#predicate-field').innerHTML=`<select id="fact-predicate">${opts[kind].map(([v,t])=>`<option value="${v}" ${(m?.predicate===v||!m&&v===(kind==='watched'?'seen':'wants'))?'selected':''}>${t}</option>`).join('')}</select>`}
function extractionView(){const box=$('#extract-result');box.innerHTML=extractedFacts.length?`<h3>提取到 ${extractedFacts.length} 条记忆</h3><p>核对后保存，可取消勾选不需要的内容。</p><div class="extracted-list">${extractedFacts.map((f,i)=>`<label class="extracted-row"><input type="checkbox" name="extracted" value="${i}" checked><span><strong>${esc(f.content)}</strong><small>${names[f.kind]}</small></span></label>`).join('')}</div><div class="dialog-actions"><button type="button" class="button" data-action="close">取消</button><button type="button" class="button primary" data-action="save-extracted">保存所选记忆</button></div>`:'<p class="extraction-empty">还没有识别到明确的记忆。请使用片库中的电影或类型，例如“我喜欢科幻片”或“我想看《星海回声》”。</p>'}
const storyNotes={F01:'以宇宙探索和跨越时间的信件展开故事，适合想看有想象力的科幻题材时选择。',F02:'用星际寻找串联自我重逢，适合想留出完整时间进入科幻故事的晚上。',F03:'以走错站的旅行和意外相遇制造喜剧趣味，适合想换个轻松心情的周末。',F04:'围绕小镇电影院的热闹夏天展开，适合想看带有生活气息的喜剧时选择。',F05:'从每个人不同的时间流速切入，适合对时间设定感兴趣的科幻观众。',F06:'以午夜出现的匿名信营造未知感，适合想体验恐怖氛围时选择。',F07:'以替云朵送信的小邮差为主角，适合想看充满童趣和想象的动画时选择。',F08:'用地图上不存在的车站设置谜题，适合喜欢寻找线索和悬念的观众。',F09:'通过旧磁带重访故乡的夏天，适合想看回忆与生活故事时选择。',F10:'以夜间便利店的奇妙客人展开动画故事，适合想看短小奇幻故事时选择。',F11:'围绕交换好运的设定制造喜剧冲突，适合想看有趣假设和人物选择时选择。',F12:'以极夜中守护光的小队展开科幻故事，适合对团队冒险题材感兴趣时选择。'};
function reasonDialog(movie,msg){const facts=state.memories.filter(m=>movie.memory_ids.includes(m.id));const reasons=movie.reasons||[];const personalized=facts.some(m=>['preference','feedback'].includes(m.kind));modal(`<div class="reason-kicker">推荐解读 · 演示</div><h2>为什么推荐《${esc(movie.title)}》</h2><div class="reason-overview"><span class="tag">${esc(movie.genre)}</span><span>${esc(movie.year)}</span><span>${movie.duration?movie.duration+' 分钟':'时长待确认'}</span></div><p class="reason-summary">${esc(storyNotes[movie.id]||movie.tagline)}</p><div class="reason-grid"><div class="reason-tile"><span>故事看点</span><strong>${esc(movie.tagline)}</strong></div><div class="reason-tile"><span>时间安排</span><strong>${movie.duration?`全片 ${movie.duration} 分钟，约 ${Math.floor(movie.duration/60)} 小时 ${movie.duration%60} 分钟。`:'片库暂缺时长，选择前需要确认。'}</strong></div></div><h3>这次为什么选它</h3><ul class="reason-checks">${reasons.filter(r=>r!=='从演示片库中探索不同选择').map(r=>`<li><span>✓</span>${esc(r)}${r.startsWith('本次时长')&&movie.duration?` · 本片 ${movie.duration} 分钟`:''}</li>`).join('')||'<li><span>✧</span>本轮作为探索候选，为你提供一种题材选择。</li>'}${personalized?'':`<li><span>◫</span>可从“${esc(movie.genre)}”类型和故事设定判断是否想看。</li>`}</ul>${facts.length?`<details class="reason-sources"><summary>查看关联记忆与来源（${facts.length}）</summary>${facts.map(m=>`<div class="evidence-item"><span class="tag">${names[m.kind]} · ${statuses[m.status]}</span><h3>${esc(m.content)}</h3><blockquote>${esc(m.source)}</blockquote><button class="reason-link" data-source="${m.id}">查看来源 ↗</button></div>`).join('')}</details>`:''}<p class="reason-caption">基于演示影片资料和当轮匹配结果生成 · ${time(msg.created_at)}</p><div class="dialog-actions"><button class="button primary" data-action="close">继续选片</button></div>`)}

function filterSessions(){const query=$('#session-search').value.trim();document.querySelectorAll('.session-row').forEach(row=>row.hidden=!row.dataset.title.includes(query))}
function deleteSessionDialog(id){const session=state.sessions.find(s=>s.id===id);if(!session)return;modal(`<h2>删除这段会话？</h2><p class="session-delete-title">${esc(session.title)}</p><p>会话及聊天记录将删除，已保存的长期偏好、想看与观影记录会保留。仅属于本会话的临时条件将失效。</p><p>删除后无法恢复。</p><div class="dialog-actions"><button class="button" data-action="close">取消</button><button class="button danger" data-confirm-delete-session="${id}">确认删除会话</button></div>`)}
async function removeSession(id,button){if(demoJournal().get('pending:'+id)){toast('该会话有未决请求，核对前不能删除');return}button.disabled=true;try{await api(base()+'/sessions/'+id,'DELETE');if(sid===id){sid=state.sessions.find(s=>s.id!==id)?.id;if(!sid){const created=await api(base()+'/sessions','POST',{});sid=created.id}current=null;messages=[];draft='';pendingRequest=null;localStorage.setItem('yingji:demo:session:'+user,sid)}close();await refresh();toast('会话已删除')}finally{button.disabled=false}}
async function handleClick(event){const b=event.target.closest('button');if(!b)return;const d=b.dataset;if(d.action==='close'){close();return}if(busy)return;
 if(d.deleteSession){draft=$('#message-input')?.value??draft;deleteSessionDialog(d.deleteSession);return}
 if(d.confirmDeleteSession){await removeSession(d.confirmDeleteSession,b);return}
 if(d.action==='history'){$('#history').showModal();return}
 if(d.action==='close-history'){$('#history').close();return}
 if(d.mobile){draft=$('#message-input')?.value??draft;mobileTab=d.mobile;render();return}
 if(d.watch){watchFilter=d.watch;render();return}
 if(d.action==='add-condition'){editDialog(undefined,'temporary');return}
 if(d.action==='add-record'){editDialog(undefined,'watched');return}
 if(d.record){const facts=state.memories.filter(m=>m.status==='active'&&m.target===d.record);modal(`<h2>${esc(d.record)} · 已保存记录</h2>${facts.map(m=>`<div class="evidence-item"><strong>${esc(m.content)}</strong><p>录入时间 ${time(m.created_at)}（不是观影日期）</p><blockquote>${esc(m.source)}</blockquote><button class="button" data-edit="${m.id}">修改</button> <button class="button" data-delete="${m.id}">删除</button></div>`).join('')}`);return}
 if(d.round){const msg=messages.find(m=>m.id===d.round);modal(`<h2>这一轮的候选电影</h2><p>${time(msg.created_at)} · 保持当轮排序</p>${msg.payload.recommendations.map((m,i)=>`<div class="evidence-item">${i+1}. ${esc(m.title)} · ${esc(m.genre)} · ${m.duration?m.duration+' 分钟':'时长未知'}</div>`).join('')}`);return}
 if(d.action==='check-pending'){await refresh();return}
 if(d.action==='export-pending'){demoDownload('yingji-demo-pending-'+user+'.json',demoJournal().recovery());return}
 if(d.action==='retry-pending'){modal(`<h2>核对原请求</h2><p>此操作将手动POST原始内容与原ID，不是只读查询；不会创建新ID。</p><pre>${esc(JSON.stringify(pendingRequest,null,2))}</pre><button class="button primary" data-action="confirm-retry-demo">按原ID提交一次</button>`);return}
 if(d.action==='confirm-retry-demo'){close();await send(null,true);return}
 if(d.action==='load-older'){const box=$('#messages'),height=box.scrollHeight,top=box.scrollTop;demoLimit=Math.min(200,demoLimit+20);await refresh();$('#messages').scrollTop=$('#messages').scrollHeight-height+top;return}
 if(d.action==='export-history'){const selected=sid,owner=user,data=await api(base()+'/sessions/'+selected);demoDownload('yingji-demo-history-'+selected+'.json',{mode:'demo',user:owner,...data});return}
 if(d.entry){const text=d.entry==='text';$('#extract-form').hidden=!text;$('#memory-form').hidden=text;document.querySelectorAll('[data-entry]').forEach(b=>b.classList.toggle('active',b===event.target.closest('button')));return}
 if(d.action==='save-extracted'){const selected=[...document.querySelectorAll('[name="extracted"]:checked')].map(b=>extractedFacts[Number(b.value)]);if(!selected.length){toast('请至少选择一条记忆');return}b.disabled=true;try{await api(base()+'/memories/batch','POST',{session_id:sid,source:$('#memory-text').value,facts:selected});close();await refresh();toast(`已保存 ${selected.length} 条记忆`)}finally{b.disabled=false}return}
 if(d.genre){libraryGenre=d.genre;render();return}
 if(d.reason){const msg=latestRecommendation(),movie=msg?.payload.recommendations.find(m=>m.id===d.reason);if(movie)reasonDialog(movie,msg);return}
 if(d.page){if(!['chat','memory','watch','library'].includes(d.page))return;draft=$('#message-input')?.value??draft;page=d.page;location.hash=page;render()}
 else if(d.session){$('#history').close();sid=d.session;localStorage.setItem('yingji:demo:session:'+user,sid);page='chat';draft=demoJournal().get('draft:'+sid,'');pendingRequest=demoJournal().get('pending:'+sid);demoLimit=20;followBottom=true;await refresh()}
 else if(d.prompt){draft=d.prompt;$('#message-input').value=draft;$('#message-input').focus()}
 else if(d.send){await send(d.send)}
 else if(d.feedback){await send(({wants:'我想看',seen:'我看过',likes:'我喜欢',dislikes:'我不喜欢'})[d.feedback]+'《'+d.movie+'》')}
 else if(d.filter){filter=d.filter;render()}
 else if(d.source){sourceDialog(state.memories.find(m=>m.id===d.source))}
 else if(d.edit){editDialog(state.memories.find(m=>m.id===d.edit))}
 else if(d.toggle){const m=state.memories.find(m=>m.id===d.toggle);await api(base()+'/memories/'+m.id,'PATCH',{status:m.status==='active'?'paused':'active'});await refresh();toast(m.status==='active'?'已停用，后续推荐不再调用':'已恢复使用')}
 else if(d.delete){const m=state.memories.find(m=>m.id===d.delete);modal(`<h2>删除这条记忆？</h2><p>“${esc(m.content)}”</p><p>记忆正文与引用它的历史推荐依据会被清除。原始用户聊天保留，但不会重新提取或用于推荐。此操作不能撤销。</p><div class="dialog-actions"><button class="button" data-action="close">取消</button><button class="button danger" data-confirm-delete="${m.id}">删除记忆</button></div>`)}
 else if(d.confirmDelete){b.disabled=true;await api(base()+'/memories/'+d.confirmDelete,'DELETE');close();await refresh();toast('记忆已删除，原始用户聊天保留')}
 else if(d.evidence){const msg=messages.find(m=>m.id===d.evidence);let list=state.memories.filter(m=>msg.payload.used_memory_ids.includes(m.id));modal(`<h2>这一轮推荐的依据</h2><p>先检查临时硬约束，再参考偏好排序。下面为当轮读取的记录；当前状态可能已变化。</p>${list.map(m=>`<div class="evidence-item"><span class="tag">${names[m.kind]} · 当前${statuses[m.status]}</span><div>${esc(m.content)}</div><blockquote>“${esc(m.source)}”</blockquote></div>`).join('')||'<p>相关记录已删除。</p>'}<div class="dialog-actions"><button class="button primary" data-action="close">关闭</button></div>`)}
 else if(d.action==='new')await newSession();
 else if(d.action==='continue')await newSession(true);
 else if(d.action==='add-memory')editDialog();

}
document.addEventListener('click',e=>handleClick(e).catch(err=>{toast(err.message);e.target.disabled=false}));
document.addEventListener('input',e=>{if(e.target.id==='memory-text'){extractedFacts=[];$('#extract-result').innerHTML=''}if(e.target.id==='library-search'){librarySearch=e.target.value;const pos=e.target.selectionStart;render();$('#library-search').focus();$('#library-search').setSelectionRange(pos,pos)}if(e.target.id==='session-search'){filterSessions()}if(e.target.id==='watch-search'){watchSearch=e.target.value;const pos=e.target.selectionStart;render();$('#watch-search').focus();$('#watch-search').setSelectionRange(pos,pos)}if(e.target.id==='message-input'){draft=e.target.value;try{demoJournal().set('draft:'+sid,draft)}catch{toast('草稿无法保存，请检查浏览器存储空间')}};if(e.target.id==='memory-search'){search=e.target.value;const pos=e.target.selectionStart;render();$('#memory-search').focus();$('#memory-search').setSelectionRange(pos,pos)}});
document.addEventListener('change',e=>{if(e.target.id==='fact-kind')fillFactOptions();if(e.target.id==='fact-target')fillPredicate();if(e.target.id==='fact-predicate'&&['plan','watched'].includes($('#fact-kind').value))$('#fact-kind').value=e.target.value==='wants'?'plan':'watched'});
document.addEventListener('keydown',e=>{if(e.target.id==='message-input'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(e.target.value)}});
document.addEventListener('submit',async event=>{event.preventDefault();if(event.target.id==='chat-form'){await send($('#message-input').value);return}if(event.target.id==='extract-form'){const b=event.submitter;b.disabled=true;try{const result=await api(base()+'/memories/extract','POST',{session_id:sid,content:$('#memory-text').value});extractedFacts=result.facts;extractionView()}catch(err){toast(err.message)}finally{b.disabled=false}return}if(event.target.id==='memory-form'){const b=event.submitter;b.disabled=true;try{const id=event.target.dataset.id;await api(base()+'/memories'+(id?'/'+id:''),id?'PUT':'POST',{session_id:(id&&state.memories.find(m=>m.id===id)?.task_id?state.sessions.find(s=>s.task_id===state.memories.find(m=>m.id===id).task_id)?.id:sid),kind:$('#fact-kind').value,target:$('#fact-target').value,predicate:$('#fact-predicate').value});close();await refresh();toast('记忆已保存')}catch(err){toast(err.message);b.disabled=false}}});
$('#side-new').onclick=()=>newSession().catch(err=>toast(err.message));
$('#about').onclick=()=>modal(`<h2>使用说明</h2><div class="usage-steps"><div><span>01</span><section><h3>聊聊今晚想看什么</h3><p>输入喜欢的类型、想看的电影，或“今晚只看90分钟以内的喜剧”，获取推荐。</p></section></div><div><span>02</span><section><h3>让偏好成为记忆</h3><p>在“我的记忆”中输入文字并提取，核对后保存；也可手动选择，随时修改、停用或删除。</p></section></div><div><span>03</span><section><h3>发现电影，记录观影</h3><p>点击“片库”浏览影片，用“想看”“看过”保存状态，在观影清单中查看。</p></section></div><div><span>04</span><section><h3>查看推荐理由</h3><p>每部候选都提供故事看点、时长和匹配条件，帮你决定今晚看哪部。</p></section></div></div><p class="usage-note">当前为本地演示，使用12部虚构影片和规则提取，支持六种电影类型。长期偏好跨对话保留，临时条件用于本次选片并于北京时间午夜到期。</p><div class="dialog-actions"><button class="button primary" data-action="close">开始体验</button></div>`);
window.addEventListener('storage',e=>{if(e.key?.startsWith(demoJournal().prefix+'pending:')&&!busy){pendingRequest=demoJournal().get('pending:'+sid);render()}});
$('#user-select').onchange=async e=>{if(busy){e.target.value=user;return}++contextEpoch;user=e.target.value;localStorage.setItem('yingji:demo:user',user);sid=null;current=null;messages=[];draft='';pendingRequest=null;try{await init()}catch(err){toast(err.message)}};
async function init(){
 const token=++contextEpoch,owner=user;demoLimit=20;
 const next=await api('/api/v1/'+owner+'/state');if(token!==contextEpoch||owner!==user)return;state=next;
 sid=localStorage.getItem('yingji:demo:session:'+user);if(!state.sessions.some(s=>s.id===sid))sid=state.sessions[0]?.id;
 if(!sid){const created=await api('/api/v1/'+owner+'/sessions','POST',{});localStorage.setItem('yingji:demo:session:'+owner,created.id);if(token!==contextEpoch||owner!==user)return;sid=created.id}
 localStorage.setItem('yingji:demo:session:'+user,sid);draft=demoJournal().get('draft:'+sid,'');pendingRequest=demoJournal().get('pending:'+sid);followBottom=true;await refresh()
}

init().catch(err=>{$('#view').innerHTML=`<div class="error-box">${esc(err.message)}。请确认本地服务已启动。<button class="button" onclick="location.reload()">重试</button></div>`});

window.addEventListener('hashchange',()=>{const target=location.hash.slice(1);if(['chat','memory','watch','library'].includes(target)&&target!==page&&!busy){draft=$('#message-input')?.value??draft;page=target;render()}});

// Native disclosure controls retain keyboard support and close when dismissed.
document.addEventListener('click',event=>{
  document.querySelectorAll('.movie-rating[open]').forEach(details=>{
    if(!details.contains(event.target))details.open=false;
  });
});
document.addEventListener('keydown',event=>{
  if(event.key!=='Escape')return;
  const details=event.target.closest?.('.movie-rating[open]');
  if(details){details.open=false;details.querySelector('summary').focus();event.preventDefault();}
});
