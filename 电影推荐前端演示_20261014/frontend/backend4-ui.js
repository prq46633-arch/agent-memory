'use strict';
// Deliberately separate from demo's domain model and event handlers.
(function(){
  const {Backend4,Journal,integer,enums,explain,ApiError}=MovieAPI,api=new Backend4();
  const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let uid=null,journal,sid=null,session=null,sessions=[],messages=[],memories=[],page='chat',epoch=0,busy=false,notice='',draft='';
  const saved=localStorage.getItem('yingji:backend4:user');
  try{if(saved)uid=integer(saved,'user_id');}catch{}
  if(uid){journal=new Journal(localStorage,uid);sid=journal.get('session');}
  $('#user-select').hidden=true;
  $('#about').hidden=true;
  document.querySelectorAll('[data-page="watch"],[data-page="library"]').forEach(b=>{b.disabled=true;b.title='backend4 暂不支持';});
  $('.subbar > span').textContent='④ Mock 后端 · 不提供真实 LLM 偏好抽取或联网搜片';
  $('[data-action="history"]').hidden=true;
  $('.subbar').insertAdjacentHTML('afterend',`<section class="backend-controls"><form id="backend-user-form"><label>backend4 用户 ID <input id="backend-user" inputmode="numeric" pattern="[1-9][0-9]*" required value="${uid||''}" aria-describedby="backend-notice"></label><button class="button">连接用户</button></form><label>本轮策略 <select id="backend-strategy"><option value="no">No Memory</option><option value="all">All Memory</option><option value="selective">Selective Memory</option></select></label><button class="button" id="backend-refresh">核对历史与状态</button><p id="backend-notice" role="status" tabindex="-1"></p></section>`);
  $('#backend-strategy').value=journal?.get('strategy','selective')||'selective';
  function report(error){notice=typeof error==='string'?error:explain(error);$('#backend-notice').textContent=notice;$('#backend-notice').focus();}
  function list(data,key){const items=Array.isArray(data)?data:data?.[key];if(!Array.isArray(items))throw new ApiError(200,'invalid_response',`缺少 ${key} 数组，需核对 HTTP 协议`);return items;}
  function sessionObject(data){const s=data?.session||data;integer(s?.session_id,'session_id');return s;}
  function ended(){return session?.status==='ended'||!!session?.ended_at;}
  function pending(){return sid?journal?.get('chat:'+sid):null;}
  function statusView(m){return `<details class="backend-status"><summary>执行状态：${esc(m.status??'未知')}</summary><dl>${['request_id','session_id','turn_id','strategy','recommendation_status','usage_feedback_status','write_status','failed_steps','used_memory_ids'].map(k=>`<dt>${k}</dt><dd>${esc(m[k]==null?'未知':typeof m[k]==='object'?JSON.stringify(m[k]):m[k])}</dd>`).join('')}</dl></details>`;}
  function cards(items){return (items||[]).map(m=>`<article class="memory-card"><h3>${esc(m.title??(m.movie_id!=null?'电影 ID '+m.movie_id:'影片信息未提供'))}</h3>${m.year!=null?`<p>年份：${esc(m.year)}</p>`:''}${Array.isArray(m.genres)?`<p>${esc(m.genres.join(' · '))}</p>`:''}${m.reason!=null?`<p>推荐理由：${esc(m.reason)}</p>`:''}${m.used_memory_ids?`<small>关联记忆：${esc(m.used_memory_ids.join(', '))||'无'}</small>`:''}</article>`).join('');}
  function render(){
    const p=pending(),create=journal?.get('create'),end=journal?.get('end:'+sid);
    $('#nav-count').textContent=memories.filter(m=>m.status==='active').length;
    document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
    $('#view').innerHTML=`<div class="page backend-page"><h1>${page==='memory'?'我的记忆':'对话选片'} · Mock</h1><p>片库、观影清单、手动新增、文字提取、停用/恢复记忆、延续 task_id、物理删除会话暂不支持。</p><div class="backend-session-bar"><label>恢复 / 查看会话 <select id="backend-session" ${busy?'disabled':''}><option value="">请选择会话</option>${sessions.map(s=>`<option value="${esc(s.session_id)}" ${s.session_id===sid?'selected':''}>${esc(s.title||'会话 '+s.session_id)} · ${esc(s.status??(s.ended_at?'ended':'未知'))}</option>`).join('')}</select></label><button class="button" data-b4="new" ${busy||!uid?'disabled':''}>${create?'重试原创建请求':'新建会话'}</button><button class="button" data-b4="end" ${busy||!sid||ended()?'disabled':''}>${end?'重新核对结束会话':'结束当前会话'}</button></div>${create?`<p class="backend-warning">会话创建尚未确认，request_id：${esc(create.request_id)}。重试沿用原请求。</p>`:''}${p?`<section class="backend-warning"><strong>本会话有尚未确认的请求</strong><p>${esc(p.message)} · 策略 ${esc(p.strategy)} · ${esc(p.request_id)}</p><p>先核对历史；未查到不代表失败。重试只会发送这份原请求。</p><button class="button" data-b4="check" ${busy?'disabled':''}>查看历史 / 核对状态</button><button class="button" data-b4="retry" ${busy?'disabled':''}>按原 request_id 重试</button></section>`:''}${page==='memory'?memoryView():`<p>当前会话：${sid??'未创建'} · ${ended()?'已结束，可查看历史；继续聊天请新建':'可用状态以服务响应为准'}</p><div id="messages" aria-live="polite">${messages.map(m=>`<article class="backend-message"><strong>${m.role==='user'?'我':'助手'}</strong><p>${esc(m.text??'')}</p>${m.role==='user'?'':statusView(m)}<div class="memory-grid">${cards(m.recommendations)}</div></article>`).join('')}</div><form id="backend-chat"><label for="backend-message">聊天消息</label><textarea id="backend-message" required ${busy||!sid||ended()||p?'disabled':''}>${esc(draft)}</textarea><button class="button primary" ${busy||!sid||ended()||p?'disabled':''}>发送</button></form>`}${busy?'<p role="status">正在处理…</p>':''}</div>`;
    if(uid)orbitAvatars.decorate('backend4:'+uid);
    orbitMotion.decorate($('#view'),page);
  }
  function memoryView(){return `<div class="memory-grid">${memories.map(m=>`<article class="memory-card"><h3>${esc(m.movie_title||m.value||'记忆 '+m.memory_id)}</h3><p>${esc(m.status)} · ${esc(m.type)}</p><p>${['sentiment','seen','layer','confidence'].map(k=>`${k}: ${esc(m[k])}`).join(' · ')}</p>${m.status==='active'?`<button class="button" data-edit4="${esc(m.memory_id)}">编辑四字段</button><button class="button" data-remove4="${esc(m.memory_id)}">软删除</button>`:''}</article>`).join('')||'<p>没有记忆记录</p>'}</div>`;}
  async function load(){
    if(!uid)return;
    const token=++epoch,selected=sid;
    const [ss,mm]=await Promise.all([api.sessions(uid),api.memories(uid)]);
    let nextSession=null,history=[];
    if(selected){const [s,h]=await Promise.all([api.session(uid,selected),api.messages(uid,selected)]);nextSession=sessionObject(s);history=list(h,'messages');}
    if(token!==epoch)return;
    sessions=list(ss,'sessions');memories=list(mm,'memories');session=nextSession;
    messages=history;
    // Only a terminal assistant record bearing the exact request ID confirms a pending chat.
    const p=pending();
    if(p){const match=history.find(m=>m.role==='assistant'&&m.request_id===p.request_id&&['success','partial_success','failed'].includes(m.status));if(match)journal.complete('chat:'+sid,p,match);}
    // Keep acknowledged partial results even when the assistant write was not confirmed.
    const results=journal.get('results:'+sid,[]);
    for(const r of results)if(!messages.some(m=>m.role==='assistant'&&m.request_id===r.request_id))messages.push({...r,role:'assistant',text:r.reply});
    render();
  }
  async function task(fn){if(busy)return;busy=true;render();try{await fn();}catch(e){report(e);}finally{busy=false;render();}}
  async function endCurrent(){
    if(!sid||ended())return;
    if(pending())throw new ApiError(409,'pending_chat','请先核对当前会话尚未确认的聊天请求');
    journal.set('end:'+sid,{user_id:uid,session_id:sid});
    await api.end(uid,sid);
    const confirmed=sessionObject(await api.session(uid,sid));
    if(confirmed.status!=='ended'&&!confirmed.ended_at)throw new ApiError(409,'end_unconfirmed','尚未确认旧会话已结束，不会创建新会话');
    session=confirmed;journal.clear('end:'+sid);
  }
  async function newSession(){
    if(!uid)return;
    let body=journal.get('create');
    if(!body){await endCurrent();body=journal.prepare('create',{user_id:uid});}
    const response=await api.create(body),created=sessionObject(response);
    journal.set('session',created.session_id);journal.complete('create',body,response);
    sid=created.session_id;session=created;messages=[];draft='';++epoch;await load();
  }
  async function send(retry=false){
    const key='chat:'+integer(sid,'session_id');let body=journal.get(key);
    if(!retry&&body)throw new ApiError(409,'pending_chat','请先核对原请求');
    if(!body){body=journal.prepare(key,{user_id:uid,session_id:sid,strategy:$('#backend-strategy').value,message:draft});}
    const result=await api.chat(body);
    if(result?.request_id!==body.request_id||result?.session_id!==body.session_id||result?.strategy!==body.strategy||!['success','partial_success','failed'].includes(result?.status))throw new ApiError(200,'invalid_response','响应身份或状态无法核实，保留原请求');
    const saved=journal.get('results:'+sid,[]).filter(r=>r.request_id!==body.request_id);
    journal.set('results:'+sid,[...saved,result]);journal.complete(key,body,result);draft='';
    messages.push({role:'user',text:body.message},{...result,role:'assistant',text:result.reply});
    report(result.status==='partial_success'?'本轮部分成功：已保留回复、推荐和执行状态，不自动重跑。':result.status==='failed'?'本轮已明确失败，请查看失败步骤。':'本轮已完成');
    render();
    await load();
  }
  function edit(mid){const m=memories.find(x=>x.memory_id===mid);if(!m)return;$('#modal-content').innerHTML=`<h2>编辑记忆</h2><form id="backend-edit" data-mid="${mid}">${Object.entries(enums).map(([k,values])=>`<label>${k}<select name="${k}">${values.map(v=>`<option ${m[k]===v?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}<label>confidence<input name="confidence" type="number" min="0" max="1" step="any" required value="${esc(m.confidence)}"></label><p>仅 active 记忆可编辑；具体电影必须保留 event 层。</p><button class="button primary">保存</button></form>`;$('#modal').showModal();}
  $('#backend-user-form').onsubmit=e=>{e.preventDefault();try{const id=integer($('#backend-user').value,'user_id');localStorage.setItem('yingji:backend4:user',id);location.reload();}catch(error){report(error);}};
  $('#backend-strategy').onchange=e=>journal?.set('strategy',e.target.value);
  $('#backend-refresh').onclick=()=>task(async()=>{await load();report(pending()?'历史未确认原请求，仍保留 pending。':'已读取最新历史与状态');});
  document.addEventListener('change',e=>{if(e.target.id==='backend-session')task(async()=>{sid=e.target.value?integer(e.target.value,'session_id'):null;journal.set('session',sid);session=null;messages=[];draft='';++epoch;await load();});});
  document.addEventListener('input',e=>{if(e.target.id==='backend-message')draft=e.target.value;});
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b)return;
    if(b.dataset.action==='close'){$('#modal').close();return;}
    if(b.dataset.page && ['chat','memory'].includes(b.dataset.page)){page=b.dataset.page;render();return;}
    if(b.dataset.edit4){edit(integer(b.dataset.edit4));return;}
    if(b.dataset.remove4){const mid=integer(b.dataset.remove4);$('#modal-content').innerHTML=`<h2>软删除记忆？</h2><p>历史消息与推荐不会清空。此模式暂不支持恢复记忆。</p><button class="button danger" data-delete4="${mid}">确认软删除</button>`;$('#modal').showModal();return;}
    if(b.dataset.delete4){task(async()=>{await api.remove(uid,integer(b.dataset.delete4));$('#modal').close();await load();});return;}
    const actions={new:newSession,end:async()=>{await endCurrent();await load();},check:load,retry:()=>send(true)};
    if(actions[b.dataset.b4])task(actions[b.dataset.b4]);
  });
  document.addEventListener('submit',e=>{
    if(e.target.id==='backend-chat'){e.preventDefault();draft=$('#backend-message').value;if(draft.trim())task(()=>send());}
    if(e.target.id==='backend-edit'){e.preventDefault();const form=e.target,mid=integer(form.dataset.mid),fields=Object.fromEntries(new FormData(form));fields.confidence=Number(fields.confidence);task(async()=>{await api.edit(uid,mid,fields,memories.find(m=>m.memory_id===mid));$('#modal').close();await load();});}
  });
  render();if(uid)task(load);else report('请输入 backend4 正整数用户 ID 后连接。');
})();
