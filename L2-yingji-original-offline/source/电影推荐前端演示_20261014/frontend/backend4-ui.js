'use strict';
// The production page connects only to the real backend. Legacy stores are retained.
(function(){
  const {Backend4,Journal,integer,parseId,enums,memoryStatuses,validateChat,replayAllowed,canArchiveFailure,explain,ApiError}=MovieAPI;
  const api=new Backend4({origin:MovieAPI.BACKEND4_ORIGIN}),history=new MovieHistory.HistoryWindow();
  const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const accountKey=`yingji:backend4:${encodeURIComponent(api.origin)}:user`;
  let sessionPreviews=new Map();
  let uid=null,journal,sid=null,session=null,sessions=[],messages=[],memories=[],receipts=[],page='chat',epoch=0,busy=false,draft='',health=null,memoryStatus='active',memoryLayer='all',memoryAbout='all',memorySearch='',memorySort='confidence',mutation=null,activityWarning='',memoryReadError='',mobileTab='chat',healthAt=0,followBottom=true;
  try{const saved=localStorage.getItem(accountKey);if(saved)uid=parseId(saved);}catch{}
  if(uid){journal=new Journal(localStorage,uid,api.origin);sid=journal.get('session');if(sid!==null)integer(sid,'session_id');draft=journal.get('draft:'+sid,'');journal.prune();}
  $('#side-new').insertAdjacentHTML('afterend','<button class="button backend-hidden-entry" data-b4="hidden-sessions">Hidden sessions</button>');
  document.querySelectorAll('[data-page="library"]').forEach(b=>{b.disabled=true;b.title='backend4 Not supported';});
  $('.subbar').insertAdjacentHTML('afterend',`<section class="backend-controls"><form id="backend-user-form"><label>User ID <input id="backend-user" inputmode="numeric" pattern="[0-9]+" required value="${uid||''}" aria-describedby="backend-notice"></label><button class="button">Connect user</button></form><label>Strategy <select id="backend-strategy"><option value="no">No Memory</option><option value="all">All Memory</option><option value="selective">Selective Memory</option></select></label><button class="button" id="backend-refresh">Refresh status</button><p id="backend-notice" role="status" tabindex="-1"></p></section>`);
  $('#backend-strategy').value=journal?.get('strategy','selective')||'selective';
  $('#backend-strategy').parentElement.insertAdjacentHTML('afterend','<button class="button" id="backend-strategy-help">Strategy guide</button>');
  $('#backend-strategy-help').onclick=()=>showDialog(BackendPresentation.strategyHelp());
  const desktopControls=matchMedia('(min-width: 901px)'),controls=$('.backend-controls'),userForm=$('#backend-user-form');
  const strategyControls=document.createElement('div');
  strategyControls.id='backend-strategy-controls';
  strategyControls.append($('#backend-strategy').parentElement,$('#backend-strategy-help'),$('#backend-refresh'));
  controls.insertBefore(strategyControls,$('#backend-notice'));
  const userDialog=document.createElement('dialog');
  userDialog.id='backend-user-dialog';
  userDialog.setAttribute('aria-labelledby','backend-user-title');
  userDialog.innerHTML='<button type="button" class="dialog-close" aria-label="Close dialog">✕</button><h2 id="backend-user-title">User connection</h2><div class="backend-user-fields"></div><p id="backend-user-error" class="backend-warning" role="alert" tabindex="-1" hidden></p><div class="dialog-actions"><button type="button" class="button" id="backend-user-avatar">Choose your chat avatar</button></div>';
  document.body.append(userDialog);
  userDialog.querySelector('.dialog-close').onclick=()=>userDialog.close();
  userDialog.addEventListener('close',()=>$('.orbit-avatar-trigger')?.focus({preventScroll:true}));
  $('#backend-user-avatar').onclick=()=>{userDialog.close();orbitAvatars.open();};
  function openUserConnection(){
    $('#backend-user-error').hidden=true;
    if(!userDialog.open)userDialog.showModal();
    $('#backend-user').focus();
  }
  function positionControls(){
    const sessionBar=$('.backend-session-bar'),intro=$('.chat-intro .page-head > div:first-child');
    if(desktopControls.matches){
      userDialog.querySelector('.backend-user-fields').append(userForm);
      ($('.conversation-top')||controls).append(strategyControls);
      if(sessionBar&&intro)intro.append(sessionBar);
    }else{
      if(userDialog.open)userDialog.close();
      controls.prepend(userForm);
      controls.insertBefore(strategyControls,$('#backend-notice'));
      if(sessionBar)$('.backend-workspace')?.after(sessionBar);
    }
  }
  desktopControls.addEventListener('change',positionControls);
  if(journal){
    const saved=journal.get('memory-view',{}),labels=BackendPresentation.labels;
    if(['all',...Object.keys(labels.status)].includes(saved.status))memoryStatus=saved.status;
    if(['all',...Object.keys(labels.layer)].includes(saved.layer))memoryLayer=saved.layer;
    if(['all',...Object.keys(labels.about)].includes(saved.about))memoryAbout=saved.about;
    if(['confidence','updated','subject'].includes(saved.sort))memorySort=saved.sort;
    if(typeof saved.search==='string')memorySearch=saved.search;
  }
  function sessionPreview(s){return sessionPreviews.get(s.session_id)||(s.session_id===sid?SessionLabels.preview(messages):'');}
  function sessionName(s){return s?SessionLabels.name(s,sessionPreview(s)):((AppI18n.language==='zh')?'当前对话':'Current conversation');}
  function sessionLabel(s){return SessionLabels.label(s,sessionPreview(s));}
  function filters(){return {status:memoryStatus,...(memoryLayer==='all'?{}:{layer:memoryLayer}),...(memoryAbout==='all'?{}:{about:memoryAbout})};}
  function saveMemoryView(){try{journal?.set('memory-view',{status:memoryStatus,layer:memoryLayer,about:memoryAbout,sort:memorySort,search:memorySearch});}catch{report('Memory filters could not be saved. They still apply until you reload.');}}
  function rememberOperation(result){
    try{journal.set('memory-activity',[...journal.get('memory-activity',[]),{observed_at:new Date().toISOString(),result}].slice(-60));}
    catch{activityWarning='The operation was confirmed, but its local receipt could not be saved. Review current memory values and browser storage.';}
  }
  function activityData(){
    const entries=journal?.entries()||[],index=journal?.get('ack-index',[])||[];
    // The shared index also retains Session acknowledgements from creation.
    // Only validated chat receipts have a request ID and execution write states.
    const chat=index.map(id=>journal.get('result:'+id)).filter(r=>typeof r?.request_id==='string'&&r.write_status);
    return {chat,mutations:journal?.get('memory-activity',[])||[],ends:entries.filter(([k])=>/^ended:\d+$/.test(k)).map(([,v])=>v),pending:journal?.unresolved()||[],archived:journal?.archivedFailures()||[],warning:activityWarning};
  }
  function requireUser(){if(!uid||!journal)throw new ApiError(400,'invalid_user_id','Connect a backend4 user first.');}
  function openActivity(){requireUser();showDialog(BackendPresentation.activity(activityData()));}
  async function inspectSession(){
    if(!uid||!sid)return;
    const token=epoch,selected=sid,result=await api.session(uid,sid);if(token!==epoch||selected!==sid)return;
    session=result;sessions=sessions.map(s=>s.session_id===selected?result:s);render();showDialog(BackendPresentation.sessionDetails(result));
  }
  async function openHiddenSessions(){
    requireUser();const token=epoch,owner=uid;
    const result=await api.sessions(owner,{visibility:'hidden'});
    if(token!==epoch||owner!==uid)return;
    showDialog(`<h2>Hidden sessions</h2><p>Hidden sessions stay saved with their messages and memories. Restore a session to show it in your history again.</p><div class="backend-hidden-list">${result.sessions.map(s=>`<article class="backend-hidden-row"><span><strong data-i18n-skip>${esc(sessionName(s))}</strong><small>${s.turn_count} turns · ${s.ended_at?'Ended':'Open'}</small></span><button class="button" data-restore-session4="${s.session_id}" aria-label="${esc(sessionName(s))}">Restore</button></article>`).join('')||'<p>No hidden sessions.</p>'}</div>`);
  }
  async function changeVisibility(selected,hidden){
    requireUser();
    if(hidden&&(journal.get('chat:'+selected)||journal.get('end:'+selected)))throw new ApiError(409,'pending_chat','Review this session’s pending request before hiding it.');
    await api.visibility(uid,selected,hidden);
    if(hidden&&sid===selected)await selectSession(null);
    else await load();
    if(!hidden)await openHiddenSessions();
    report(hidden?`Session ${selected} hidden. Messages and memories are retained. Restore it from Hidden sessions.`:`Session ${selected} restored to your history.`);
  }
  async function inspectMemory(mid){
    const token=epoch,selected=sid;
    let m=memories.find(m=>m.memory_id===mid);
    if(!m)m=(await api.memories(uid,{status:'all'})).memories.find(m=>m.memory_id===mid);
    if(token!==epoch||selected!==sid)return;
    if(!m)throw new ApiError(404,'memory_not_found','This memory is not available in the returned records. Historical references are retained.');
    let fact=null;
    if(selected){try{fact=(await api.memoryFacts(uid,selected)).facts.find(f=>f.memory_id===mid);}catch{}}
    if(token!==epoch||selected!==sid)return;
    const explanation=fact?`<section role="status">
      <h3>Effective memory status</h3>
      <p>${fact.active_for_session?'Active for this session':'Not active for this session'}</p>
      <p ${fact.hard_negative?'':'class="memory-mobile-only"'}>${fact.hard_negative?'Explicit exclusion remains active until corrected':'Preference strength follows the saved evidence'}</p>
      ${m.type==='movie'?`<p>${fact.seen_exclusion?'Viewing fact currently excludes this movie':'This fact does not currently exclude this movie'}</p>`:''}
      ${fact.evidence?`<p>Evidence: <span data-i18n-skip>${esc(fact.evidence.evidence)}</span></p>`:''}
      <p class="memory-mobile-only">Viewing events and memories keep their own history. Recommendations use their effective state after corrections.</p>
    </section>`:'<p class="memory-mobile-only">Effective status is unavailable. The stored source record is shown below.</p>';
    showDialog(explanation+BackendPresentation.memoryDetails(m,messages));
  }
  async function queryRequestStatus(){
    requireUser();const body=pending(),owner=uid,selected=sid,token=epoch;
    if(!body)throw new ApiError(400,'invalid_request','Select a session with an unconfirmed request.');
    const result=await api.requestStatus(owner,selected,body.request_id);
    if(token!==epoch||owner!==uid||selected!==sid||pending()?.request_id!==body.request_id)return;
    if(result.status==='completed'){
      if(result.response.strategy!==body.strategy)throw new ApiError(409,'request_conflict','The original strategy does not match the receipt.');
      journal.complete('chat:'+selected,body,result.response);journal.clear('chat-meta:'+selected);
      await load();report('Original response confirmed. No message was resent.');
    }else if(result.status==='failed'){
      journal.set('chat-meta:'+selected,{...journal.get('chat-meta:'+selected,{}),error:{status:409,code:'request_failed',message:'The backend confirmed the original request failed.'}});render();
    }
    const statusWords={completed:'Completed',in_progress:'Processing',failed:'Failed',failed_retryable:'Backend review required',needs_recovery:'Backend review required'};
    showDialog(`<h2>Original request status</h2><p role="status">${esc(statusWords[result.status])}</p><p>${result.status==='completed'?'The original response was retrieved without generating a new turn.':'The original request is retained. This query does not retry or cancel it.'}</p><ol>${result.stages.map(s=>`<li><span>${esc(s.stage)}</span> · <span>${esc(s.status)}</span>${s.duration_ms!==null?` · ${esc(s.duration_ms)} ms`:''}${s.error_code?` · ${esc(s.error_code)}`:''}</li>`).join('')}</ol>`);
  }
  function report(error,kind=''){
    const message=typeof error==='string'?error:explain(error);
    const notice=$('#backend-notice');
    notice.dataset.kind=kind;
    notice.textContent=message;
    if(typeof error!=='string'){
      if($('#modal').open){let box=$('#backend-modal-error');if(!box){box=document.createElement('p');box.id='backend-modal-error';box.className='backend-warning';box.setAttribute('role','alert');box.tabIndex=-1;$('#modal-content').prepend(box);}box.textContent=message;box.focus();}
      else $('#backend-notice').focus();
    }
  }
  function ended(){return !!session?.ended_at||!!journal?.get('ended:'+sid);}
  function pending(){return sid?journal?.get('chat:'+sid):null;}
  function archivedFailure(){return sid?journal?.get('failed-session:'+sid):null;}
  function reviewFailedRequest(){
    requireUser();const body=pending(),meta=journal.get('chat-meta:'+sid);
    if(!body||!canArchiveFailure(meta?.error))throw new ApiError(409,'failure_unconfirmed','This request still needs backend review. Unknown or processing requests cannot be archived.');
    showDialog(BackendPresentation.failedRequestReview(body,meta));
  }
  function recommendationBlocked(){return (journal?.unresolved().length||0)>0;}
  function openRecommendation(){
    requireWrite();
    if(recommendationBlocked())throw new ApiError(409,'pending_request','Review the original pending request before asking for new recommendations.');
    const saved=journal.get('recommendation-form',{});
    showDialog(BackendPresentation.recommendationForm({...saved,notes:draft||saved.notes||'',real:health.dependency_mode==='real',strategy:$('#backend-strategy').selectedOptions[0].textContent,newSession:!sid||ended()}));
    $('#recommend-genre').focus();
  }
  async function recommend(values,message){
    if(recommendationBlocked())throw new ApiError(409,'pending_request','Review the original pending request before asking for new recommendations.');
    journal.set('recommendation-form',values);
    if(!sid||ended())await newSession();
    draft=message;journal.set('draft:'+sid,draft);page='chat';mobileTab='recommend';
    $('#modal').close();
    await send();
    journal.clear('recommendation-form');
  }
  function writable(){return !!uid&&health?.dependency_mode==='real';}
  function requireWrite(){if(!writable())throw new ApiError(0,'mode_unconfirmed','Backend mode is unconfirmed. Refresh service status before writing.');}
  function showDialog(html){$('#modal-content').innerHTML=html;decorateOrbitDialog();if(!$('#modal').open)$('#modal').showModal();}
  let dialogTrigger=null;
  document.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(!button||button.disabled||$('#modal').open||$('#history').open)return;
    const name=['id','data-b4','data-edit4','data-remove4','data-memory-detail4','data-hide-session4','data-restore-session4','data-viewing','data-memory-input'].find(key=>button.hasAttribute(key));
    if(name)dialogTrigger={name,value:button.getAttribute(name),film:button.getAttribute('data-film')};
  },true);
  $('#modal').addEventListener('close',()=>requestAnimationFrame(()=>{
    if($('#modal').open||$('#history').open)return;
    const button=dialogTrigger&&Array.from(document.querySelectorAll('button')).find(b=>!b.disabled&&b.getAttribute(dialogTrigger.name)===dialogTrigger.value&&(!dialogTrigger.film||b.getAttribute('data-film')===dialogTrigger.film));
    (button||$('#backend-memory-search')||$('#backend-message'))?.focus();
  }));
  const fieldsView=BackendPresentation.fields,statusView=BackendPresentation.status,cards=BackendPresentation.cards,historyView=BackendPresentation.message;
  function endView(){const r=journal?.get('ended:'+sid);return r?`<details class="backend-status" id="backend-end-changes"><summary>Last session-end receipt · ${r.changes.length} memory changes</summary>${r.changes.map(c=>`<h3>Memory ${c.memory_id} · ${esc(c.op)}</h3><p>${esc(c.reason)}</p>${BackendPresentation.diff(c.before,c.after)}`).join('')||'<p>No new changes.</p>'}</details>`:'';}
  function render(){
    const previous=$('#messages'),scrollTop=previous?.scrollTop||0,atBottom=followBottom||!previous||previous.scrollHeight-previous.scrollTop-previous.clientHeight<80;
    const p=pending(),meta=journal?.get('chat-meta:'+sid),create=journal?.get('create'),end=journal?.get('end:'+sid),failed=archivedFailure();
    $('.subbar > span').hidden=health?.dependency_mode==='real';
    $('.subbar > span').textContent=health?.dependency_mode==='real'?'':'Real service unavailable · Read-only';
    $('#nav-count').textContent=memories.filter(m=>m.status==='active').length;
    document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));
    $('#view').setAttribute('aria-busy',String(busy));
    $('#view').innerHTML=`<div class="page backend-page">${BackendPresentation.workspace({health,uid,sid,sessionTitle:sessionName(session),pendingCount:journal?.unresolved().length||0,busy})}<div class="backend-session-bar"><label>View or resume session <select id="backend-session" ${busy?'disabled':''}><option value="">Choose a session</option>${sessions.map(s=>`<option data-i18n-skip value="${s.session_id}" ${s.session_id===sid?'selected':''}>${esc(sessionLabel(s))}</option>`).join('')}</select></label><button class="button" data-b4="new" ${busy||!writable()?'disabled':''}>${create?'Retry original creation':'New session'}</button><button class="button" data-b4="end" ${busy||!writable()||!sid||(ended()&&!end)?'disabled':''}>${end?'Review and end again':'End session'}</button></div>${create?`<p class="backend-warning">Session creation is unconfirmed. request_id: ${esc(create.request_id)}. Any retry uses the original request.</p>`:''}${p?`<section class="backend-warning ${canArchiveFailure(meta?.error)?'backend-recovery-warning':''}"><strong>${canArchiveFailure(meta?.error)?'This request failed · Review to continue':'This session has an unconfirmed request'}</strong><p><span data-i18n-skip>${esc(p.message)}</span> · Original strategy ${esc(p.strategy)} · ${esc(p.request_id)}</p><p>${canArchiveFailure(meta?.error)?'The backend confirmed this request failed. Review its saved data, archive the failure, and start a new session for this same user.':'Review history first. History has no request_id and cannot confirm the final state. A missing message does not prove it was never processed.'}</p>${meta?.error?`<p>${esc(explain(meta.error))}</p>`:''}${canArchiveFailure(meta?.error)?`<button class="button primary" data-b4="review-failed" ${busy?'disabled':''}>Review failed request</button>`:''}<button class="button" data-b4="request-status" ${busy?'disabled':''}>Query request status</button><button class="button" data-b4="check" ${busy?'disabled':''}>Review history</button>${replayAllowed(meta?.error)&&(!meta?.dependency_mode||meta.dependency_mode===health?.dependency_mode)?`<button class="button" data-b4="retry" ${busy||!writable()?'disabled':''}>Retrieve original response</button>`:canArchiveFailure(meta?.error)?'<p>The failed message will not be retried. Review it to start a new session with this same user.</p>':'<p>The error or changed dependency mode requires stopping retries. Ask a maintainer to review the original ID and body.</p>'}<details><summary>Original request body</summary><pre>${esc(JSON.stringify(p,null,2))}</pre></details></section>`:''}${BackendPresentation.pendingCenter(journal?.unresolved()||[],busy)}${page==='watch'?viewing.render():page==='memory'?memoryView():BackendPresentation.chat({sid,sessionTitle:sessionName(session),messages,memories,history,busy,disabled:busy||!writable()||!sid||ended()||p||failed,draft,ended:ended(),failedArchived:!!failed,pendingRequest:p,pendingError:meta?.error,mobileTab,real:health?.dependency_mode==='real',writable:writable(),recommendDisabled:busy||!writable()||recommendationBlocked(),recommendBlocked:recommendationBlocked(),strategy:$('#backend-strategy').selectedOptions[0].textContent,strategyKey:$('#backend-strategy').value})}${endView()}</div>`;
    $('#session-list').innerHTML=sessions.map(s=>`<div class="session-row" data-title="${esc(sessionLabel(s))}"><button class="session" data-b4-session="${s.session_id}" ${busy?'disabled':''}><span data-i18n-skip>${esc(SessionLabels.topic(sessionPreview(s),{turns:s.turn_count}))}</span><small data-i18n-skip>${esc(SessionLabels.when(s.started_at))} · ${s.turn_count}${AppI18n.language==='zh'?'轮':' turns'}${s.ended_at?(AppI18n.language==='zh'?' · 已结束':' · Ended'):''}</small></button><button class="button backend-hide-session" data-hide-session4="${s.session_id}" aria-label="${esc(sessionName(s))}" title="Hide from history; keep messages and memories" ${busy||!writable()||journal?.get('chat:'+s.session_id)||journal?.get('end:'+s.session_id)?'disabled':''}>Hide</button></div>`).join('')||'<p>No visible sessions.</p>';
    $('.backend-hidden-entry').disabled=busy||!uid;
    $('#session-search').dispatchEvent(new Event('input',{bubbles:true}));
    decorateOrbitUI({page,user:uid?`backend4:${encodeURIComponent(api.origin)}:${uid}`:'backend4:unconnected',hasRecommendation:messages.some(m=>m.role==='assistant'&&m.recommendations!==null),notify:report,connectUser:openUserConnection});
    positionControls();
    viewing.decorateCards();
    feedback.decorate();
    const box=$('#messages');if(box)box.scrollTop=atBottom?box.scrollHeight:scrollTop;followBottom=false;
  }
  function memoryView(){return BackendPresentation.memoryPanel({memories,memoryStatus,memoryLayer,memoryAbout,memorySearch,memorySort,mutation,memoryReadError,busy,writable:writable()});}
  // Cache health for 30s; a chat refresh reads only history and memories.
  async function load({forceHealth=false,list=true,historyOnly=false,memoriesOnly=false}={}){
    const token=++epoch,selected=sid,jobs=[],names=[];
    const add=(name,promise)=>{names.push(name);jobs.push(promise);};
    if(forceHealth||!health||Date.now()-healthAt>30000){
      try{
        const checked=await api.health();if(token!==epoch||selected!==sid)return;
        if(checked.dependency_mode!=='real')throw new ApiError(503,'real_backend_required','The real movie service is not ready. Start the real backend, then refresh status.');
        health=checked;healthAt=Date.now();
      }catch(error){if(token!==epoch||selected!==sid)return;health=null;healthAt=0;throw error;}
    }
    if(uid){
      if(list&&!historyOnly&&!memoriesOnly){add('sessions',api.sessions(uid));add('labels',api.sessionLabels(uid).catch(error=>{if(error.status===404)return {labels:[]};throw error;}));}
      if(!historyOnly)add('memories',api.memories(uid,filters()));
      if(!historyOnly&&!memoriesOnly)add('viewing',viewing.load());
      if(selected&&!memoriesOnly)add('messages',api.messages(uid,selected,{last_n:history.limit}));
      if(selected&&!memoriesOnly&&!list)add('currentSession',api.session(uid,selected));
      if(selected&&!memoriesOnly)add('feedback',feedback.load());
    }
    const results=await Promise.allSettled(jobs);if(token!==epoch||selected!==sid)return;
    const errors=[];let firstSession=false,listLoaded=false;
    results.forEach((r,i)=>{
      const name=names[i];if(r.status==='rejected'){
        if(!selected&&r.reason.status===404&&r.reason.code==='user_not_found'&&['sessions','memories'].includes(name)){
          firstSession=true;if(name==='sessions')sessions=[];else{memories=[];memoryReadError='';}return;
        }
        errors.push(r.reason);if(name==='health'){health=null;healthAt=0;}if(name==='memories')memoryReadError=explain(r.reason);return;
      }
      if(name==='health'){health=r.value;healthAt=Date.now();}
      if(name==='sessions'){listLoaded=true;sessions=r.value.sessions;session=sessions.find(s=>s.session_id===selected)||null;}
      if(name==='labels')sessionPreviews=new Map(r.value.labels.map(row=>[row.session_id,row.preview]));
      if(name==='currentSession'){session=r.value;sessions=sessions.map(s=>s.session_id===selected?r.value:s);}
      if(name==='memories'){memories=r.value.memories;memoryReadError='';}
      if(name==='messages')messages=history.accept(r.value.messages);
    });
    if(listLoaded&&selected&&!session&&!journal.get('chat:'+selected)&&!journal.get('end:'+selected)){
      sid=null;journal.set('session',null);messages=[];draft='';history.reset();++epoch;
    }
    if(!sid){session=null;messages=[];}
    receipts=journal?.get('results:'+sid,[])||[];
    render();if(errors.length)report([...new Set(errors.map(explain))].join('\n'));
    else if(firstSession)report('Ready for your first picks. Choose Recommend films to start a session and get movie suggestions.','first-session');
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
    if($('#modal').open)$('#modal').close();
    sid=value?parseId(String(value),'session_id'):null;journal.set('session',sid);session=sessions.find(s=>s.session_id===sid)||null;messages=[];receipts=[];history.reset();followBottom=true;draft=journal.get('draft:'+sid,'');++epoch;$('#history').close();page='chat';await load();
  }
  function download(name,value){const blob=new Blob([JSON.stringify(value,null,2)],{type:'application/json;charset=utf-8'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  async function task(fn){if(busy)return;busy=true;try{render();await fn();}catch(e){report(e);}finally{busy=false;render();}}
  async function endCurrent(){
    if(!sid||(ended()&&!journal.get('end:'+sid)))return;
    if(pending())throw new ApiError(409,'pending_chat','Ask the backend maintainer to review this unconfirmed request first. History cannot confirm its final state.');
    const original=sid; journal.set('end:'+original,{user_id:uid,session_id:original});
    const result=await api.end(uid,original);
    // A validated HTTP 200 EndResponse is the acknowledgement; no synthetic Log or timestamp.
    journal.set('ended:'+original,result);journal.clear('end:'+original);
    report(`Session ended; history retained. Memory changes:  ${result.changes.length} .`);
  }
  async function newSession({endPrevious=true}={}){
    requireWrite();let body=journal.get('create');
    if(endPrevious&&!body&&pending()&&canArchiveFailure(journal.get('chat-meta:'+sid)?.error)){reviewFailedRequest();return;}
    if(!body){if(endPrevious)await endCurrent();body=journal.prepare('create',{user_id:uid});}
    const created=await api.create(body);
    journal.set('session',created.session_id);journal.complete('create',body,created);
    sid=created.session_id;session=created;messages=[];receipts=[];history.reset();followBottom=true;draft='';++epoch;await load();
    return session?.session_id===created.session_id?session:created;
  }
  async function send(retry=false){
    if(archivedFailure())throw new ApiError(409,'archived_failure','Start a new session after archiving a failed request. The failed message will not be resent.');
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
    report(result.status==='partial_success'?'Partial success: reply, picks and execution states retained. The turn will not rerun automatically.':'Response received.');
    await load({list:false});
  }
  function retryDialog(){const p=pending();if(!p)return;showDialog(`<h2>Review and manually submit the original request</h2><p>History has no final request state. Only a completed request with the same fingerprint returns its stored response. Other states may need backend review. This POSTs the original request; it is not a read-only check.</p><pre>${esc(JSON.stringify(p,null,2))}</pre><button class="button" data-action="close">Cancel</button><button class="button primary" data-b4="confirm-retry">Submit original ID and body once</button>`);}
  function edit(mid){
    const m=memories.find(x=>x.memory_id===mid);if(!m)return;
    const names={sentiment:'Sentiment',seen:'Seen',layer:'Layer'};
    showDialog(`<h2>Edit memory #${mid}</h2><p class="memory-edit-value" data-i18n-skip>${esc(m.movie_title||m.value)}</p><form id="backend-edit" data-mid="${mid}">${Object.entries(enums).map(([k,values])=>`<label for="backend-edit-${k}">${names[k]}<select id="backend-edit-${k}" name="${k}">${values.map(v=>`<option ${m[k]===v?'selected':''}>${v}</option>`).join('')}</select></label>`).join('')}<label for="backend-edit-confidence">Confidence<input id="backend-edit-confidence" name="confidence" type="number" min="0" max="1" step="any" required aria-describedby="backend-confidence-hint" value="${esc(m.confidence)}"></label><small id="backend-confidence-hint">Enter a number from 0 to 1.</small><label for="backend-edit-reason">Reason (optional)<textarea id="backend-edit-reason" name="reason" rows="2" placeholder="Explain this correction"></textarea></label><p class="memory-mobile-only">Only active memories can be edited. A specific film must stay in the event layer.</p><div class="dialog-actions backend-form-actions"><button class="button primary">Save</button></div></form>`);
  }
  function removeDialog(mid){
    showDialog(`<h2><span class="memory-mobile-only">Soft-delete memory #${mid}?</span><span class="memory-desktop-only">Soft-delete memory #${mid}</span></h2><p class="memory-mobile-only">Messages, recommendations and logs will remain. Memory restore is not available in this mode.</p><form id="backend-delete" data-mid="${mid}"><label for="backend-delete-reason">Reason (optional)<textarea id="backend-delete-reason" name="reason" rows="2" placeholder="Why are you removing this memory?"></textarea></label><div class="dialog-actions"><button class="button" type="button" data-action="close">Cancel</button><button class="button danger" type="submit" data-delete4="${mid}">Soft-delete memory</button></div></form>`);
  }
  $('#backend-user-form').onsubmit=e=>{e.preventDefault();try{const id=parseId($('#backend-user').value);localStorage.setItem(accountKey,id);location.reload();}catch(error){if(userDialog.open){const box=$('#backend-user-error');box.hidden=false;box.textContent=explain(error);box.focus();}else report(error);}};
  $('#backend-strategy').onchange=e=>{try{journal?.set('strategy',e.target.value);render();}catch(error){report(error);}};
  $('#backend-refresh').onclick=()=>task(()=>load({forceHealth:true}));
  $('#side-new').onclick=()=>task(()=>write(async()=>{await newSession();$('#history').close();}));
  $('#about').onclick=()=>showDialog(`<h2>How it works</h2><p>This app connects directly to the real movie service. Choose No Memory, All Memory or Selective Memory for each turn.</p><p>Your conversations, saved preferences and viewing records belong to the selected user. Review extracted preferences in My Memory.</p><p>After a timeout or disconnect, query the original request status. A confirmed completed response can be retrieved without resending. Keep pending requests until the backend confirms their state. Partial success retains completed results.</p><p>History starts with the latest 20 turns and can expand to 200. Export the full history for earlier turns. Cursor pagination is not available.</p><p>Personal viewing supports catalog search, wanted films, viewing dates, rewatches and opinions on updated services. Manual memory entry and text preview/save are available in My Memory. Pause/restore, task continuation and permanent session deletion remain unavailable.</p><button class="button primary" data-action="close">Got it</button>`);
  document.addEventListener('change',e=>{
    if(e.target.id==='backend-session')task(()=>selectSession(e.target.value));
    if(['backend-memory-status','backend-memory-layer','backend-memory-about'].includes(e.target.id)){if(e.target.id==='backend-memory-status')memoryStatus=e.target.value;if(e.target.id==='backend-memory-layer')memoryLayer=e.target.value;if(e.target.id==='backend-memory-about')memoryAbout=e.target.value;memories=[];saveMemoryView();task(()=>load({list:false,memoriesOnly:true}));}if(e.target.id==='backend-memory-sort'){memorySort=e.target.value;saveMemoryView();render();}
  });
  document.addEventListener('input',e=>{if(e.target.id==='backend-memory-search'){const start=e.target.selectionStart,end=e.target.selectionEnd;memorySearch=e.target.value;saveMemoryView();render();$('#backend-memory-search').focus();$('#backend-memory-search').setSelectionRange(start,end);return;}if(e.target.id==='backend-message'){draft=e.target.value;try{journal?.set('draft:'+sid,draft);}catch{report('Draft could not be saved. Check browser storage; the request is saved before sending.');}}if(e.target.id==='session-search')document.querySelectorAll('#session-list .session-row').forEach(row=>{row.hidden=!row.dataset.title.toLocaleLowerCase().includes(e.target.value.toLocaleLowerCase());});});
  document.addEventListener('keydown',e=>{if(e.target.id==='backend-message'&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();draft=e.target.value;if(draft.trim())task(()=>write(()=>send()));}});
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b||b.disabled)return;
    if(b.dataset.action==='history'){$('#history').showModal();return;}
    if(b.dataset.action==='close-history'){$('#history').close();return;}
    if(b.dataset.action==='close'){$('#modal').close();return;}
    if(b.dataset.page&&['chat','memory','watch'].includes(b.dataset.page)){if($('#modal').open)$('#modal').close();page=b.dataset.page;render();return;}
    if(busy)return;
    if(viewing.click(b))return;
    if(feedback.click(b))return;
    if(memoryInput.click(b))return;
    if(b.dataset.mobile){mobileTab=b.dataset.mobile;render();return;}
    if(b.dataset.prompt){draft=b.dataset.prompt;journal?.set('draft:'+sid,draft);render();$('#backend-message').focus();return;}
    if(b.dataset.b4Session||b.dataset.pendingSession){task(()=>selectSession(b.dataset.b4Session||b.dataset.pendingSession));return;}
    if(b.dataset.hideSession4){task(()=>write(()=>changeVisibility(parseId(b.dataset.hideSession4,'session_id'),true)));return;}
    if(b.dataset.restoreSession4){task(()=>write(()=>changeVisibility(parseId(b.dataset.restoreSession4,'session_id'),false)));return;}
    if(b.dataset.reviewFailed){task(async()=>{await selectSession(parseId(b.dataset.reviewFailed,'session_id'));reviewFailedRequest();});return;}
    if(b.dataset.strategy4){$('#backend-strategy').value=b.dataset.strategy4;$('#backend-strategy').dispatchEvent(new Event('change'));$('#modal').close();return;}
    if(b.dataset.memoryDetail4){task(()=>inspectMemory(parseId(b.dataset.memoryDetail4,'value')));return;}
    if(b.dataset.edit4){edit(parseId(b.dataset.edit4,'value'));return;}
    if(b.dataset.remove4){removeDialog(parseId(b.dataset.remove4,'value'));return;}
    if(b.dataset.b4==='recommend'){try{openRecommendation();}catch(error){report(error);}return;}
    const actions={
      'manual-memory':()=>memoryInput.open('manual'),
      'hide-session':()=>write(()=>changeVisibility(sid,true)),
      'hidden-sessions':openHiddenSessions,
      'inspect-session':inspectSession,activity:openActivity,capabilities:()=>showDialog(BackendPresentation.capabilities()),lifecycle:()=>showDialog(BackendPresentation.lifecycle()),'strategy-help':()=>showDialog(BackendPresentation.strategyHelp()),
      'review-failed':reviewFailedRequest,
      'request-status':queryRequestStatus,
      sessions:()=>{$('#modal').close();$('#history').showModal();},memories:()=>{$('#modal').close();page='memory';render();},
      'refresh-memories':()=>load({list:false,memoriesOnly:true}),
      'reset-filters':async()=>{memoryStatus='active';memoryLayer='all';memoryAbout='all';memorySearch='';memorySort='confidence';memories=[];saveMemoryView();await load({list:false,memoriesOnly:true});},
      'export-memories':()=>{requireUser();return download('yingji-memories-'+uid+'.json',{format:'yingji-memory-snapshot-v1',origin:api.origin,user_id:uid,exported_at:new Date().toISOString(),filters:filters(),search:memorySearch,sort:memorySort,memories:BackendPresentation.filteredMemories(memories,memorySearch,memorySort)});},
      'export-activity':()=>{requireUser();return download('yingji-activity-'+uid+'.json',{format:'yingji-local-activity-v1',origin:api.origin,user_id:uid,exported_at:new Date().toISOString(),...activityData()});},
      new:()=>write(newSession),'new-composer':()=>write(newSession),end:()=>write(async()=>{await endCurrent();await load();}),check:()=>load({forceHealth:true}),retry:retryDialog,'confirm-retry':()=>write(async()=>{$('#modal').close();await send(true);}),more:async()=>{const box=$('#messages'),oldHeight=box.scrollHeight,oldTop=box.scrollTop;history.more();await load({list:false,historyOnly:true});$('#messages').scrollTop=$('#messages').scrollHeight-oldHeight+oldTop;},'export-pending':()=>{requireUser();return download('yingji-pending-'+uid+'.json',journal.recovery());},'export-history':async()=>{const selected=sid,result=await api.messages(uid,selected);download('yingji-history-'+uid+'-'+selected+'.json',{origin:api.origin,user_id:uid,session_id:selected,...result});}};
    if(actions[b.dataset.b4])task(actions[b.dataset.b4]);
  });
  document.addEventListener('change',e=>{viewing.change(e);feedback.change(e);});
  document.addEventListener('submit',e=>{
    if(viewing.submit(e))return;
    if(memoryInput.submit(e))return;
    if(e.target.id==='backend-archive-failure'){
      e.preventDefault();if(busy)return;
      const form=e.target,selected=parseId(form.dataset.sid,'session_id'),requestId=form.dataset.requestId;
      task(()=>write(async()=>{
        if(selected!==sid)throw new ApiError(409,'pending_changed','The selected session changed. Review the failure again.');
        journal.archiveFailedChat(selected,requestId);
        $('#modal').close();await newSession();
        report('The failed request is archived. A new session is ready for this same user; the old message was not resent.');
      }));
    }
    if(e.target.id==='backend-recommend'){
      e.preventDefault();if(busy)return;
      const values=Object.fromEntries(new FormData(e.target));
      let message;try{message=BackendPresentation.recommendationPrompt(values);}catch(error){report(new ApiError(400,'invalid_value',error.message));return;}
      task(()=>write(()=>recommend(values,message)));
    }
    if(e.target.id==='backend-chat'){e.preventDefault();draft=$('#backend-message').value;if(draft.trim())task(()=>write(()=>send()));}
    if(e.target.id==='backend-edit'){e.preventDefault();const form=e.target,mid=parseId(form.dataset.mid,'value'),values=Object.fromEntries(new FormData(form)),{reason,...fields}=values;fields.confidence=Number(fields.confidence);task(()=>write(async()=>{mutation=await api.edit(uid,mid,fields,memories.find(m=>m.memory_id===mid),reason||'User edit');rememberOperation(mutation);$('#modal').close();await load({list:false});}));}
    if(e.target.id==='backend-delete'){e.preventDefault();const form=e.target,mid=parseId(form.dataset.mid,'value'),reason=new FormData(form).get('reason');task(()=>write(async()=>{mutation=await api.remove(uid,mid,reason||'User soft-delete');rememberOperation(mutation);$('#modal').close();await load({list:false});}));}
  });
  window.addEventListener('storage',e=>{if(e.key?.startsWith(journal?.prefix)&&!busy){receipts=journal.get('results:'+sid,[]);render();}});
  const viewing=PersonalViewing.create({api,context:()=>({uid,busy,epoch}),refresh:render,dialog:showDialog,task,write,report});
  const feedback=RecommendationFeedback.create({api,context:()=>({uid,sid,busy,epoch,journal,limit:history.limit,writable:writable()}),refresh:render,task,write,report});
  const memoryInput=MemoryInputUI.create({api,context:()=>({uid,sid,journal,busy,epoch}),sessionName,listSessions:async()=>(await api.sessions(uid)).sessions,createSession:()=>newSession({endPrevious:false}),dialog:showDialog,task,write,report,onSaved:async()=>{page='memory';memoryStatus='active';memoryLayer='all';memoryAbout='all';memorySearch='';saveMemoryView();await load({list:false,memoriesOnly:true});}});
  window.addEventListener('ui-language-change',()=>render());
  render();task(load);if(!uid)report('Enter a positive integer backend4 user ID. Once connected, you can create a test session.');
})();
