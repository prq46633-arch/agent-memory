'use strict';
(function(root){
  const BACKEND4_ORIGIN=root.document?.documentElement.dataset.apiOrigin==='same-origin'
    ?root.location.origin:'http://127.0.0.1:8002';
  function backendOrigin(value){
    let url;try{url=new URL(value);}catch{}
    if(!url||url.protocol!=='http:'||!['127.0.0.1','localhost'].includes(url.hostname)||!url.port||url.origin!==value)
      throw new ApiError(400,'invalid_origin','Use a local HTTP backend address with a port, for example http://127.0.0.1:8002');
    return url.origin;
  }
  class ApiError extends Error {
    constructor(status,code,message){super(message);Object.assign(this,{name:'ApiError',status,code});}
  }
  function integer(value,name='ID') {
    if(!Number.isSafeInteger(value)||value<=0)throw new ApiError(400,'invalid_'+name,`${name} must be a positive integer`);
    return value;
  }
  // Only form/path text is parsed. JSON identity fields must already be numbers.
  function parseId(value,name='user_id') {
    if(typeof value!=='string'||!/^\d+$/.test(value))throw new ApiError(400,'invalid_'+name,`${name} must use ASCII decimal digits for a positive integer`);
    return integer(Number(value),name);
  }
  const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
  function keys(value,required,optional=[],code='invalid_request'){
    if(!object(value)||required.some(k=>!Object.hasOwn(value,k))||Object.keys(value).some(k=>![...required,...optional].includes(k)))
      throw new ApiError(400,code,'Request fields do not match the protocol');
  }
  const length=s=>Array.from(s).length;
  function text(value,name,max){
    if(typeof value!=='string'||!value.trim()||length(value)>max)throw new ApiError(400,'invalid_'+name,`${name} must be non-empty and contain at most ${max} Unicode characters`);
    return value;
  }
  async function request(url,method='GET',body,{fetcher=globalThis.fetch,timeout=20000,credentials}={}) {
    const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeout);
    try {
      const r=await fetcher(url,{method,signal:abort.signal,headers:{'Content-Type':'application/json'},...(credentials?{credentials}:{}),...(body===undefined?{}:{body:JSON.stringify(body)})});
      const raw=await r.text();let data;
      try{data=raw?JSON.parse(raw):null;}catch{throw new ApiError(r.status,'invalid_response','The service returned a non-JSON response. The write outcome is unconfirmed.');}
      if(!r.ok){const e=data?.error||data?.detail||data||{};throw new ApiError(r.status,e.code||data?.code||'http_error',e.message||data?.message||(typeof e==='string'?e:`HTTP ${r.status}`));}
      return data;
    } catch(e) {
      if(e instanceof ApiError)throw e;
      throw new ApiError(0,abort.signal.aborted?'timeout':'network_error',abort.signal.aborted?'Request timed out. The outcome is unconfirmed.':'Network or CORS connection interrupted. The outcome is unconfirmed.');
    } finally{clearTimeout(timer);}
  }
  const enums={sentiment:['like','dislike','want','neutral'],seen:['yes','no','unknown'],layer:['short','long','event']};
  const abouts=['self','partner','child','friend','family','other'],memoryStatuses=['active','expired','forgotten','deleted'];
  function validateChat(body){
    if(!object(body))throw new ApiError(400,'invalid_request','Chat request must be an object');
    const required=['user_id','session_id','request_id','strategy','message'];
    if(required.some(k=>!Object.hasOwn(body,k)))throw new ApiError(400,'missing_request_fields','Chat request is missing fields');
    keys(body,required,[],'unknown_request_fields');integer(body.user_id,'user_id');integer(body.session_id,'session_id');text(body.request_id,'request_id',128);text(body.message,'message',10000);
    if(!['no','all','selective'].includes(body.strategy))throw new ApiError(400,'invalid_strategy','Invalid strategy');
    return body;
  }
  function memoryFields(fields,memory){
    if(!object(fields)||!Object.keys(fields).length)throw new ApiError(400,'invalid_field','Change at least one field');
    for(const [key,value] of Object.entries(fields)){
      if(key==='confidence'){
        if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>1)throw new ApiError(400,'invalid_value','confidence must be between 0 and 1');
      }else if(!Object.hasOwn(enums,key))throw new ApiError(400,'invalid_field',`${key} is not one of the four editable fields`);
      else if(!enums[key].includes(value))throw new ApiError(400,'invalid_value',`${key} has an invalid value`);
    }
    if(memory?.type==='movie'&&fields.layer&&fields.layer!=='event')throw new ApiError(400,'invalid_value','A specific-film memory must stay in the event layer');
    if(memory?.status&&memory.status!=='active')throw new ApiError(409,'not_active','Only active memories can be edited');
    return fields;
  }
  function validResponse(ok,label){if(!ok)throw new ApiError(200,'invalid_response',`${label} response does not match the protocol; the write outcome is unconfirmed`);}
  function shape(v,names){return object(v)&&Object.keys(v).length===names.length&&names.every(k=>Object.hasOwn(v,k));}
  const positive=v=>Number.isSafeInteger(v)&&v>0,nullableText=v=>v===null||typeof v==='string';
  const ids=v=>Array.isArray(v)&&v.every(positive);
  const sessionKeys=['session_id','user_id','started_at','last_active_at','ended_at','turn_count'];
  const memoryKeys=['memory_id','user_id','about','layer','type','value','movie_id','movie_title','movie_year','seen','sentiment','confidence','status','source_text','session_id','created_at','updated_at','last_used_at'];
  const changeKeys=['memory_id','op','reason','before','after'];
  const logKeys=['log_id','memory_id','session_id','op','before','after','reason','created_at'];
  const cardKeys=['movie_id','title','year','genres','reason','used_memory_ids'];
  const historyKeys=['message_id','session_id','turn_id','role','text','created_at','strategy','snapshot_status','recommendations','status','recommendation_status','usage_feedback_status','write_status','failed_steps'];
  const chatKeys=['request_id','session_id','turn_id','strategy','status','reply','recommendations','used_memory_ids','recommendation_status','usage_feedback_status','write_status','failed_steps'];
  const isDiff=v=>v===null||object(v);
  function card(v,legacy=false){
    validResponse(object(v)&&positive(v.movie_id),'Recommendation card');
    if(legacy)validResponse(Object.keys(v).every(k=>cardKeys.includes(k))&&(!Object.hasOwn(v,'reason')||typeof v.reason==='string')&&(!Object.hasOwn(v,'used_memory_ids')||ids(v.used_memory_ids)),'Historical recommendation card');
    else validResponse(shape(v,cardKeys)&&typeof v.reason==='string'&&!!v.reason.trim()&&ids(v.used_memory_ids),'Recommendation card');
    if(Object.hasOwn(v,'title'))validResponse(typeof v.title==='string','Film title');
    if(Object.hasOwn(v,'year'))validResponse(v.year===null||Number.isInteger(v.year),'Film year');
    if(Object.hasOwn(v,'genres'))validResponse(Array.isArray(v.genres)&&v.genres.every(g=>typeof g==='string'),'Film genres');
    return v;
  }
  const response={
    health(v){validResponse(shape(v,['status','dependency_mode'])&&v.status==='ok'&&typeof v.dependency_mode==='string','Health');return v;},
    session(v){validResponse(shape(v,sessionKeys)&&positive(v.session_id)&&positive(v.user_id)&&typeof v.started_at==='string'&&typeof v.last_active_at==='string'&&nullableText(v.ended_at)&&Number.isSafeInteger(v.turn_count)&&v.turn_count>=0,'Session');return v;},
    sessions(v){validResponse(shape(v,['sessions'])&&Array.isArray(v.sessions),'Session list');v.sessions.forEach(response.session);return v;},
    end(v){validResponse(shape(v,['session_id','changes'])&&positive(v.session_id)&&Array.isArray(v.changes),'EndResponse');for(const c of v.changes)validResponse(shape(c,changeKeys)&&positive(c.memory_id)&&typeof c.op==='string'&&nullableText(c.reason)&&isDiff(c.before)&&isDiff(c.after),'Five-field session-end change');return v;},
    messages(v){
      validResponse(shape(v,['messages'])&&Array.isArray(v.messages),'Message history');
      for(const m of v.messages){
        validResponse(shape(m,historyKeys)&&positive(m.message_id)&&positive(m.session_id)&&positive(m.turn_id)&&['user','assistant'].includes(m.role)&&typeof m.text==='string'&&typeof m.created_at==='string'&&[null,'no','all','selective'].includes(m.strategy)&&['complete','legacy','missing','unsupported','invalid'].includes(m.snapshot_status),'HistoryMessage');
        validResponse(['status','recommendation_status','usage_feedback_status','write_status','failed_steps'].every(k=>m[k]===null),'Unknown history state');
        validResponse(m.recommendations===null||Array.isArray(m.recommendations),'History snapshot');
        if(m.recommendations)m.recommendations.forEach(c=>card(c,m.snapshot_status!=='complete'));
      }
      return v;
    },
    memory(v){
      validResponse(shape(v,memoryKeys)&&positive(v.memory_id)&&positive(v.user_id)&&abouts.includes(v.about)&&enums.layer.includes(v.layer)&&['genre','style','actor','director','movie','context','constraint','trait'].includes(v.type)&&typeof v.value==='string'&&(v.movie_id===null||positive(v.movie_id))&&nullableText(v.movie_title)&&(v.movie_year===null||Number.isInteger(v.movie_year))&&enums.seen.includes(v.seen)&&enums.sentiment.includes(v.sentiment)&&typeof v.confidence==='number'&&Number.isFinite(v.confidence)&&v.confidence>=0&&v.confidence<=1&&memoryStatuses.includes(v.status)&&nullableText(v.source_text)&&(v.session_id===null||positive(v.session_id))&&['created_at','updated_at','last_used_at'].every(k=>nullableText(v[k])),'Memory');return v;
    },
    memories(v){validResponse(shape(v,['memories'])&&Array.isArray(v.memories),'Memory list');v.memories.forEach(response.memory);return v;},
    mutation(v){
      validResponse(shape(v,['memory','change']),'MemoryMutation');response.memory(v.memory);
      const c=v.change;if(c!==null)validResponse(shape(c,logKeys)&&positive(c.log_id)&&positive(c.memory_id)&&(c.session_id===null||positive(c.session_id))&&typeof c.op==='string'&&isDiff(c.before)&&isDiff(c.after)&&nullableText(c.reason)&&nullableText(c.created_at),'Eight-field memory log');return v;
    },
    chat(v){
      validResponse(shape(v,chatKeys)&&typeof v.request_id==='string'&&positive(v.session_id)&&positive(v.turn_id)&&['no','all','selective'].includes(v.strategy)&&['success','partial_success','failed'].includes(v.status)&&nullableText(v.reply)&&Array.isArray(v.recommendations)&&ids(v.used_memory_ids)&&['not_started','failed','generated','saved'].includes(v.recommendation_status)&&['skipped','confirmed','unknown'].includes(v.usage_feedback_status)&&shape(v.write_status,['user_message','candidates','assistant_message','memory_usage'])&&Object.values(v.write_status).every(s=>['not_attempted','confirmed','unknown'].includes(s))&&Array.isArray(v.failed_steps)&&v.failed_steps.every(s=>shape(s,['step','code'])&&typeof s.step==='string'&&typeof s.code==='string'),'ChatResponse');
      v.recommendations.forEach(c=>card(c));return v;
    }
  };
  function feedbackModel(v){return object(v)&&v.version==='recommendation-feedback-v1'&&Number.isSafeInteger(v.revision)&&v.revision>=0&&Number.isSafeInteger(v.count)&&v.count>=0&&Array.isArray(v.subjects)&&v.subjects.length>0&&v.subjects.every(s=>abouts.includes(s))&&ids(v.accepted_ids)&&ids(v.rejected_ids)&&v.count===v.accepted_ids.length+v.rejected_ids.length&&object(v.genre_weights)&&Object.values(v.genre_weights).every(w=>Number.isFinite(w)&&Math.abs(w)<=.6);}
  class Backend4 {
    constructor(options={}){this.options={...options,credentials:'omit'};this.origin=(options.origin||BACKEND4_ORIGIN).replace(/\/$/,'');}
    call(path,method,body,check,options={}){return request(this.origin+'/api/v1'+path,method,body,{...this.options,...options}).then(check);}
    health(){return this.call('/health','GET',undefined,response.health);}
    feedbackCapabilities(){return this.call('/recommendation-feedback/capabilities','GET',undefined,v=>{validResponse(object(v)&&v.version==='recommendation-feedback-v1'&&v.minimum_genre_films===3&&v.reversible===true&&v.no_memory_reads_feedback===false,'Feedback capabilities');return v;});}
    feedback(uid,sid,subjects=['self'],last_n=200){
      integer(uid,'user_id');integer(sid,'session_id');
      const scope=s=>Array.isArray(s)&&s.length>0&&new Set(s).size===s.length&&s.every(x=>abouts.includes(x));
      validResponse(scope(subjects)&&Number.isSafeInteger(last_n)&&last_n>0&&last_n<=200,'Feedback query');
      return this.call(`/users/${uid}/recommendation-feedback?session_id=${sid}&last_n=${last_n}&subjects=${encodeURIComponent(subjects.join(','))}`,'GET',undefined,v=>{
        validResponse(object(v)&&v.version==='recommendation-feedback-v1'&&v.user_id===uid&&v.session_id===sid&&Array.isArray(v.items)&&feedbackModel(v.model),'Feedback list');
        validResponse(v.items.every(r=>object(r)&&positive(r.turn_id)&&positive(r.movie_id)&&scope(r.subjects)&&typeof r.legacy==='boolean'&&['none','accepted','not_interested'].includes(r.value)&&Number.isSafeInteger(r.version)&&r.version>=0),'Feedback items');return v;
      });
    }
    saveFeedback(uid,body){
      integer(uid,'user_id');keys(body,['request_id','session_id','turn_id','movie_id','action','version','subjects']);
      text(body.request_id,'request_id',128);['session_id','turn_id','movie_id'].forEach(k=>integer(body[k],k));
      validResponse(['accepted','not_interested','clear'].includes(body.action)&&Number.isSafeInteger(body.version)&&body.version>=0&&Array.isArray(body.subjects)&&body.subjects.length>0&&new Set(body.subjects).size===body.subjects.length&&body.subjects.every(s=>abouts.includes(s)),'Feedback body');
      return this.call(`/users/${uid}/recommendation-feedback`,'POST',body,v=>{
        validResponse(object(v)&&v.request_id===body.request_id&&v.user_id===uid&&v.session_id===body.session_id&&v.turn_id===body.turn_id&&v.movie_id===body.movie_id&&Array.isArray(v.subjects)&&[...v.subjects].sort().join(',')===[...body.subjects].sort().join(',')&&v.value===(body.action==='clear'?'none':body.action)&&Number.isSafeInteger(v.version)&&(v.version===body.version+1||v.version===body.version&&(body.version>0||body.action==='clear'))&&feedbackModel(v.model)&&[...v.model.subjects].sort().join(',')===[...body.subjects].sort().join(','),'Feedback receipt');return v;
      });
    }
    requestStatus(uid,sid,rid){
      integer(uid,'user_id');integer(sid,'session_id');text(rid,'request_id',128);
      return this.call(`/users/${uid}/requests/${encodeURIComponent(rid)}?session_id=${sid}`,'GET',undefined,v=>{
        validResponse(object(v)&&v.user_id===uid&&v.session_id===sid&&v.request_id===rid&&positive(v.turn_id)&&['in_progress','completed','failed_retryable','failed','needs_recovery'].includes(v.status)&&Array.isArray(v.stages)&&v.automatic_retry_allowed===false,'Request status');
        validResponse(v.stages.every(s=>object(s)&&typeof s.stage==='string'&&['running','confirmed','failed','skipped'].includes(s.status)),'Request stages');
        if(v.status==='completed'){response.chat(v.response);validResponse(v.response.request_id===rid&&v.response.session_id===sid&&v.response.turn_id===v.turn_id,'Completed request identity');}
        else validResponse(v.response===null,'Unconfirmed response');return v;
      });
    }
    memoryFacts(uid,sid){integer(uid,'user_id');integer(sid,'session_id');return this.call(`/users/${uid}/memory-facts?session_id=${sid}`,'GET',undefined,v=>{validResponse(object(v)&&v.user_id===uid&&v.session_id===sid&&Array.isArray(v.facts)&&v.facts.every(f=>positive(f.memory_id)&&typeof f.active_for_session==='boolean'&&typeof f.hard_negative==='boolean'&&typeof f.seen_exclusion==='boolean'),'Effective memory facts');return v;});}
    sessions(uid,options={}){integer(uid,'user_id');keys(options,[],['visibility']);const q=new URLSearchParams({user_id:uid});if(options.visibility!==undefined){if(!['visible','hidden','all'].includes(options.visibility))throw new ApiError(400,'invalid_value','Invalid session visibility');q.set('visibility',options.visibility);}return this.call(`/sessions?${q}`,'GET',undefined,v=>{response.sessions(v);validResponse(v.sessions.every(s=>s.user_id===uid),'Session ownership');return v;});}
    sessionLabels(uid){integer(uid,'user_id');return this.call(`/sessions/labels?user_id=${uid}`,'GET',undefined,v=>{validResponse(shape(v,['labels'])&&Array.isArray(v.labels),'Session labels');const ids=new Set();for(const row of v.labels){validResponse(shape(row,['session_id','preview'])&&positive(row.session_id)&&typeof row.preview==='string'&&length(row.preview)<=400&&!ids.has(row.session_id),'Session label');ids.add(row.session_id);}return v;});}
    visibility(uid,sid,hidden){integer(uid,'user_id');integer(sid,'session_id');if(typeof hidden!=='boolean')throw new ApiError(400,'invalid_value','hidden must be a boolean');return this.call(`/sessions/${sid}/${hidden?'hide':'restore'}`,'POST',{user_id:uid},v=>{validResponse(shape(v,['session_id','hidden'])&&v.session_id===sid&&v.hidden===hidden,'Session visibility');return v;});}
    session(uid,sid){integer(uid,'user_id');integer(sid,'session_id');return this.call(`/sessions/${sid}?user_id=${uid}`,'GET',undefined,v=>{response.session(v);validResponse(v.user_id===uid&&v.session_id===sid,'Session identity');return v;});}
    messages(uid,sid,options={}){
      integer(uid,'user_id');integer(sid,'session_id');keys(options,[],['last_n']);const q=new URLSearchParams({user_id:uid});if(options.last_n!==undefined)q.set('last_n',integer(options.last_n,'value'));
      return this.call(`/sessions/${sid}/messages?${q}`,'GET',undefined,v=>{response.messages(v);validResponse(v.messages.every(m=>m.session_id===sid),'Conversation history');return v;});
    }
    create(body){keys(body,['user_id','request_id']);integer(body.user_id,'user_id');text(body.request_id,'request_id',128);return this.call('/sessions','POST',body,v=>{response.session(v);validResponse(v.user_id===body.user_id,'Created session ownership');return v;});}
    end(uid,sid){integer(uid,'user_id');integer(sid,'session_id');return this.call(`/sessions/${sid}/end`,'POST',{user_id:uid},v=>{response.end(v);validResponse(v.session_id===sid,'Ended session identity');return v;});}
    chat(body){
      validateChat(body);
      return this.call('/chat','POST',body,v=>{response.chat(v);validResponse(v.request_id===body.request_id&&v.session_id===body.session_id&&v.strategy===body.strategy,'Chat identity');return v;},{timeout:this.options.chatTimeout??1800000});
    }
    memories(uid,filters={}){
      integer(uid,'user_id');keys(filters,[],['status','layer','about']);const q=new URLSearchParams();
      for(const [k,v] of Object.entries(filters)){if(!(k==='status'?[...memoryStatuses,'all']:k==='layer'?enums.layer:abouts).includes(v))throw new ApiError(400,'invalid_value','Invalid memory filter');q.set(k,v);}
      return this.call(`/users/${uid}/memories${q.size?'?'+q:''}`,'GET',undefined,v=>{response.memories(v);validResponse(v.memories.every(m=>m.user_id===uid),'Memory ownership');return v;});
    }
    memoryInputCapabilities(){return this.call('/memory-input/capabilities','GET',undefined,v=>{validResponse(shape(v,['version','manual','preview'])&&v.version==='manual-memory-input-v1'&&v.manual===true&&typeof v.preview==='boolean','Memory input capabilities');return v;});}
    previewMemories(uid,body){integer(uid,'user_id');keys(body,['text'],['session_id']);text(body.text,'message',10000);if(body.session_id!==undefined&&body.session_id!==null)integer(body.session_id,'session_id');return this.call(`/users/${uid}/memories/preview`,'POST',body,v=>{validResponse(shape(v,['source_text','candidates','warnings'])&&v.source_text===body.text&&Array.isArray(v.candidates)&&v.candidates.length<=20&&v.candidates.every(c=>object(c)&&c.intent==='assert'&&abouts.includes(c.about)&&enums.layer.includes(c.layer)&&typeof c.value==='string'&&typeof c.evidence==='string')&&Array.isArray(v.warnings)&&v.warnings.every(w=>typeof w==='string'),'Memory preview');return v;},{timeout:900000});}
    saveMemories(uid,body){integer(uid,'user_id');keys(body,['request_id','source_text','candidates'],['session_id']);text(body.request_id,'request_id',128);text(body.source_text,'message',10000);if(body.session_id!==undefined&&body.session_id!==null)integer(body.session_id,'session_id');validResponse(Array.isArray(body.candidates)&&body.candidates.length>=1&&body.candidates.length<=20,'Memory inputs');return this.call(`/users/${uid}/memories`,'POST',body,v=>{validResponse(shape(v,['request_id','memories','changes'])&&v.request_id===body.request_id&&Array.isArray(v.memories)&&Array.isArray(v.changes),'Saved memories');v.memories.forEach(m=>{response.memory(m);validResponse(m.user_id===uid,'Memory ownership');});return v;});}
    edit(uid,mid,fields,memory,reason='User edit'){
      integer(uid,'user_id');integer(mid,'value');if(typeof reason!=='string')throw new ApiError(400,'invalid_value','reason must be a string');
      return this.call(`/memories/${mid}`,'PATCH',{user_id:uid,fields:memoryFields(fields,memory),reason},v=>this.mutation(v,uid,mid));
    }
    remove(uid,mid,reason){
      integer(uid,'user_id');integer(mid,'value');const q=new URLSearchParams({user_id:uid});if(reason!==undefined){if(typeof reason!=='string')throw new ApiError(400,'invalid_value','reason must be a string');q.set('reason',reason);}
      return this.call(`/memories/${mid}?${q}`,'DELETE',undefined,v=>{this.mutation(v,uid,mid);validResponse(v.memory.status==='deleted','Soft-delete state');return v;});
    }
    mutation(v,uid,mid){response.mutation(v);validResponse(v.memory.user_id===uid&&v.memory.memory_id===mid&&(v.change===null||v.change.memory_id===mid),'Memory mutation identity');return v;}
  }
  class Journal {
    constructor(storage,uid,origin=BACKEND4_ORIGIN){
      this.storage=storage;origin=origin.replace(/\/$/,'');this.userId=integer(uid,'user_id');this.origin=origin;this.prefix=`yingji:backend4:${encodeURIComponent(origin)}:${this.userId}:`;
      // Previous frontend revision used a user-only prefix for the fixed 8000 origin.
      if(origin===BACKEND4_ORIGIN&&this.get('migration:v1')!==true){
        const old=`yingji:backend4:${uid}:`,legacy=Array.from({length:storage.length||0},(_,i)=>storage.key(i)).filter(k=>k?.startsWith(old));
        for(const k of legacy){const destination=this.prefix+k.slice(old.length);if(storage.getItem(destination)===null)storage.setItem(destination,storage.getItem(k));}
        this.set('migration:v1',true);
      }
    }
    get(key,fallback=null){const raw=this.storage.getItem(this.prefix+key);return raw===null?fallback:JSON.parse(raw);}
    set(key,value){this.storage.setItem(this.prefix+key,JSON.stringify(value));return value;}
    clear(key){this.storage.removeItem(this.prefix+key);}
    prepare(key,body){const existing=this.get(key);if(existing)return existing;return this.set(key,{...body,request_id:crypto.randomUUID()});}
    entries(){
      // The account prefix also holds raw appearance strings such as avatar="companion".
      // Decode only journal-owned records. Never reinterpret or remove other components' data.
      const fixed=new Set(['migration:v1','session','strategy','create','ack-index','memory-view','memory-activity','recommendation-form','memory-input','memory-input-draft','memory-input-result','feedback-input']);
      const owned=key=>fixed.has(key)||/^(?:draft|chat|chat-meta|end|ended|results|meta|result|rejected|archived-failure|failed-session):[\s\S]+$/.test(key);
      return Array.from({length:this.storage.length||0},(_,i)=>this.storage.key(i))
        .filter(key=>key?.startsWith(this.prefix)).map(key=>key.slice(this.prefix.length))
        .filter(owned).map(key=>[key,this.get(key)]);
    }
    unresolved(){return this.entries().filter(([k,v])=>v&&(k==='create'||k==='memory-input'||k==='feedback-input'||/^chat:\d+$/.test(k)||/^end:\d+$/.test(k))).map(([key,body])=>({key,body,meta:this.get(key.startsWith('chat:')?'chat-meta:'+key.slice(5):'meta:'+key)}));}
    archivedFailures(){return this.entries().filter(([key])=>key.startsWith('archived-failure:')).map(([,record])=>record).sort((a,b)=>String(a.archived_at).localeCompare(String(b.archived_at)));}
    archiveFailedChat(sid,expectedRequestId){
      integer(sid,'session_id');const key='chat:'+sid,metaKey='chat-meta:'+sid,body=this.get(key),meta=this.get(metaKey);
      if(!body||body.request_id!==expectedRequestId)throw new ApiError(409,'pending_changed','The pending request changed. Review its current details first.');
      validateChat(body);
      if(body.user_id!==this.userId||body.session_id!==sid)throw new ApiError(409,'pending_changed','The pending request belongs to another context.');
      if(!canArchiveFailure(meta?.error))throw new ApiError(409,'failure_unconfirmed','Only a backend-confirmed terminal failure can be archived. Keep unknown or processing requests for review.');
      const archiveKey='archived-failure:'+body.request_id,existing=this.get(archiveKey);
      if(existing&&JSON.stringify(existing.body)!==JSON.stringify(body))throw new ApiError(409,'pending_changed','The saved failure does not match this request.');
      const record=existing||{format:'yingji-failed-request-v1',origin:this.origin,body,meta,backend_status:'failed',confirmation_source:'backend_terminal_error',archived_at:new Date().toISOString()};
      // Persist both the full evidence and the old-session read-only marker before releasing the lock.
      // Storage failure must leave the original pending request in place.
      this.set(archiveKey,record);
      this.set('failed-session:'+sid,{request_id:body.request_id,archived_at:record.archived_at,error:record.meta.error});
      if(this.get(key)?.request_id!==expectedRequestId)throw new ApiError(409,'pending_changed','The pending request changed while saving its failure record.');
      this.clear(key);this.clear(metaKey);return record;
    }
    recovery(){return {format:'yingji-recovery-v1',origin:this.origin,exported_at:new Date().toISOString(),requests:this.unresolved(),archived_failures:this.archivedFailures()};}
    // Only acknowledged responses are evicted. Unknown requests and their original bodies are never pruned.
    prune(limit=80,perSession=20){
      const entries=this.entries(),results=new Map(entries.filter(([k])=>k.startsWith('result:')).map(([k,v])=>[k.slice(7),v]));
      let index=this.get('ack-index',[]).filter(id=>results.has(id));
      for(const id of results.keys())if(!index.includes(id))index.push(id);
      for(const [key,rows] of entries.filter(([k,v])=>/^results:\d+$/.test(k)&&Array.isArray(v))){
        const keep=rows.slice(-perSession);this.set(key,keep);
        for(const r of keep)if(!index.includes(r.request_id))index.push(r.request_id);
      }
      const keep=new Set(index.slice(-limit));
      for(const id of index)if(!keep.has(id))this.clear('result:'+id);
      for(const [key] of entries.filter(([k])=>/^results:\d+$/.test(k)))this.set(key,this.get(key,[]).filter(r=>keep.has(r.request_id)).slice(-perSession));
      this.set('ack-index',index.slice(-limit));
    }
    complete(key,body,result){
      this.prune(79);
      this.set('result:'+body.request_id,result);
      if(key.startsWith('chat:')){
        const resultKey='results:'+key.slice(5),rows=this.get(resultKey,[]).filter(r=>r.request_id!==body.request_id);
        this.set(resultKey,[...rows,result].slice(-20));
      }
      this.set('ack-index',[...this.get('ack-index',[]).filter(id=>id!==body.request_id),body.request_id]);
      const pending=this.get(key);if(pending?.request_id===body.request_id)this.clear(key);
    }
  }
  const stoppedCodes=new Set(['request_conflict','request_in_progress','request_failed','request_needs_recovery','stale_attempt','request_state_invalid','retry_disabled','turn_conflict','session_ended','response_too_large','registration_unknown','assistant_message_missing','invalid_stored_response','invalid_chat_result','chat_turn_error','chat_turn_failed','internal_error']);
  class DemoRequests {
    constructor(storage,user){if(!['demo','guest'].includes(user))throw new ApiError(400,'invalid_user_id','Invalid demo user');this.storage=storage;this.prefix='yingji:demo:'+user+':';}
    get(key,fallback=null){const raw=this.storage.getItem(this.prefix+key);return raw===null?fallback:JSON.parse(raw);}
    set(key,value){this.storage.setItem(this.prefix+key,JSON.stringify(value));return value;}
    clear(key){this.storage.removeItem(this.prefix+key);}
    prepare(sid,content){return this.get('pending:'+sid)||this.set('pending:'+sid,{session_id:sid,content,request_id:crypto.randomUUID()});}
    complete(sid,body,result){this.set('last-ack',{body,result});if(this.get('pending:'+sid)?.request_id===body.request_id){this.clear('pending:'+sid);this.clear('pending-meta:'+sid);}}
    recovery(){const keys=Array.from({length:this.storage.length||0},(_,i)=>this.storage.key(i)).filter(k=>k?.startsWith(this.prefix+'pending:'));return {format:'yingji-demo-recovery-v1',mode:'demo',requests:keys.map(k=>({body:JSON.parse(this.storage.getItem(k)),meta:this.get('pending-meta:'+k.slice((this.prefix+'pending:').length))}))};}
  }
  function replayAllowed(error){
    if(!error)return true;
    if(error.status===409)return error.code==='user_busy';
    return !stoppedCodes.has(error.code)&&![400,404,413,500].includes(error.status);
  }
  function canArchiveFailure(error){
    // Coordinator emits these 500 codes only after fail_turn acknowledges terminal failure.
    // A missing/uncertain acknowledgement is instead registration_unknown or request_needs_recovery.
    return !!error&&((error.status===500&&['chat_turn_failed','chat_turn_error','invalid_chat_result'].includes(error.code))||(error.status===409&&error.code==='request_failed'));
  }
  // Translate known server summaries for presentation; ApiError.message retains the original.
  function errorText(value){
    const messages={
      '请求参数不合法。':'Invalid request parameters.',
      '记录不存在。':'The record does not exist.',
      '接口不存在。':'The endpoint does not exist.',
      '请求方法不支持。':'This request method is not supported.',
      '当前状态不允许执行此请求。':'The current state does not allow this request.',
      '响应超过持久化上限。':'The response exceeds the persistence limit.',
      '服务暂时无法完成请求。':'The service cannot complete this request right now.',
      '状态尚未确认，请勿自动重新生成。':'The state is unconfirmed. Do not regenerate automatically.',
      '状态尚未确认，请勿自动重试。':'The state is unconfirmed. Do not retry automatically.',
      '会话不存在':'The session does not exist.',
      '记忆不存在':'The memory does not exist.',
      '不支持的记忆类别':'Unsupported memory category.',
      '时长应为 1–600 分钟':'Runtime must be between 1 and 600 minutes.',
      '记忆类别与关系不匹配':'The relation does not match the memory category.',
      '请选择演示库中的类型或电影':'Choose a genre or film from the demo collection.',
      '这类记忆需要指定电影':'This memory category requires a specific film.'
    };
    return Object.hasOwn(messages,value)?messages[value]:value;
  }
  function explain(e){
    const codes={
      request_conflict:'The original ID has a fingerprint conflict. Keep the request; do not overwrite it or use a new ID.',request_in_progress:'The request is still processing. Stop repeated POSTs; do not rerun it by polling.',
      request_needs_recovery:'The request needs backend maintainer review. There is no public recovery endpoint.',request_failed:'The original request failed and cannot be retried. Do not automatically use a new ID.',
      retry_disabled:'The backend forbids this retry. Stop submitting and contact its maintainer.',user_busy:'Another write is active for this user. Wait without submitting concurrently.',
      session_ended:'The session has ended and is read-only. Follow the end-and-create flow for a new session.',duplicate_memory:'An active memory already exists in the target layer. Keep the original and revise the edit.',not_active:'The memory is no longer active. Refresh to review it.',
      turn_conflict:'This turn conflicts. Stop rerunning it and request backend review.',stale_attempt:'The execution record is stale. Stop submitting and request backend review.',request_state_invalid:'The internal request state is invalid. Stop submitting and request backend review.',
      response_too_large:'The response exceeds the persistence limit. Request backend review; do not shorten the message or rerun under another ID.',
      registration_unknown:'Registration or write acknowledgement is unknown. Keep the original ID and full body for backend review.',
      invalid_stored_response:'The saved response is inconsistent. Request backend review without regenerating it.',invalid_chat_result:'The chat result is inconsistent. Request backend review without rerunning it.',
      assistant_message_missing:'The assistant message is missing. Request backend review.',chat_turn_error:'Chat execution failed. Do not resubmit automatically.',chat_turn_failed:'The chat could not be confirmed as saved. Do not resubmit automatically.',
      user_not_found:'No records exist for this user. Explicitly create a test session before reading again.'
    };
    const status={0:'History can help review messages but cannot confirm the final request state.',400:'Correct the input. No automatic retry.',404:'Refresh and check the resource and its owner.',409:'Review the actual error code; do not assume a duplicate succeeded.',413:'Ask the backend maintainer to check response persistence.',500:'Request backend review; a rollback cannot be assumed.',503:'The write outcome is unconfirmed. Do not regenerate automatically.'};
    return `HTTP ${e.status??'—'} · ${e.code||'client_error'} · ${errorText(e.message)} ${codes[e.code]||status[e.status]||''}`;
  }
  const api={BACKEND4_ORIGIN,backendOrigin,ApiError,integer,parseId,request,Backend4,Journal,DemoRequests,enums,memoryStatuses,memoryFields,validateChat,response,replayAllowed,canArchiveFailure,errorText,explain};
  if(typeof module!=='undefined')module.exports=api;else root.MovieAPI=api;
})(globalThis);
