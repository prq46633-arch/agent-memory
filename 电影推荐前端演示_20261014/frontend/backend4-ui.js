'use strict';
// backend4 owns its data and handlers; demo retains its original domain model.
(function(){
  const {Backend4,Journal,integer,parseId,enums,memoryStatuses,validateChat,replayAllowed,explain,ApiError}=MovieAPI;
  let origin=MovieAPI.BACKEND4_ORIGIN;try{origin=MovieAPI.backendOrigin(localStorage.getItem('yingji:backend4:origin')||origin);}catch{}
  const api=new Backend4({origin}),history=new MovieHistory.HistoryWindow();
  const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const accountKey=`yingji:backend4:${encodeURIComponent(api.origin)}:user`;
  if(localStorage.getItem(accountKey)===null&&localStorage.getItem('yingji:backend4:user')!==null)localStorage.setItem(accountKey,localStorage.getItem('yingji:backend4:user'));
  let uid=null,journal,sid=null,session=null,sessions=[],messages=[],memories=[],receipts=[],page='chat',epoch=0,busy=false,draft='',health=null,memoryStatus='active',mutation=null,mobileTab='chat',healthAt=0,followBottom=true;
  try{const saved=localStorage.getItem(accountKey);if(saved)uid=parseId(saved);}catch{}
  if(uid){journal=new Journal(localStorage,uid,api.origin);sid=journal.get('session');if(sid!==null)integer(sid,'session_id');draft=journal.get('draft:'+sid,'');journal.prune();}
  $('#user-select').hidden=true;
  document.querySelectorAll('[data-page="watch"],[data-page="library"]').forEach(b=>{b.disabled=true;b.title='backend4 暂不支持';});
  $('.subbar').insertAdjacentHTML('afterend',`<section class="backend-controls"><form id="backend-user-form"><label>backend4 用户 ID <input id="backend-user" inputmode="numeric" pattern="[0-9]+" required value="${uid||''}" aria-describedby="backend-notice"></label><button class="button">连接用户</button></form><label>本轮策略 <select id="backend-strategy"><option value="no">No Memory</option><option value="all">All Memory</option><option value="selective">Selective Memory</option></select></label><button class="button" id="backend-refresh">刷新与核对</button><details class="backend-connection"><summary>连接设置</summary><form id="backend-origin-form"><label>本机后端地址<input id="backend-origin" type="url" required value="${esc(api.origin)}"></label><button class="button">切换连接</button></form><p>不同地址、用户和模式分别保存状态。</p></details><p id="backend-notice" role="status" tabindex="-1"></p></section>`);
  $('#backend-strategy').value=journal?.get('strategy','selective')||'selective';
  function report(error){
    const message=typeof error==='string'?error:explain(error);$('#backend-notice').textContent=message;
    if(typeof error!=='string'){
      if($('#modal').open){let box=$('#backend-modal-error');if(!box){box=document.createElement('p');box.id='backend-modal-error';box.className='backend-warning';box.setAttribute('role','alert');box.tabIndex=-1;$('#modal-content').prepend(box);}box.textContent=message;box.focus();}
      else $('#backend-notice').focus();
    }
  }
  function ended(){return !!session?.ended_at||!!journal?.get('ended:'+sid);}
  function pending(){return sid?journal?.get('chat:'+sid):null;}
  function writable(){return !!uid&&['mock','real'].includes(health?.dependency_mode);}
  function requireWrite(){if(!writable())throw new ApiError(0,'mode_unconfirmed','尚未确认后端运行模式；请刷新服务状态后操作');}
  function showDialog(html){$('#modal-content').innerHTML=html;decorateOrbitDialog();if(!$('#modal').open)$('#modal').showModal();}
  const fieldsView=BackendPresentation.fields,statusView=BackendPresentation.status,cards=BackendPresentation.cards,historyView=BackendPresentation.message;
  function receiptView(){return receipts.length?`<details class="backend-receipts"><summary>本地已确认回执 · 最近 ${receipts.length} 轮</summary><p>以下是本浏览器收到的请求响应；后端历史的执行状态仍为未知。</p>${receipts.map(r=>`<details class="backend-message" data-receipt="${esc(r.request_id)}"><summary>第 ${esc(r.turn_id)} 轮 · 本地回执：${esc(r.status)}</summary>${r.status==='partial_success'?'<p class="backend-warning">本轮部分成功，回复和推荐已保留；不重新提交整轮。</p>':''}<p>${esc(r.reply)}</p>${fieldsView(r,['request_id','session_id','turn_id','strategy','recommendation_status','usage_feedback_status','write_status','failed_steps','used_memory_ids'])}</details>`).join('')}</details>`:'';}
  function endView(){const r=journal?.get('ended:'+sid);return r?`<details class="backend-status" id="backend-end-changes"><summary>最近结束会话回执 · ${r.changes.length} 条记忆变更</summary>${r.changes.map(c=>fieldsView(c,['memory_id','op','reason','before','after'])).join('')||'<p>没有新增变更。</p>'}</details>`:'';}
  function render(){
    const previous=$('#messages'),scrollTop=previous?.scrollTop||0,atBottom=followBottom||!previous||previous.scrollHeight-previous.scrollTop-previous.clientHeight<80;
    const p=pending(),meta=journal?.get('chat-meta:'+sid),create=journal?.get('create'),end=journal?.get('end:'+sid);
    $('.subbar > span').textContent=health?.dependency_mode==='mock'?'④ Mock 后端 · 演示推荐，不提供真实 LLM 偏好抽取或联网搜片':health?.dependency_mode==='real'?'④ 真实依赖模式 · 模型结果请核对，Health不代表模型已验证可用':`④后端运行模式：${health?.dependency_mode||'未知'} · 当前只读`;
    $('#nav-count').textContent=memories.filter(m=>m.status==='active').length;
    document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
    $('#view').setAttribute('aria-busy',String(busy));
    $('#view').innerHTML=`<div class="page backend-page"><div class="backend-session-bar"><label>恢复 / 查看会话 <select id="backend-session" ${busy?'disabled':''}><option value="">请选择会话</option>${sessions.map(s=>`<option value="${s.session_id}" ${s.session_id===sid?'selected':''}>会话 ${s.session_id} · ${s.turn_count} 轮 · ${s.ended_at?'已结束':'未结束'}</option>`).join('')}</select></label><button class="button" data-b4="new" ${busy||!writable()?'disabled':''}>${create?'重试原创建请求':'新建会话'}</button><button class="button" data-b4="end" ${busy||!writable()||!sid||(ended()&&!end)?'disabled':''}>${end?'核对后再次结束会话':'结束当前会话'}</button></div>${create?`<p class="backend-warning">会话创建尚未确认，request_id：${esc(create.request_id)}。重试沿用原请求。</p>`:''}${p?`<section class="backend-warning"><strong>本会话有尚未确认的请求</strong><p>${esc(p.message)} · 原策略 ${esc(p.strategy)} · ${esc(p.request_id)}</p><p>先查看历史供核对。历史没有 request_id，不能确认请求终态；未查到消息也不代表未执行。</p>${meta?.error?`<p>${esc(explain(meta.error))}</p>`:''}<button class="button" data-b4="check" ${busy?'disabled':''}>查看历史供核对</button>${replayAllowed(meta?.error)&&(!meta?.dependency_mode||meta.dependency_mode===health?.dependency_mode)?`<button class="button" data-b4="retry" ${busy||!writable()?'disabled':''}>核对后尝试取回原响应</button>`:'<p>当前错误或依赖模式变化要求停止重复提交，请维护者核查原 ID 与请求体。</p>'}<details><summary>原始请求体</summary><pre>${esc(JSON.stringify(p,null,2))}</pre></details></section>`:''}${BackendPresentation.pendingCenter(journal?.unresolved()||[],busy)}${page==='memory'?memoryView():BackendPresentation.chat({sid,messages,memories,history,busy,disabled:busy||!writable()||!sid||ended()||p,draft,ended:ended(),mobileTab,real:health?.dependency_mode==='real',writable:writable(),strategy:$('#backend-strategy').selectedOptions[0].textContent})}${page==='chat'?receiptView():''}${session?`<details class="backend-status"><summary>查看会话详情 · ${esc(session.started_at)}</summary>${fieldsView(session,['session_id','user_id','started_at','last_active_at','ended_at','turn_count'])}</details>`:''}${endView()}</div>`;
    $('#session-list').innerHTML=sessions.map(s=>`<div class="session-row" data-title="会话 ${s.session_id}"><button class="session" data-b4-session="${s.session_id}"><span>会话 ${s.session_id}</span><small>${s.turn_count} 轮 · ${s.ended_at?'已结束':'未结束'}</small></button></div>`).join('')||'<p>还没有历史会话</p>';
    $('#session-search').dispatchEvent(new Event('input',{bubbles:true}));
    decorateOrbitUI({page,user:uid?`backend4:${encodeURIComponent(api.origin)}:${uid}`:'backend4:unconnected',hasRecommendation:messages.some(m=>m.role==='assistant'&&m.recommendations!==null),notify:report});
    const box=$('#messages');if(box)box.scrollTop=atBottom?box.scrollHeight:scrollTop;followBottom=false;
  }
  function memoryView(){
    const labels={active:'有效',all:'全部',expired:'已过期',forgotten:'已遗忘',deleted:'已软删除',long:'长期',short:'短期',event:'事件'},names={sentiment:'态度',seen:'是否看过',layer:'记忆层',confidence:'置信度'};
    const stats=[...['long','short','event'].map(layer=>[memories.filter(m=>m.layer===layer).length,labels[layer]+'记忆']),[memories.filter(m=>m.status==='active').length,'有效记忆']];
    return MovieUI.head('我的记忆','记住什么、保留多久、何时使用，由你决定。')+`<div class="statistics">${stats.map(([n,label])=>`<div class="stat"><span>${label}</span><strong>${String(n).padStart(2,'0')}</strong><small>当前筛选结果</small></div>`).join('')}</div><p class="backend-capability-note">支持四字段编辑和软删除；手动新增、文字录入、停用及恢复暂未提供。</p><div class="toolbar"><label>记忆状态 <select id="backend-memory-status">${['active','all','expired','forgotten','deleted'].map(s=>`<option value="${s}" ${memoryStatus===s?'selected':''}>${labels[s]}</option>`).join('')}</select></label></div>${mutation?`<details class="backend-status" id="backend-memory-change"><summary>最近记忆操作：${mutation.change?'已记录变更':'内容未变化，无新增日志'}</summary>${mutation.change?fieldsView(mutation.change,['log_id','memory_id','session_id','op','before','after','reason','created_at']):'<p>change = null</p>'}</details>`:''}<div class="memory-grid">${memories.map(m=>`<article class="memory-card"><div class="card-top"><span class="tag">${labels[m.layer]}记忆</span><span class="tag ${m.status==='active'?'':'gray'}">${labels[m.status]||esc(m.status)}</span></div><h3>${esc(m.movie_title||m.value||'记忆 '+m.memory_id)}</h3><p>${esc(m.type)}</p><p>${Object.keys(names).map(k=>`${names[k]}: ${esc(m[k])}`).join(' · ')}</p><details><summary>查看记忆来源与详情</summary>${fieldsView(m,['memory_id','user_id','about','source_text','session_id','created_at','updated_at','last_used_at'])}</details><div class="card-actions">${m.status==='active'?`<button class="button" data-edit4="${m.memory_id}" ${busy||!writable()?'disabled':''}>编辑四字段</button><button class="button" data-remove4="${m.memory_id}" ${busy||!writable()?'disabled':''}>软删除</button>`:''}</div></article>`).join('')||'<div class="empty-state"><h3>这里还没有符合条件的记忆</h3><p>可调整筛选，或返回对话表达喜好。Mock模式不会真实抽取偏好。</p></div>'}</div>`;
  }
  // Cache health for 30s; a chat refresh reads only history and memories.
  async function load({forceHealth=false,list=true,historyOnly=false}={}){
    const token=++epoch,selected=sid,jobs=[],names=[];
    const add=(name,promise)=>{names.push(name);jobs.push(promise);};
    if(forceHealth||!health||Date.now()-healthAt>30000)add('health',api.health());
    if(uid){
      if(list&&!historyOnly)add('sessions',api.sessions(uid));
      if(!historyOnly)add('memories',api.memories(uid,{status:memoryStatus}));
      if(selected)add('messages',api.messages(uid,selected,{last_n:history.limit}));
    }
    const results=await Promise.allSettled(jobs);if(token!==epoch||selected!==sid)return;
    const errors=[];
    results.forEach((r,i)=>{
      const name=names[i];if(r.status==='rejected'){errors.push(r.reason);if(name==='health'){health=null;healthAt=0;}return;}
      if(name==='health'){health=r.value;healthAt=Date.now();}
      if(name==='sessions'){sessions=r.value.sessions;session=sessions.find(s=>s.session_id===selected)||null;}
      if(name==='memories')memories=r.value.memories;
      if(name==='messages')messages=history.accept(r.value.messages);
    });
    if(!selected){session=null;messages=[];}
    receipts=journal?.get('results:'+selected,[])||[];
    render();if(errors.length)report([...new Set(errors.map(explain))].join('\n'));
  }
  async function write(fn){
    requireWrite();
    if(!navigator.locks)throw new ApiError(0,'browser_lock_unavailable','当前浏览器不支持跨标签页写保护，请使用新版Edge或Chrome');
    return navigator.locks.request(journal.prefix+'write',{ifAvailable:true},async lock=>{
      if(!lock)throw new ApiError(409,'user_busy','另一个标签页正在为该用户写入，请等待并核对历史');
      return fn();
    });
  }
  async function selectSession(value){
    sid=value?parseId(String(value),'session_id'):null;journal.set('session',sid);session=sessions.find(s=>s.session_id===sid)||null;messages=[];receipts=[];history.reset();followBottom=true;draft=journal.get('draft:'+sid,'');++epoch;$('#history').close();page='chat';await load();
  }
  function download(name,value){const blob=new Blob([JSON.stringify(value,null,2)],{type:'application/json;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  async function task(fn){if(busy)return;busy=true;render();try{await fn();}catch(e){report(e);}finally{busy=false;render();}}
  async function endCurrent(){
    if(!sid||(ended()&&!journal.get('end:'+sid)))return;
    if(pending())throw new ApiError(409,'pending_chat','请先请④核查当前会话尚未确认的请求；历史不能确认其终态');
    const original=sid; journal.set('end:'+original,{user_id:uid,session_id:original});
    const result=await api.end(uid,original);
    // A validated HTTP 200 EndResponse is the acknowledgement; no synthetic Log or timestamp.
    journal.set('ended:'+original,result);journal.clear('end:'+original);
    report(`会话已结束，历史保留；本次记忆变更 ${result.changes.length} 条。`);
  }
  async function newSession(){
    requireWrite();let body=journal.get('create');
    if(!body){await endCurrent();body=journal.prepare('create',{user_id:uid});}
    const created=await api.create(body);
    journal.set('session',created.session_id);journal.complete('create',body,created);
    sid=created.session_id;session=created;messages=[];receipts=[];history.reset();followBottom=true;draft='';++epoch;await load();
  }
  async function send(retry=false){
    requireWrite();if(ended())throw new ApiError(409,'session_ended','会话已结束');const key='chat:'+integer(sid,'session_id');let body=journal.get(key);
    if(!retry&&body)throw new ApiError(409,'pending_chat','当前有未确认请求，请保留原 ID');
    if(retry&&(!replayAllowed(journal.get('chat-meta:'+sid)?.error)||(journal.get('chat-meta:'+sid)?.dependency_mode&&journal.get('chat-meta:'+sid).dependency_mode!==health.dependency_mode)))throw new ApiError(409,'replay_stopped','原请求需④核查，已停止重复提交');
    if(!body){const candidate={user_id:uid,session_id:sid,strategy:$('#backend-strategy').value,message:draft};validateChat({...candidate,request_id:'preflight'});body=journal.prepare(key,candidate);}
    // A migrated/crash-recovered pending may predate attempt metadata: treat it as uncertain.
    const prior=journal.get('chat-meta:'+sid,{attempts:retry?1:0,uncertain:retry});
    journal.set('chat-meta:'+sid,{attempts:prior.attempts+1,uncertain:true,error:null,dependency_mode:prior.dependency_mode||health.dependency_mode,started_at:prior.started_at||new Date().toISOString()});
    let result;
    try{result=await api.chat(body);}catch(e){
      journal.set('chat-meta:'+sid,{attempts:prior.attempts+1,uncertain:true,dependency_mode:prior.dependency_mode||health.dependency_mode,started_at:prior.started_at||new Date().toISOString(),error:{status:e.status,code:e.code,message:e.message}});
      // An initial explicit validation rejection has not registered this operation.
      if(e.status===400&&!prior.uncertain){journal.set('rejected:'+body.request_id,{body,error:{status:e.status,code:e.code,message:e.message}});journal.clear(key);journal.clear('chat-meta:'+sid);}
      throw e;
    }
    journal.complete(key,body,result);journal.clear('chat-meta:'+sid);journal.clear('draft:'+sid);draft='';followBottom=true;
    if(session)session.turn_count=Math.max(session.turn_count,result.turn_id);
    report(result.status==='partial_success'?'本轮部分成功：已保留回复、推荐和执行状态，不自动重跑。':'已收到本轮响应；执行状态见本地已确认回执。');
    await load({list:false});
  }
  function retryDialog(){const p=pending();if(!p)return;showDialog(`<h2>核对原请求后手动提交</h2><p>历史没有请求终态。只有后端已经 completed 且指纹相同，才会返回保存的原响应；其他状态可能仍需④核查。此操作会 POST 原请求，不是只读查询。</p><pre>${esc(JSON.stringify(p,null,2))}</pre><button class="button" data-action="close">取消</button><button class="button primary" data-b4="confirm-retry">按原 ID 和原请求提交一次</button>`);}
  function edit(mid){const m=memories.find(x=>x.memory_id===mid);if(!m)return;showDialog(`<h2>编辑记忆</h2><form id="backend-edit" data-mid="${mid}">${Object.entries(enums).map(([k,values])=>`<label>${k}<select name="${k}">${values.map(v=>`<option ${m[k]===v?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}<label>confidence<input name="confidence" type="number" min="0" max="1" step="any" required value="${esc(m.confidence)}"></label><p>仅 active 记忆可编辑；具体电影必须保留 event 层。</p><button class="button primary">保存</button></form>`);}
  $('#backend-user-form').onsubmit=e=>{e.preventDefault();try{const id=parseId($('#backend-user').value);localStorage.setItem(accountKey,id);location.reload();}catch(error){report(error);}};
  $('#backend-strategy').onchange=e=>{try{journal?.set('strategy',e.target.value);render();}catch(error){report(error);}};
  $('#backend-refresh').onclick=()=>task(()=>load({forceHealth:true}));
  $('#side-new').onclick=()=>task(()=>write(newSession));
  $('#backend-origin-form').onsubmit=e=>{e.preventDefault();try{localStorage.setItem('yingji:backend4:origin',MovieAPI.backendOrigin($('#backend-origin').value));location.reload();}catch(error){report(error);}};
  $('#about').onclick=()=>showDialog(`<h2>使用说明</h2><p>同一界面，两套数据：demo提供片库、观影清单和规则演示；backend4连接独立后端，可按轮切换No、All、Selective。</p><p>Mock不会真实抽取偏好。real表示已配置真实依赖，不保证模型已可用；生成结果请在我的记忆中核对。</p><p>断网或超时后先查看历史、导出核对材料。历史不是请求状态接口，不能据此自动清除未决请求或换ID重发。部分成功保留已有结果。</p><p>历史默认载入最近20轮，可按需扩展至200轮，更早记录可导出完整历史。接口尚无游标分页。</p><p>backend4暂不支持片库、观影清单、手动新增记忆、文字录入、停用/恢复、延续task_id和会话物理删除。</p><button class="button primary" data-action="close">知道了</button>`);
  document.addEventListener('change',e=>{
    if(e.target.id==='backend-session')task(()=>selectSession(e.target.value));
    if(e.target.id==='backend-memory-status')task(async()=>{if(memoryStatuses.includes(e.target.value)||e.target.value==='all'){memoryStatus=e.target.value;await load({list:false});}});
  });
  document.addEventListener('input',e=>{if(e.target.id==='backend-message'){draft=e.target.value;try{journal?.set('draft:'+sid,draft);}catch{report('草稿无法保存，请检查浏览器存储空间；发送前会先保存请求。');}}if(e.target.id==='session-search')document.querySelectorAll('#session-list .session-row').forEach(row=>{row.hidden=!row.dataset.title.includes(e.target.value);});});
  document.addEventListener('keydown',e=>{if(e.target.id==='backend-message'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();draft=e.target.value;if(draft.trim())task(()=>write(()=>send()));}});
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b||b.disabled)return;
    if(b.dataset.action==='history'){$('#history').showModal();return;}
    if(b.dataset.action==='close-history'){$('#history').close();return;}
    if(b.dataset.action==='close'){$('#modal').close();return;}
    if(b.dataset.page&&['chat','memory'].includes(b.dataset.page)){page=b.dataset.page;render();return;}
    if(busy)return;
    if(b.dataset.mobile){mobileTab=b.dataset.mobile;render();return;}
    if(b.dataset.prompt){draft=b.dataset.prompt;journal?.set('draft:'+sid,draft);render();$('#backend-message').focus();return;}
    if(b.dataset.b4Session||b.dataset.pendingSession){task(()=>selectSession(b.dataset.b4Session||b.dataset.pendingSession));return;}
    if(b.dataset.edit4){edit(parseId(b.dataset.edit4,'value'));return;}
    if(b.dataset.remove4){showDialog(`<h2>软删除记忆？</h2><p>历史消息、推荐和日志不会清空。此模式暂不支持恢复记忆。</p><button class="button danger" data-delete4="${parseId(b.dataset.remove4,'value')}">确认软删除</button>`);return;}
    if(b.dataset.delete4){task(()=>write(async()=>{mutation=await api.remove(uid,parseId(b.dataset.delete4,'value'));$('#modal').close();await load({list:false});}));return;}
    const actions={new:()=>write(newSession),'new-composer':()=>write(newSession),end:()=>write(async()=>{await endCurrent();await load();}),check:()=>load({forceHealth:true}),retry:retryDialog,'confirm-retry':()=>write(async()=>{$('#modal').close();await send(true);}),more:async()=>{const box=$('#messages'),oldHeight=box.scrollHeight,oldTop=box.scrollTop;history.more();await load({list:false,historyOnly:true});$('#messages').scrollTop=$('#messages').scrollHeight-oldHeight+oldTop;},'export-pending':()=>download('yingji-pending-'+uid+'.json',journal.recovery()),'export-history':async()=>{const selected=sid,result=await api.messages(uid,selected);download('yingji-history-'+uid+'-'+selected+'.json',{origin:api.origin,user_id:uid,session_id:selected,...result});}};
    if(actions[b.dataset.b4])task(actions[b.dataset.b4]);
  });
  document.addEventListener('submit',e=>{
    if(e.target.id==='backend-chat'){e.preventDefault();draft=$('#backend-message').value;if(draft.trim())task(()=>write(()=>send()));}
    if(e.target.id==='backend-edit'){e.preventDefault();const form=e.target,mid=parseId(form.dataset.mid,'value'),fields=Object.fromEntries(new FormData(form));fields.confidence=Number(fields.confidence);task(()=>write(async()=>{mutation=await api.edit(uid,mid,fields,memories.find(m=>m.memory_id===mid));$('#modal').close();await load({list:false});}));}
  });
  window.addEventListener('storage',e=>{if(e.key?.startsWith(journal?.prefix)&&!busy){receipts=journal.get('results:'+sid,[]);render();}});
  render();task(load);if(!uid)report('请输入 backend4 正整数用户 ID；连接后可明确新建测试会话。');
})();
