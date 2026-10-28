'use strict';
// backend4 owns its data and handlers; demo retains its original domain model.
(function(){
  const {Backend4,Journal,integer,parseId,enums,memoryStatuses,validateChat,replayAllowed,explain,ApiError}=MovieAPI,api=new Backend4();
  const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const accountKey=`yingji:backend4:${encodeURIComponent(api.origin)}:user`;
  if(localStorage.getItem(accountKey)===null&&localStorage.getItem('yingji:backend4:user')!==null)localStorage.setItem(accountKey,localStorage.getItem('yingji:backend4:user'));
  let uid=null,journal,sid=null,session=null,sessions=[],messages=[],memories=[],receipts=[],page='chat',epoch=0,busy=false,draft='',health=null,memoryStatus='active',mutation=null;
  try{const saved=localStorage.getItem(accountKey);if(saved)uid=parseId(saved);}catch{}
  if(uid){journal=new Journal(localStorage,uid,api.origin);sid=journal.get('session');if(sid!==null)integer(sid,'session_id');}
  $('#user-select').hidden=true;$('#about').hidden=true;
  document.querySelectorAll('[data-page="watch"],[data-page="library"]').forEach(b=>{b.disabled=true;b.title='backend4 暂不支持';});
  $('[data-action="history"]').hidden=true;
  $('.subbar').insertAdjacentHTML('afterend',`<section class="backend-controls"><form id="backend-user-form"><label>backend4 用户 ID <input id="backend-user" inputmode="numeric" pattern="[0-9]+" required value="${uid||''}" aria-describedby="backend-notice"></label><button class="button">连接用户</button></form><label>本轮策略 <select id="backend-strategy"><option value="no">No Memory</option><option value="all">All Memory</option><option value="selective">Selective Memory</option></select></label><button class="button" id="backend-refresh">查看历史与服务状态</button><p id="backend-notice" role="status" tabindex="-1"></p></section>`);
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
  function writable(){return !!uid&&health?.dependency_mode==='mock';}
  function requireWrite(){if(!writable())throw new ApiError(0,'mode_unconfirmed','尚未确认 Mock 运行模式；请刷新服务状态后操作');}
  function showDialog(html){$('#modal-content').innerHTML=html;if(!$('#modal').open)$('#modal').showModal();}
  function fieldsView(v,fields){return `<dl>${fields.map(k=>`<dt>${esc(k)}</dt><dd>${esc(v[k]===null?'未知':typeof v[k]==='object'?JSON.stringify(v[k]):v[k]??'未提供')}</dd>`).join('')}</dl>`;}
  function statusView(m){return `<details class="backend-status"><summary>执行状态：${esc(m.status??'未知')}</summary>${fieldsView(m,['session_id','turn_id','strategy','recommendation_status','usage_feedback_status','write_status','failed_steps'])}</details>`;}
  function cards(items){return items.map(m=>`<article class="memory-card"><h3>${esc(m.title??(m.movie_id!=null?'电影 ID '+m.movie_id:'影片信息未提供'))}</h3>${m.year!=null?`<p>年份：${esc(m.year)}</p>`:''}${Array.isArray(m.genres)?`<p>${esc(m.genres.join(' · '))}</p>`:''}${m.reason!=null?`<p>推荐理由：${esc(m.reason)}</p>`:''}${Array.isArray(m.used_memory_ids)?`<small>关联记忆：${esc(m.used_memory_ids.join(', '))||'无'}</small>`:''}</article>`).join('');}
  function historyView(m){return `<article class="backend-message" data-history-turn="${m.turn_id}"><strong>${m.role==='user'?'我':'助手'} · 后端历史 · 第 ${m.turn_id} 轮</strong><p>${esc(m.text)}</p>${m.role==='assistant'?`${statusView(m)}<p>推荐快照：${esc(m.snapshot_status)}</p>${m.recommendations===null?'<p>推荐快照未提供或不可用，不能当作空推荐。</p>':m.recommendations.length?`<div class="memory-grid">${cards(m.recommendations)}</div>`:'<p>本轮推荐列表为空。</p>'}`:''}</article>`;}
  function receiptView(){return receipts.length?`<section class="backend-receipts"><h2>本地已确认回执</h2><p>以下是本浏览器收到的请求响应；后端历史的执行状态仍为未知。</p>${receipts.map(r=>`<details class="backend-message" data-receipt="${esc(r.request_id)}"><summary>第 ${esc(r.turn_id)} 轮 · 本地回执：${esc(r.status)}</summary>${r.status==='partial_success'?'<p class="backend-warning">本轮部分成功，回复和推荐已保留；不重新提交整轮。</p>':''}<p>${esc(r.reply)}</p>${fieldsView(r,['request_id','session_id','turn_id','strategy','recommendation_status','usage_feedback_status','write_status','failed_steps','used_memory_ids'])}<div class="memory-grid">${cards(r.recommendations||[])}</div></details>`).join('')}</section>`:'';}
  function endView(){const r=journal?.get('ended:'+sid);return r?`<details class="backend-status" id="backend-end-changes"><summary>最近结束会话回执 · ${r.changes.length} 条记忆变更</summary>${r.changes.map(c=>fieldsView(c,['memory_id','op','reason','before','after'])).join('')||'<p>没有新增变更。</p>'}</details>`:'';}
  function render(){
    const p=pending(),meta=journal?.get('chat-meta:'+sid),create=journal?.get('create'),end=journal?.get('end:'+sid);
    $('.subbar > span').textContent=health?.dependency_mode==='mock'?'④ Mock 后端 · 演示推荐，不提供真实 LLM 偏好抽取或联网搜片':`④后端运行模式：${health?.dependency_mode||'未知'} · 当前只读，需确认 Mock`;
    $('#nav-count').textContent=memories.filter(m=>m.status==='active').length;
    document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
    $('#view').innerHTML=`<div class="page backend-page"><h1>${page==='memory'?'我的记忆':'对话选片'} · backend4</h1><p>片库、观影清单、手动新增、文字提取、停用/恢复记忆、延续 task_id、物理删除会话暂不支持。</p><div class="backend-session-bar"><label>恢复 / 查看会话 <select id="backend-session" ${busy?'disabled':''}><option value="">请选择会话</option>${sessions.map(s=>`<option value="${s.session_id}" ${s.session_id===sid?'selected':''}>会话 ${s.session_id} · ${s.turn_count} 轮 · ${s.ended_at?'已结束':'未结束'}</option>`).join('')}</select></label><button class="button" data-b4="new" ${busy||!writable()?'disabled':''}>${create?'重试原创建请求':'新建会话'}</button><button class="button" data-b4="end" ${busy||!writable()||!sid||(ended()&&!end)?'disabled':''}>${end?'核对后再次结束会话':'结束当前会话'}</button></div>${session?`<details class="backend-status"><summary>查看会话详情 · ${esc(session.started_at)}</summary>${fieldsView(session,['session_id','user_id','started_at','last_active_at','ended_at','turn_count'])}</details>`:''}${endView()}${create?`<p class="backend-warning">会话创建尚未确认，request_id：${esc(create.request_id)}。重试沿用原请求。</p>`:''}${p?`<section class="backend-warning"><strong>本会话有尚未确认的请求</strong><p>${esc(p.message)} · 原策略 ${esc(p.strategy)} · ${esc(p.request_id)}</p><p>历史没有 request_id，不能确认请求终态；未查到消息也不代表未执行。</p>${meta?.error?`<p>${esc(explain(meta.error))}</p>`:''}<button class="button" data-b4="check" ${busy?'disabled':''}>查看历史供核对</button>${replayAllowed(meta?.error)?`<button class="button" data-b4="retry" ${busy||!writable()?'disabled':''}>核对后尝试取回原响应</button>`:'<p>当前错误要求停止重复提交，请④核查原 ID 与请求体。</p>'}<details><summary>原始请求体</summary><pre>${esc(JSON.stringify(p,null,2))}</pre></details></section>`:''}${page==='memory'?memoryView():`<p>当前会话：${sid??'未选择'} · ${ended()?'已结束，可查看历史；继续聊天请新建':'未结束会话可发送消息'}</p><div id="messages" aria-live="polite">${messages.map(historyView).join('')}</div>${receiptView()}<form id="backend-chat"><label for="backend-message">聊天消息（最多10000个 Unicode 字符，保留首尾空白）</label><textarea id="backend-message" required ${busy||!writable()||!sid||ended()||p?'disabled':''}>${esc(draft)}</textarea><button class="button primary" ${busy||!writable()||!sid||ended()||p?'disabled':''}>发送</button></form>`}${busy?'<p role="status">正在处理…</p>':''}</div>`;
    if(uid)orbitAvatars.decorate(`backend4:${encodeURIComponent(api.origin)}:${uid}`,report);
    orbitMotion.decorate($('#view'),page);
  }
  function memoryView(){return `<label>记忆状态 <select id="backend-memory-status">${['active','all','expired','forgotten','deleted'].map(s=>`<option value="${s}" ${memoryStatus===s?'selected':''}>${s}</option>`).join('')}</select></label>${mutation?`<details class="backend-status" id="backend-memory-change"><summary>最近记忆操作：${mutation.change?'已记录变更':'内容未变化，无新增日志'}</summary>${mutation.change?fieldsView(mutation.change,['log_id','memory_id','session_id','op','before','after','reason','created_at']):'<p>change = null</p>'}</details>`:''}<div class="memory-grid">${memories.map(m=>`<article class="memory-card"><h3>${esc(m.movie_title||m.value||'记忆 '+m.memory_id)}</h3><p>${esc(m.status)} · ${esc(m.type)}</p><p>${['sentiment','seen','layer','confidence'].map(k=>`${k}: ${esc(m[k])}`).join(' · ')}</p><details><summary>查看记忆来源与详情</summary>${fieldsView(m,['memory_id','user_id','about','source_text','session_id','created_at','updated_at','last_used_at'])}</details>${m.status==='active'?`<button class="button" data-edit4="${m.memory_id}" ${busy||!writable()?'disabled':''}>编辑四字段</button><button class="button" data-remove4="${m.memory_id}" ${busy||!writable()?'disabled':''}>软删除</button>`:''}</article>`).join('')||'<p>没有符合条件的记忆记录</p>'}</div>`;}
  async function load(){
    const token=++epoch,selected=sid;
    const jobs=[api.health()];if(uid)jobs.push(api.sessions(uid),api.memories(uid,{status:memoryStatus}));
    if(uid&&selected)jobs.push(api.session(uid,selected),api.messages(uid,selected));
    const results=await Promise.allSettled(jobs);if(token!==epoch)return;
    health=results[0].status==='fulfilled'?results[0].value:null;
    const errors=[];results.forEach(r=>{if(r.status==='rejected')errors.push(r.reason);});
    if(uid){
      sessions=results[1].status==='fulfilled'?results[1].value.sessions:[];
      memories=results[2].status==='fulfilled'?results[2].value.memories:[];
      if(selected){session=results[3].status==='fulfilled'?results[3].value:null;messages=results[4].status==='fulfilled'?results[4].value.messages:[];}
      else{session=null;messages=[];}
      receipts=journal.get('results:'+selected,[]);
    }
    render();if(errors.length)report(errors.map(explain).join('\n'));
  }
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
    sid=created.session_id;session=created;messages=[];receipts=[];draft='';++epoch;await load();
  }
  async function send(retry=false){
    requireWrite();const key='chat:'+integer(sid,'session_id');let body=journal.get(key);
    if(!retry&&body)throw new ApiError(409,'pending_chat','当前有未确认请求，请保留原 ID');
    if(retry&&!replayAllowed(journal.get('chat-meta:'+sid)?.error))throw new ApiError(409,'replay_stopped','原请求需④核查，已停止重复提交');
    if(!body){const candidate={user_id:uid,session_id:sid,strategy:$('#backend-strategy').value,message:draft};validateChat({...candidate,request_id:'preflight'});body=journal.prepare(key,candidate);}
    // A migrated/crash-recovered pending may predate attempt metadata: treat it as uncertain.
    const prior=journal.get('chat-meta:'+sid,{attempts:retry?1:0,uncertain:retry});
    journal.set('chat-meta:'+sid,{attempts:prior.attempts+1,uncertain:true,error:null});
    let result;
    try{result=await api.chat(body);}catch(e){
      journal.set('chat-meta:'+sid,{attempts:prior.attempts+1,uncertain:true,error:{status:e.status,code:e.code,message:e.message}});
      // An initial explicit validation rejection has not registered this operation.
      if(e.status===400&&!prior.uncertain){journal.set('rejected:'+body.request_id,{body,error:{status:e.status,code:e.code,message:e.message}});journal.clear(key);journal.clear('chat-meta:'+sid);}
      throw e;
    }
    const saved=journal.get('results:'+sid,[]).filter(r=>r.request_id!==body.request_id);
    journal.set('results:'+sid,[...saved,result]);journal.complete(key,body,result);journal.clear('chat-meta:'+sid);draft='';
    report(result.status==='partial_success'?'本轮部分成功：已保留回复、推荐和执行状态，不自动重跑。':'已收到本轮响应；执行状态见本地已确认回执。');
    await load();
  }
  function retryDialog(){const p=pending();if(!p)return;showDialog(`<h2>核对原请求后手动提交</h2><p>历史没有请求终态。只有后端已经 completed 且指纹相同，才会返回保存的原响应；其他状态可能仍需④核查。此操作会 POST 原请求，不是只读查询。</p><pre>${esc(JSON.stringify(p,null,2))}</pre><button class="button" data-action="close">取消</button><button class="button primary" data-b4="confirm-retry">按原 ID 和原请求提交一次</button>`);}
  function edit(mid){const m=memories.find(x=>x.memory_id===mid);if(!m)return;showDialog(`<h2>编辑记忆</h2><form id="backend-edit" data-mid="${mid}">${Object.entries(enums).map(([k,values])=>`<label>${k}<select name="${k}">${values.map(v=>`<option ${m[k]===v?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}<label>confidence<input name="confidence" type="number" min="0" max="1" step="any" required value="${esc(m.confidence)}"></label><p>仅 active 记忆可编辑；具体电影必须保留 event 层。</p><button class="button primary">保存</button></form>`);}
  $('#backend-user-form').onsubmit=e=>{e.preventDefault();try{const id=parseId($('#backend-user').value);localStorage.setItem(accountKey,id);location.reload();}catch(error){report(error);}};
  $('#backend-strategy').onchange=e=>journal?.set('strategy',e.target.value);
  $('#backend-refresh').onclick=()=>task(load);
  document.addEventListener('change',e=>{
    if(e.target.id==='backend-session')task(async()=>{sid=e.target.value?parseId(e.target.value,'session_id'):null;journal.set('session',sid);session=null;messages=[];receipts=[];draft='';++epoch;await load();});
    if(e.target.id==='backend-memory-status')task(async()=>{if(memoryStatuses.includes(e.target.value)||e.target.value==='all'){memoryStatus=e.target.value;await load();}});
  });
  document.addEventListener('input',e=>{if(e.target.id==='backend-message')draft=e.target.value;});
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b||b.disabled)return;
    if(b.dataset.action==='close'){$('#modal').close();return;}
    if(b.dataset.page&&['chat','memory'].includes(b.dataset.page)){page=b.dataset.page;render();return;}
    if(busy)return;
    if(b.dataset.edit4){edit(parseId(b.dataset.edit4,'value'));return;}
    if(b.dataset.remove4){showDialog(`<h2>软删除记忆？</h2><p>历史消息、推荐和日志不会清空。此模式暂不支持恢复记忆。</p><button class="button danger" data-delete4="${parseId(b.dataset.remove4,'value')}">确认软删除</button>`);return;}
    if(b.dataset.delete4){task(async()=>{requireWrite();mutation=await api.remove(uid,parseId(b.dataset.delete4,'value'));$('#modal').close();await load();});return;}
    const actions={new:newSession,end:async()=>{requireWrite();await endCurrent();await load();},check:load,retry:retryDialog,'confirm-retry':async()=>{$('#modal').close();await send(true);}};
    if(actions[b.dataset.b4])task(actions[b.dataset.b4]);
  });
  document.addEventListener('submit',e=>{
    if(e.target.id==='backend-chat'){e.preventDefault();draft=$('#backend-message').value;if(draft.trim())task(()=>send());}
    if(e.target.id==='backend-edit'){e.preventDefault();const form=e.target,mid=parseId(form.dataset.mid,'value'),fields=Object.fromEntries(new FormData(form));fields.confidence=Number(fields.confidence);task(async()=>{requireWrite();mutation=await api.edit(uid,mid,fields,memories.find(m=>m.memory_id===mid));$('#modal').close();await load();});}
  });
  render();task(load);if(!uid)report('请输入 backend4 正整数用户 ID；连接后可明确新建测试会话。');
})();
