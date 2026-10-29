'use strict';
(function(root){
  const BACKEND4_ORIGIN='http://127.0.0.1:8000';
  function backendOrigin(value){
    let url;try{url=new URL(value);}catch{}
    if(!url||url.protocol!=='http:'||!['127.0.0.1','localhost'].includes(url.hostname)||!url.port||url.origin!==value)
      throw new ApiError(400,'invalid_origin','后端地址须为本机 HTTP 地址和端口，例如 http://127.0.0.1:8000');
    return url.origin;
  }
  class ApiError extends Error {
    constructor(status,code,message){super(message);Object.assign(this,{name:'ApiError',status,code});}
  }
  function integer(value,name='ID') {
    if(!Number.isSafeInteger(value)||value<=0)throw new ApiError(400,'invalid_'+name,`${name} 必须为正整数数字`);
    return value;
  }
  // Only form/path text is parsed. JSON identity fields must already be numbers.
  function parseId(value,name='user_id') {
    if(typeof value!=='string'||!/^\d+$/.test(value))throw new ApiError(400,'invalid_'+name,`${name} 必须使用 ASCII 正十进制数字`);
    return integer(Number(value),name);
  }
  const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
  function keys(value,required,optional=[],code='invalid_request'){
    if(!object(value)||required.some(k=>!Object.hasOwn(value,k))||Object.keys(value).some(k=>![...required,...optional].includes(k)))
      throw new ApiError(400,code,'请求字段与协议不符');
  }
  const length=s=>Array.from(s).length;
  function text(value,name,max){
    if(typeof value!=='string'||!value.trim()||length(value)>max)throw new ApiError(400,'invalid_'+name,`${name} 必须非空且不超过 ${max} 个 Unicode 字符`);
    return value;
  }
  async function request(url,method='GET',body,{fetcher=globalThis.fetch,timeout=20000,credentials}={}) {
    const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeout);
    try {
      const r=await fetcher(url,{method,signal:abort.signal,headers:{'Content-Type':'application/json'},...(credentials?{credentials}:{}),...(body===undefined?{}:{body:JSON.stringify(body)})});
      const raw=await r.text();let data;
      try{data=raw?JSON.parse(raw):null;}catch{throw new ApiError(r.status,'invalid_response','服务返回了非 JSON 响应；写入结果尚未确认');}
      if(!r.ok){const e=data?.error||data?.detail||data||{};throw new ApiError(r.status,e.code||data?.code||'http_error',e.message||data?.message||(typeof e==='string'?e:`HTTP ${r.status}`));}
      return data;
    } catch(e) {
      if(e instanceof ApiError)throw e;
      throw new ApiError(0,abort.signal.aborted?'timeout':'network_error',abort.signal.aborted?'请求超时，结果尚未确认':'网络或 CORS 连接中断，结果尚未确认');
    } finally{clearTimeout(timer);}
  }
  const enums={sentiment:['like','dislike','want','neutral'],seen:['yes','no','unknown'],layer:['short','long','event']};
  const abouts=['self','partner','child','friend','family','other'],memoryStatuses=['active','expired','forgotten','deleted'];
  function validateChat(body){
    if(!object(body))throw new ApiError(400,'invalid_request','聊天请求必须是对象');
    const required=['user_id','session_id','request_id','strategy','message'];
    if(required.some(k=>!Object.hasOwn(body,k)))throw new ApiError(400,'missing_request_fields','聊天请求缺少字段');
    keys(body,required,[],'unknown_request_fields');integer(body.user_id,'user_id');integer(body.session_id,'session_id');text(body.request_id,'request_id',128);text(body.message,'message',10000);
    if(!['no','all','selective'].includes(body.strategy))throw new ApiError(400,'invalid_strategy','策略不合法');
    return body;
  }
  function memoryFields(fields,memory){
    if(!object(fields)||!Object.keys(fields).length)throw new ApiError(400,'invalid_field','至少修改一个字段');
    for(const [key,value] of Object.entries(fields)){
      if(key==='confidence'){
        if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>1)throw new ApiError(400,'invalid_value','confidence 必须在 0 到 1 之间');
      }else if(!Object.hasOwn(enums,key))throw new ApiError(400,'invalid_field',`${key} 不在四字段白名单中`);
      else if(!enums[key].includes(value))throw new ApiError(400,'invalid_value',`${key} 取值不合法`);
    }
    if(memory?.type==='movie'&&fields.layer&&fields.layer!=='event')throw new ApiError(400,'invalid_value','具体电影记忆只能属于 event 层');
    if(memory?.status&&memory.status!=='active')throw new ApiError(409,'not_active','只能编辑 active 记忆');
    return fields;
  }
  function validResponse(ok,label){if(!ok)throw new ApiError(200,'invalid_response',`${label} 响应与交接文档不符；写入结果尚未确认`);}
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
    validResponse(object(v)&&positive(v.movie_id),'推荐卡片');
    if(legacy)validResponse(Object.keys(v).every(k=>cardKeys.includes(k))&&(!Object.hasOwn(v,'reason')||typeof v.reason==='string')&&(!Object.hasOwn(v,'used_memory_ids')||ids(v.used_memory_ids)),'历史推荐卡片');
    else validResponse(shape(v,cardKeys)&&typeof v.reason==='string'&&!!v.reason.trim()&&ids(v.used_memory_ids),'推荐卡片');
    if(Object.hasOwn(v,'title'))validResponse(typeof v.title==='string','影片标题');
    if(Object.hasOwn(v,'year'))validResponse(v.year===null||Number.isInteger(v.year),'影片年份');
    if(Object.hasOwn(v,'genres'))validResponse(Array.isArray(v.genres)&&v.genres.every(g=>typeof g==='string'),'影片类型');
    return v;
  }
  const response={
    health(v){validResponse(shape(v,['status','dependency_mode'])&&v.status==='ok'&&typeof v.dependency_mode==='string','Health');return v;},
    session(v){validResponse(shape(v,sessionKeys)&&positive(v.session_id)&&positive(v.user_id)&&typeof v.started_at==='string'&&typeof v.last_active_at==='string'&&nullableText(v.ended_at)&&Number.isSafeInteger(v.turn_count)&&v.turn_count>=0,'Session');return v;},
    sessions(v){validResponse(shape(v,['sessions'])&&Array.isArray(v.sessions),'会话列表');v.sessions.forEach(response.session);return v;},
    end(v){validResponse(shape(v,['session_id','changes'])&&positive(v.session_id)&&Array.isArray(v.changes),'EndResponse');for(const c of v.changes)validResponse(shape(c,changeKeys)&&positive(c.memory_id)&&typeof c.op==='string'&&nullableText(c.reason)&&isDiff(c.before)&&isDiff(c.after),'五字段结束变更');return v;},
    messages(v){
      validResponse(shape(v,['messages'])&&Array.isArray(v.messages),'历史列表');
      for(const m of v.messages){
        validResponse(shape(m,historyKeys)&&positive(m.message_id)&&positive(m.session_id)&&positive(m.turn_id)&&['user','assistant'].includes(m.role)&&typeof m.text==='string'&&typeof m.created_at==='string'&&[null,'no','all','selective'].includes(m.strategy)&&['complete','legacy','missing','unsupported','invalid'].includes(m.snapshot_status),'HistoryMessage');
        validResponse(['status','recommendation_status','usage_feedback_status','write_status','failed_steps'].every(k=>m[k]===null),'历史未知状态');
        validResponse(m.recommendations===null||Array.isArray(m.recommendations),'历史快照');
        if(m.recommendations)m.recommendations.forEach(c=>card(c,m.snapshot_status!=='complete'));
      }
      return v;
    },
    memory(v){
      validResponse(shape(v,memoryKeys)&&positive(v.memory_id)&&positive(v.user_id)&&abouts.includes(v.about)&&enums.layer.includes(v.layer)&&['genre','style','actor','director','movie','context','constraint','trait'].includes(v.type)&&typeof v.value==='string'&&(v.movie_id===null||positive(v.movie_id))&&nullableText(v.movie_title)&&(v.movie_year===null||Number.isInteger(v.movie_year))&&enums.seen.includes(v.seen)&&enums.sentiment.includes(v.sentiment)&&typeof v.confidence==='number'&&Number.isFinite(v.confidence)&&v.confidence>=0&&v.confidence<=1&&memoryStatuses.includes(v.status)&&nullableText(v.source_text)&&(v.session_id===null||positive(v.session_id))&&['created_at','updated_at','last_used_at'].every(k=>nullableText(v[k])),'Memory');return v;
    },
    memories(v){validResponse(shape(v,['memories'])&&Array.isArray(v.memories),'记忆列表');v.memories.forEach(response.memory);return v;},
    mutation(v){
      validResponse(shape(v,['memory','change']),'MemoryMutation');response.memory(v.memory);
      const c=v.change;if(c!==null)validResponse(shape(c,logKeys)&&positive(c.log_id)&&positive(c.memory_id)&&(c.session_id===null||positive(c.session_id))&&typeof c.op==='string'&&isDiff(c.before)&&isDiff(c.after)&&nullableText(c.reason)&&nullableText(c.created_at),'八字段记忆日志');return v;
    },
    chat(v){
      validResponse(shape(v,chatKeys)&&typeof v.request_id==='string'&&positive(v.session_id)&&positive(v.turn_id)&&['no','all','selective'].includes(v.strategy)&&['success','partial_success','failed'].includes(v.status)&&nullableText(v.reply)&&Array.isArray(v.recommendations)&&ids(v.used_memory_ids)&&['not_started','failed','generated','saved'].includes(v.recommendation_status)&&['skipped','confirmed','unknown'].includes(v.usage_feedback_status)&&shape(v.write_status,['user_message','candidates','assistant_message','memory_usage'])&&Object.values(v.write_status).every(s=>['not_attempted','confirmed','unknown'].includes(s))&&Array.isArray(v.failed_steps)&&v.failed_steps.every(s=>shape(s,['step','code'])&&typeof s.step==='string'&&typeof s.code==='string'),'ChatResponse');
      v.recommendations.forEach(c=>card(c));return v;
    }
  };
  class Backend4 {
    constructor(options={}){this.options={...options,credentials:'omit'};this.origin=(options.origin||BACKEND4_ORIGIN).replace(/\/$/,'');}
    call(path,method,body,check,options={}){return request(this.origin+'/api/v1'+path,method,body,{...this.options,...options}).then(check);}
    health(){return this.call('/health','GET',undefined,response.health);}
    sessions(uid){return this.call(`/sessions?user_id=${integer(uid,'user_id')}`,'GET',undefined,v=>{response.sessions(v);validResponse(v.sessions.every(s=>s.user_id===uid),'会话归属');return v;});}
    session(uid,sid){integer(uid,'user_id');integer(sid,'session_id');return this.call(`/sessions/${sid}?user_id=${uid}`,'GET',undefined,v=>{response.session(v);validResponse(v.user_id===uid&&v.session_id===sid,'会话身份');return v;});}
    messages(uid,sid,options={}){
      integer(uid,'user_id');integer(sid,'session_id');keys(options,[],['last_n']);const q=new URLSearchParams({user_id:uid});if(options.last_n!==undefined)q.set('last_n',integer(options.last_n,'value'));
      return this.call(`/sessions/${sid}/messages?${q}`,'GET',undefined,v=>{response.messages(v);validResponse(v.messages.every(m=>m.session_id===sid),'历史会话');return v;});
    }
    create(body){keys(body,['user_id','request_id']);integer(body.user_id,'user_id');text(body.request_id,'request_id',128);return this.call('/sessions','POST',body,v=>{response.session(v);validResponse(v.user_id===body.user_id,'创建会话归属');return v;});}
    end(uid,sid){integer(uid,'user_id');integer(sid,'session_id');return this.call(`/sessions/${sid}/end`,'POST',{user_id:uid},v=>{response.end(v);validResponse(v.session_id===sid,'结束会话身份');return v;});}
    chat(body){
      validateChat(body);
      return this.call('/chat','POST',body,v=>{response.chat(v);validResponse(v.request_id===body.request_id&&v.session_id===body.session_id&&v.strategy===body.strategy,'聊天身份');return v;},{timeout:this.options.chatTimeout??900000});
    }
    memories(uid,filters={}){
      integer(uid,'user_id');keys(filters,[],['status','layer','about']);const q=new URLSearchParams();
      for(const [k,v] of Object.entries(filters)){if(!(k==='status'?[...memoryStatuses,'all']:k==='layer'?enums.layer:abouts).includes(v))throw new ApiError(400,'invalid_value','记忆筛选值不合法');q.set(k,v);}
      return this.call(`/users/${uid}/memories${q.size?'?'+q:''}`,'GET',undefined,v=>{response.memories(v);validResponse(v.memories.every(m=>m.user_id===uid),'记忆归属');return v;});
    }
    edit(uid,mid,fields,memory,reason='用户手动修改'){
      integer(uid,'user_id');integer(mid,'value');if(typeof reason!=='string')throw new ApiError(400,'invalid_value','reason 必须为字符串');
      return this.call(`/memories/${mid}`,'PATCH',{user_id:uid,fields:memoryFields(fields,memory),reason},v=>this.mutation(v,uid,mid));
    }
    remove(uid,mid,reason){
      integer(uid,'user_id');integer(mid,'value');const q=new URLSearchParams({user_id:uid});if(reason!==undefined){if(typeof reason!=='string')throw new ApiError(400,'invalid_value','reason 必须为字符串');q.set('reason',reason);}
      return this.call(`/memories/${mid}?${q}`,'DELETE',undefined,v=>{this.mutation(v,uid,mid);validResponse(v.memory.status==='deleted','软删除状态');return v;});
    }
    mutation(v,uid,mid){response.mutation(v);validResponse(v.memory.user_id===uid&&v.memory.memory_id===mid&&(v.change===null||v.change.memory_id===mid),'记忆变更身份');return v;}
  }
  class Journal {
    constructor(storage,uid,origin=BACKEND4_ORIGIN){
      this.storage=storage;origin=origin.replace(/\/$/,'');this.prefix=`yingji:backend4:${encodeURIComponent(origin)}:${integer(uid,'user_id')}:`;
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
    entries(){return Array.from({length:this.storage.length||0},(_,i)=>this.storage.key(i)).filter(k=>k?.startsWith(this.prefix)).map(k=>[k.slice(this.prefix.length),this.get(k.slice(this.prefix.length))]);}
    unresolved(){return this.entries().filter(([k,v])=>v&&(k==='create'||/^chat:\d+$/.test(k)||/^end:\d+$/.test(k))).map(([key,body])=>({key,body,meta:this.get(key.startsWith('chat:')?'chat-meta:'+key.slice(5):'meta:'+key)}));}
    recovery(){return {format:'yingji-recovery-v1',origin:decodeURIComponent(this.prefix.split(':')[2]),exported_at:new Date().toISOString(),requests:this.unresolved()};}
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
    constructor(storage,user){if(!['demo','guest'].includes(user))throw new ApiError(400,'invalid_user_id','演示用户不合法');this.storage=storage;this.prefix='yingji:demo:'+user+':';}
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
  function explain(e){
    const codes={
      request_conflict:'原 ID 的指纹冲突；保留原请求，不覆盖或换号重跑。',request_in_progress:'原请求仍在处理；停止重复 POST，不轮询重跑。',
      request_needs_recovery:'原请求需要④人工核查，没有公开恢复接口。',request_failed:'原请求已失败且不可重试；不自动换号重提。',
      retry_disabled:'后端禁止此次重试；停止提交并联系④。',user_busy:'当前用户有其他写操作；请等待，不并发提交。',
      session_ended:'会话已结束，只能查看历史；新建需按结束及创建流程操作。',duplicate_memory:'目标层已有有效记忆；保留原数据并调整修改。',not_active:'记忆已非 active；刷新后查看。',
      turn_conflict:'当前轮冲突，停止重跑并请④核查。',stale_attempt:'执行记录已陈旧，停止提交并请④核查。',request_state_invalid:'内部请求状态异常，停止提交并请④核查。',
      response_too_large:'响应超过持久化上限；请④核查，不要缩短原消息后沿用 ID 或换号重跑。',
      registration_unknown:'请求登记或写入回执未知；保留原 ID 和完整请求，联系④核查。',
      invalid_stored_response:'已保存响应不一致；请④核查，不重新生成。',invalid_chat_result:'聊天结果不一致；请④核查，不重跑。',
      assistant_message_missing:'助手消息缺失；请④核查。',chat_turn_error:'聊天执行异常；不自动重提。',chat_turn_failed:'聊天未达到保存条件；不自动重提。',
      user_not_found:'用户尚无记录；可明确点击新建会话建立测试会话后再读取。'
    };
    const status={0:'历史只供核对消息，无法确认请求终态。',400:'请修正输入，不自动重试。',404:'请刷新核对资源及归属。',409:'按实际 code 核查，不推断为重复成功。',413:'请④核查响应持久化状态。',500:'请④核查；不能推断已回滚。',503:'写入结果尚未确认；不自动重新生成。'};
    return `HTTP ${e.status??'—'} · ${e.code||'client_error'} · ${e.message} ${codes[e.code]||status[e.status]||''}`;
  }
  const api={BACKEND4_ORIGIN,backendOrigin,ApiError,integer,parseId,request,Backend4,Journal,DemoRequests,enums,memoryStatuses,memoryFields,validateChat,response,replayAllowed,explain};
  if(typeof module!=='undefined')module.exports=api;else root.MovieAPI=api;
})(globalThis);
