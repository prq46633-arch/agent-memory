'use strict';
// Shared transport; demo retains its existing routes and payloads.
(function(root){
  class ApiError extends Error {
    constructor(status,code,message){super(message);Object.assign(this,{name:'ApiError',status,code});}
  }
  function integer(value,name='ID') {
    if(typeof value==='string' && /^[1-9]\d*$/.test(value)) value=Number(value);
    if(!Number.isSafeInteger(value)||value<=0) throw new ApiError(400,'invalid_'+name,`${name} 必须为正整数`);
    return value;
  }
  async function request(url,method='GET',body,{fetcher=globalThis.fetch,timeout=20000}={}) {
    const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeout);
    try {
      const r=await fetcher(url,{method,signal:abort.signal,headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})});
      const raw=await r.text();let data;
      try{data=raw?JSON.parse(raw):null}catch{throw new ApiError(r.status,'invalid_response','服务返回了非 JSON 响应；请核对历史确认结果');}
      if(!r.ok){const e=data?.error||data?.detail||data||{};throw new ApiError(r.status,e.code||data?.code||'http_error',e.message||data?.message||(typeof e==='string'?e:`HTTP ${r.status}`));}
      return data;
    } catch(e) {
      if(e instanceof ApiError)throw e;
      throw new ApiError(0,abort.signal.aborted?'timeout':'network_error',abort.signal.aborted?'请求超时，结果尚未确认':'网络连接中断，结果尚未确认');
    } finally{clearTimeout(timer);}
  }
  const enums={sentiment:['like','dislike','want','neutral'],seen:['yes','no','unknown'],layer:['short','long','event']};
  function requestId(body){if(typeof body?.request_id!=='string'||!body.request_id.trim())throw new ApiError(400,'invalid_request_id','request_id 不能为空');}
  function memoryFields(fields,memory){
    if(!fields||!Object.keys(fields).length)throw new ApiError(400,'invalid_field','至少修改一个字段');
    for(const [key,value] of Object.entries(fields)){
      if(key==='confidence'){
        if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>1)throw new ApiError(400,'invalid_value','confidence 必须在 0 到 1 之间');
      }else if(!enums[key]?.includes(value))throw new ApiError(400,'invalid_field',`${key} 字段或取值不合法`);
    }
    if(memory?.type==='movie'&&fields.layer&&fields.layer!=='event')throw new ApiError(400,'invalid_value','具体电影记忆只能属于 event 层');
    if(memory?.status && memory.status!=='active')throw new ApiError(409,'not_active','只能编辑 active 记忆');
    return fields;
  }
  class Backend4 {
    constructor(options={}){this.options=options;this.origin=options.origin||'http://127.0.0.1:8000';}
    call(path,method,body){return request(this.origin+'/api/v1'+path,method,body,this.options);}
    sessions(uid){return this.call(`/sessions?user_id=${integer(uid,'user_id')}`);}
    session(uid,sid){return this.call(`/sessions/${integer(sid,'session_id')}?user_id=${integer(uid,'user_id')}`);}
    messages(uid,sid){return this.call(`/sessions/${integer(sid,'session_id')}/messages?user_id=${integer(uid,'user_id')}`);}
    create(body){requestId(body);return this.call('/sessions','POST',{...body,user_id:integer(body.user_id,'user_id')});}
    end(uid,sid){return this.call(`/sessions/${integer(sid,'session_id')}/end`,'POST',{user_id:integer(uid,'user_id')});}
    chat(body){requestId(body);const user_id=integer(body.user_id,'user_id'),session_id=integer(body.session_id,'session_id');if(!['no','all','selective'].includes(body.strategy))throw new ApiError(400,'invalid_strategy','策略不合法');if(typeof body.message!=='string'||!body.message.trim())throw new ApiError(400,'invalid_message','消息不能为空');return this.call('/chat','POST',{...body,user_id,session_id});}
    memories(uid){return this.call(`/users/${integer(uid,'user_id')}/memories`);}
    edit(uid,mid,fields,memory){return this.call(`/memories/${integer(mid,'memory_id')}`,'PATCH',{user_id:integer(uid,'user_id'),fields:memoryFields(fields,memory),reason:'用户手动修改'});}
    remove(uid,mid){return this.call(`/memories/${integer(mid,'memory_id')}?user_id=${integer(uid,'user_id')}`,'DELETE');}
  }
  class Journal {
    constructor(storage,uid){this.storage=storage;this.prefix=`yingji:backend4:${integer(uid,'user_id')}:`;}
    get(key,fallback=null){const raw=this.storage.getItem(this.prefix+key);return raw===null?fallback:JSON.parse(raw);}
    set(key,value){this.storage.setItem(this.prefix+key,JSON.stringify(value));return value;}
    clear(key){this.storage.removeItem(this.prefix+key);}
    prepare(key,body){const existing=this.get(key);if(existing)return existing;return this.set(key,{...body,request_id:crypto.randomUUID()});}
    complete(key,body,result){this.set('result:'+body.request_id,result);const pending=this.get(key);if(pending?.request_id===body.request_id)this.clear(key);}
  }
  function explain(e){
    const codes={request_conflict:'请求标识与原请求内容冲突，请核对原请求。',request_in_progress:'原请求仍在处理中，请稍后核对历史。',request_needs_recovery:'原请求需要后端恢复，请联系④处理。',request_failed:'原请求记录为失败，请核对执行结果。',duplicate_memory:'目标层存在重复记忆，请调整修改内容。'};
    const status={0:'请先查看历史，再决定是否按原请求重试。',400:'请检查输入参数。',404:'资源不存在或不属于当前用户。',409:'请按后端错误码核对状态。',413:'请求过大，请缩短内容。',500:'后端内部错误；写入结果需核对。',503:'服务暂不可用；写入结果需核对。'};
    return `HTTP ${e.status??'—'} · ${e.code||'client_error'} · ${e.message} ${codes[e.code]||status[e.status]||''}`;
  }
  const api={ApiError,integer,request,Backend4,Journal,enums,memoryFields,explain};
  if(typeof module!=='undefined')module.exports=api;else root.MovieAPI=api;
})(globalThis);
