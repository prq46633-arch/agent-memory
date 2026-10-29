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
  document.querySelectorAll('[data-page="watch"],[data-page="library"]').forEach(b=>{b.disabled=true;b.title='backend4 Not supported';});
  $('.subbar').insertAdjacentHTML('afterend',`<section class="backend-controls"><form id="backend-user-form"><label>backend4 User ID <input id="backend-user" inputmode="numeric" pattern="[0-9]+" required value="${uid||''}" aria-describedby="backend-notice"></label><button class="button">Connect user</button></form><label>Strategy <select id="backend-strategy"><option value="no">No Memory</option><option value="all">All Memory</option><option value="selective">Selective Memory</option></select></label><button class="button" id="backend-refresh">Refresh status</button><details class="backend-connection"><summary>Connection settings</summary><form id="backend-origin-form"><label>Local backend address<input id="backend-origin" type="url" required value="${esc(api.origin)}"></label><button class="button">Connect</button></form><p>Separate state for each address, user and mode.</p></details><p id="backend-notice" role="status" tabindex="-1"></p></section>`);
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
  function requireWrite(){if(!writable())throw new ApiError(0,'mode_unconfirmed','Backend mode is unconfirmed. Refresh service status before writing.');}
  function showDialog(html){$('#modal-content').innerHTML=html;decorateOrbitDialog();if(!$('#modal').open)$('#modal').showModal();}
  const fieldsView=BackendPresentation.fields,statusView=BackendPresentation.status,cards=BackendPresentation.cards,historyView=BackendPresentation.message;
  function receiptView(){return receipts.length?`<details class="backend-receipts"><summary>Confirmed local receipts · Latest ${receipts.length} turns</summary><p>These responses were confirmed in this browser. Execution states in backend history remain unknown.</p>${receipts.map(r=>`<details class="backend-message" data-receipt="${esc(r.request_id)}"><summary>Turn ${esc(r.turn_id)} · Local receipt: ${esc(r.status)}</summary>${r.status==='partial_success'?'<p class="backend-warning">This turn partly succeeded. The reply and picks are retained; do not resubmit the whole turn.</p>':''}<p>${esc(r.reply)}</p>${fieldsView(r,['request_id','session_id','turn_id','strategy','recommendation_status','usage_feedback_status','write_status','failed_steps','used_memory_ids'])}</details>`).join('')}</details>`:'';}
  function endView(){const r=journal?.get('ended:'+sid);return r?`<details class="backend-status" id="backend-end-changes"><summary>Last session-end receipt · ${r.changes.length} memory changes</summary>${r.changes.map(c=>fieldsView(c,['memory_id','op','reason','before','after'])).join('')||'<p>No new changes.</p>'}</details>`:'';}
  function render(){
    const previous=$('#messages'),scrollTop=previous?.scrollTop||0,atBottom=followBottom||!previous||previous.scrollHeight-previous.scrollTop-previous.clientHeight<80;
    const p=pending(),meta=journal?.get('chat-meta:'+sid),create=journal?.get('create'),end=journal?.get('end:'+sid);
    $('.subbar > span').textContent=health?.dependency_mode==='mock'?'Mock backend · Simulated picks, without real LLM extraction or web search':health?.dependency_mode==='real'?'Real dependencies · Review model results; Health alone does not verify model availability':`Backend mode: ${health?.dependency_mode||'Unknown'} · Read-only`;
    $('#nav-count').textContent=memories.filter(m=>m.status==='active').length;
    document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
    $('#view').setAttribute('aria-busy',String(busy));
    $('#view').innerHTML=`<div class="page backend-page"><div class="backend-session-bar"><label>View or resume session <select id="backend-session" ${busy?'disabled':''}><option value="">Choose a session</option>${sessions.map(s=>`<option value="${s.session_id}" ${s.session_id===sid?'selected':''}>Session ${s.session_id} · ${s.turn_count} turns · ${s.ended_at?'Ended':'Open'}</option>`).join('')}</select></label><button class="button" data-b4="new" ${busy||!writable()?'disabled':''}>${create?'Retry original creation':'New session'}</button><button class="button" data-b4="end" ${busy||!writable()||!sid||(ended()&&!end)?'disabled':''}>${end?'Review and end again':'End session'}</button></div>${create?`<p class="backend-warning">Session creation is unconfirmed. request_id: ${esc(create.request_id)}. Any retry uses the original request.</p>`:''}${p?`<section class="backend-warning"><strong>This session has an unconfirmed request</strong><p>${esc(p.message)} · Original strategy ${esc(p.strategy)} · ${esc(p.request_id)}</p><p>Review history first. History has no request_id and cannot confirm the final state. A missing message does not prove it was never processed.</p>${meta?.error?`<p>${esc(explain(meta.error))}</p>`:''}<button class="button" data-b4="check" ${busy?'disabled':''}>Review history</button>${replayAllowed(meta?.error)&&(!meta?.dependency_mode||meta.dependency_mode===health?.dependency_mode)?`<button class="button" data-b4="retry" ${busy||!writable()?'disabled':''}>Retrieve original response</button>`:'<p>The error or changed dependency mode requires stopping retries. Ask a maintainer to review the original ID and body.</p>'}<details><summary>Original request body</summary><pre>${esc(JSON.stringify(p,null,2))}</pre></details></section>`:''}${BackendPresentation.pendingCenter(journal?.unresolved()||[],busy)}${page==='memory'?memoryView():BackendPresentation.chat({sid,messages,memories,history,busy,disabled:busy||!writable()||!sid||ended()||p,draft,ended:ended(),mobileTab,real:health?.dependency_mode==='real',writable:writable(),strategy:$('#backend-strategy').selectedOptions[0].textContent})}${page==='chat'?receiptView():''}${session?`<details class="backend-status"><summary>Session details · ${esc(session.started_at)}</summary>${fieldsView(session,['session_id','user_id','started_at','last_active_at','ended_at','turn_count'])}</details>`:''}${endView()}</div>`;
    $('#session-list').innerHTML=sessions.map(s=>`<div class="session-row" data-title="Session ${s.session_id}"><button class="session" data-b4-session="${s.session_id}"><span>Session ${s.session_id}</span><small>${s.turn_count} turns · ${s.ended_at?'Ended':'Open'}</small></button></div>`).join('')||'<p>No past sessions yet</p>';
    $('#session-search').dispatchEvent(new Event('input',{bubbles:true}));
    decorateOrbitUI({page,user:uid?`backend4:${encodeURIComponent(api.origin)}:${uid}`:'backend4:unconnected',hasRecommendation:messages.some(m=>m.role==='assistant'&&m.recommendations!==null),notify:report});
    const box=$('#messages');if(box)box.scrollTop=atBottom?box.scrollHeight:scrollTop;followBottom=false;
  }
  function memoryView(){
    const labels={active:'Active',all:'All',expired:'Expired',forgotten:'Forgotten',deleted:'Soft-deleted',long:'Long-term',short:'Short-term',event:'Event'},names={sentiment:'Sentiment',seen:'Seen',layer:'Layer',confidence:'Confidence'};
    const stats=[...['long','short','event'].map(layer=>[memories.filter(m=>m.layer===layer).length,labels[layer]+' memories']),[memories.filter(m=>m.status==='active').length,'Active memories']];
    return MovieUI.head('My Memory','You decide what is remembered, for how long, and when it is used.')+`<div class="statistics">${stats.map(([n,label])=>`<div class="stat"><span>${label}</span><strong>${String(n).padStart(2,'0')}</strong><small>Current filter</small></div>`).join('')}</div><p class="backend-capability-note">Edit the four supported fields or soft-delete a memory. Manual entry, text import, pause and restore are not available here.</p><div class="toolbar"><label>Memory status <select id="backend-memory-status">${['active','all','expired','forgotten','deleted'].map(s=>`<option value="${s}" ${memoryStatus===s?'selected':''}>${labels[s]}</option>`).join('')}</select></label></div>${mutation?`<details class="backend-status" id="backend-memory-change"><summary>Latest memory operation: ${mutation.change?'Change recorded':'Unchanged; no new log entry'}</summary>${mutation.change?fieldsView(mutation.change,['log_id','memory_id','session_id','op','before','after','reason','created_at']):'<p>change = null</p>'}</details>`:''}<div class="memory-grid">${memories.map(m=>`<article class="memory-card"><div class="card-top"><span class="tag">${labels[m.layer]} memory</span><span class="tag ${m.status==='active'?'':'gray'}">${labels[m.status]||esc(m.status)}</span></div><h3>${esc(m.movie_title||m.value||'Memory '+m.memory_id)}</h3><p>${esc(m.type)}</p><p>${Object.keys(names).map(k=>`${names[k]}: ${esc(m[k])}`).join(' · ')}</p><details><summary>Memory source and details</summary>${fieldsView(m,['memory_id','user_id','about','source_text','session_id','created_at','updated_at','last_used_at'])}</details><div class="card-actions">${m.status==='active'?`<button class="button" data-edit4="${m.memory_id}" ${busy||!writable()?'disabled':''}>Edit memory</button><button class="button" data-remove4="${m.memory_id}" ${busy||!writable()?'disabled':''}>Soft-delete</button>`:''}</div></article>`).join('')||'<div class="empty-state"><h3>No matching memories yet</h3><p>Adjust the filter or return to chat to share your preferences. Mock mode does not perform real extraction.</p></div>'}</div>`;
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
    if(!navigator.locks)throw new ApiError(0,'browser_lock_unavailable','This browser does not support cross-tab write protection. Use a current version of Edge or Chrome.');
    return navigator.locks.request(journal.prefix+'write',{ifAvailable:true},async lock=>{
      if(!lock)throw new ApiError(409,'user_busy','Another tab is writing for this user. Wait and review the history.');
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
    if(pending())throw new ApiError(409,'pending_chat','Ask the backend maintainer to review this unconfirmed request first. History cannot confirm its final state.');
    const original=sid; journal.set('end:'+original,{user_id:uid,session_id:original});
    const result=await api.end(uid,original);
    // A validated HTTP 200 EndResponse is the acknowledgement; no synthetic Log or timestamp.
    journal.set('ended:'+original,result);journal.clear('end:'+original);
    report(`Session ended; history retained. Memory changes:  ${result.changes.length} .`);
  }
  async function newSession(){
    requireWrite();let body=journal.get('create');
    if(!body){await endCurrent();body=journal.prepare('create',{user_id:uid});}
    const created=await api.create(body);
    journal.set('session',created.session_id);journal.complete('create',body,created);
    sid=created.session_id;session=created;messages=[];receipts=[];history.reset();followBottom=true;draft='';++epoch;await load();
  }
  async function send(retry=false){
    requireWrite();if(ended())throw new ApiError(409,'session_ended','Session ended');const key='chat:'+integer(sid,'session_id');let body=journal.get(key);
    if(!retry&&body)throw new ApiError(409,'pending_chat','An unconfirmed request exists. Keep the original ID.');
    if(retry&&(!replayAllowed(journal.get('chat-meta:'+sid)?.error)||(journal.get('chat-meta:'+sid)?.dependency_mode&&journal.get('chat-meta:'+sid).dependency_mode!==health.dependency_mode)))throw new ApiError(409,'replay_stopped','The original request needs backend review. Retries have stopped.');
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
    report(result.status==='partial_success'?'Partial success: reply, picks and execution states retained. The turn will not rerun automatically.':'Response received. See execution states in confirmed local receipts.');
    await load({list:false});
  }
  function retryDialog(){const p=pending();if(!p)return;showDialog(`<h2>Review and manually submit the original request</h2><p>History has no final request state. Only a completed request with the same fingerprint returns its stored response. Other states may need backend review. This POSTs the original request; it is not a read-only check.</p><pre>${esc(JSON.stringify(p,null,2))}</pre><button class="button" data-action="close">Cancel</button><button class="button primary" data-b4="confirm-retry">Submit original ID and body once</button>`);}
  function edit(mid){const m=memories.find(x=>x.memory_id===mid);if(!m)return;showDialog(`<h2>Edit memory</h2><form id="backend-edit" data-mid="${mid}">${Object.entries(enums).map(([k,values])=>`<label>${k}<select name="${k}">${values.map(v=>`<option ${m[k]===v?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}<label>confidence<input name="confidence" type="number" min="0" max="1" step="any" required value="${esc(m.confidence)}"></label><p>Only active memories can be edited. A specific film must stay in the event layer.</p><button class="button primary">Save</button></form>`);}
  $('#backend-user-form').onsubmit=e=>{e.preventDefault();try{const id=parseId($('#backend-user').value);localStorage.setItem(accountKey,id);location.reload();}catch(error){report(error);}};
  $('#backend-strategy').onchange=e=>{try{journal?.set('strategy',e.target.value);render();}catch(error){report(error);}};
  $('#backend-refresh').onclick=()=>task(()=>load({forceHealth:true}));
  $('#side-new').onclick=()=>task(()=>write(newSession));
  $('#backend-origin-form').onsubmit=e=>{e.preventDefault();try{localStorage.setItem('yingji:backend4:origin',MovieAPI.backendOrigin($('#backend-origin').value));location.reload();}catch(error){report(error);}};
  $('#about').onclick=()=>showDialog(`<h2>How it works</h2><p>One interface, separate data. Demo includes a collection, watchlist and rule-based recommendations. Backend4 connects to a separate service with No, All and Selective strategies per turn.</p><p>Mock does not extract real preferences. Real means dependencies are configured, not that model availability is verified. Review extracted results in My Memory.</p><p>After a timeout or disconnect, review history and export recovery details first. History is not a request-status endpoint. Do not clear pending requests or use a new ID automatically. Partial success retains completed results.</p><p>History starts with the latest 20 turns and can expand to 200. Export the full history for earlier turns. Cursor pagination is not available.</p><p>Backend4 does not support collection browsing, watchlists, manual memories, text import, pause/restore, task continuation or permanent session deletion.</p><button class="button primary" data-action="close">Got it</button>`);
  document.addEventListener('change',e=>{
    if(e.target.id==='backend-session')task(()=>selectSession(e.target.value));
    if(e.target.id==='backend-memory-status')task(async()=>{if(memoryStatuses.includes(e.target.value)||e.target.value==='all'){memoryStatus=e.target.value;await load({list:false});}});
  });
  document.addEventListener('input',e=>{if(e.target.id==='backend-message'){draft=e.target.value;try{journal?.set('draft:'+sid,draft);}catch{report('Draft could not be saved. Check browser storage; the request is saved before sending.');}}if(e.target.id==='session-search')document.querySelectorAll('#session-list .session-row').forEach(row=>{row.hidden=!row.dataset.title.includes(e.target.value);});});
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
    if(b.dataset.remove4){showDialog(`<h2>Soft-delete this memory?</h2><p>Messages, recommendations and logs will remain. Memory restore is not available in this mode.</p><button class="button danger" data-delete4="${parseId(b.dataset.remove4,'value')}">Soft-delete memory</button>`);return;}
    if(b.dataset.delete4){task(()=>write(async()=>{mutation=await api.remove(uid,parseId(b.dataset.delete4,'value'));$('#modal').close();await load({list:false});}));return;}
    const actions={new:()=>write(newSession),'new-composer':()=>write(newSession),end:()=>write(async()=>{await endCurrent();await load();}),check:()=>load({forceHealth:true}),retry:retryDialog,'confirm-retry':()=>write(async()=>{$('#modal').close();await send(true);}),more:async()=>{const box=$('#messages'),oldHeight=box.scrollHeight,oldTop=box.scrollTop;history.more();await load({list:false,historyOnly:true});$('#messages').scrollTop=$('#messages').scrollHeight-oldHeight+oldTop;},'export-pending':()=>download('yingji-pending-'+uid+'.json',journal.recovery()),'export-history':async()=>{const selected=sid,result=await api.messages(uid,selected);download('yingji-history-'+uid+'-'+selected+'.json',{origin:api.origin,user_id:uid,session_id:selected,...result});}};
    if(actions[b.dataset.b4])task(actions[b.dataset.b4]);
  });
  document.addEventListener('submit',e=>{
    if(e.target.id==='backend-chat'){e.preventDefault();draft=$('#backend-message').value;if(draft.trim())task(()=>write(()=>send()));}
    if(e.target.id==='backend-edit'){e.preventDefault();const form=e.target,mid=parseId(form.dataset.mid,'value'),fields=Object.fromEntries(new FormData(form));fields.confidence=Number(fields.confidence);task(()=>write(async()=>{mutation=await api.edit(uid,mid,fields,memories.find(m=>m.memory_id===mid));$('#modal').close();await load({list:false});}));}
  });
  window.addEventListener('storage',e=>{if(e.key?.startsWith(journal?.prefix)&&!busy){receipts=journal.get('results:'+sid,[]);render();}});
  render();task(load);if(!uid)report('Enter a positive integer backend4 user ID. Once connected, you can create a test session.');
})();
