const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Backend4,Journal,integer,request,memoryFields,explain}=require('../frontend/api-client.js');
const storage=()=>{const map=new Map();return {getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,String(v)),removeItem:k=>map.delete(k)};};
const response=(data,status=200)=>new Response(JSON.stringify(data),{status});
test('route/method/body contract for sessions, history and memory',async()=>{
 const calls=[],a=new Backend4({fetcher:async(url,o)=>{calls.push([url,o.method,o.body&&JSON.parse(o.body)]);return response({});}});
 await a.create({user_id:15002,request_id:'create-id'});await a.sessions(15002);await a.session(15002,72);await a.messages(15002,72);await a.end(15002,72);await a.memories(15002);await a.edit(15002,3,{sentiment:'want',seen:'no',layer:'long',confidence:.5});await a.remove(15002,3);
 assert.deepEqual(calls.map(c=>[c[0].replace('http://127.0.0.1:8000/api/v1',''),c[1]]),[['/sessions','POST'],['/sessions?user_id=15002','GET'],['/sessions/72?user_id=15002','GET'],['/sessions/72/messages?user_id=15002','GET'],['/sessions/72/end','POST'],['/users/15002/memories','GET'],['/memories/3','PATCH'],['/memories/3?user_id=15002','DELETE']]);
 assert.deepEqual(calls[4][2],{user_id:15002});assert.deepEqual(calls[6][2].fields,{sentiment:'want',seen:'no',layer:'long',confidence:.5});
});
test('same session supports all three strategies, complete response preserved',async()=>{
 const calls=[],a=new Backend4({fetcher:async(url,o)=>{const b=JSON.parse(o.body);calls.push(b);assert.equal(url,'http://127.0.0.1:8000/api/v1/chat');return response({...b,turn_id:2,status:'partial_success',reply:'保留',recommendations:[{movie_id:1,reason:'理由'}],used_memory_ids:[3],recommendation_status:'generated',usage_feedback_status:'unknown',write_status:{assistant_message:'unknown'},failed_steps:[{step:'assistant_message_save',code:'dependency_error'}]});}});
 for(const strategy of ['no','all','selective']){const r=await a.chat({user_id:15002,session_id:72,request_id:crypto.randomUUID(),strategy,message:'电影'});assert.equal(r.status,'partial_success');assert.equal(r.recommendations[0].title,undefined);assert.equal(r.write_status.assistant_message,'unknown');}
 assert.deepEqual(calls.map(b=>b.strategy),['no','all','selective']);assert.ok(calls.every(b=>b.session_id===72));
});
for(const value of [0,-1,1.5,NaN,Infinity,true,null,'demo','guest','1e2','1.5','0','-1','9007199254740992'])test('reject invalid integer '+String(value),()=>assert.throws(()=>integer(value)));
test('valid form integer parsed without guest conversion',()=>assert.equal(integer('15002'),15002));
test('unknown request survives reload and strategy changes unchanged',()=>{
 const s=storage(),j=new Journal(s,15002),body=j.prepare('chat:72',{user_id:15002,session_id:72,message:'电影',strategy:'no'});
 const reloaded=new Journal(s,15002);assert.deepEqual(reloaded.prepare('chat:72',{message:'别的',strategy:'all'}),body);
 assert.equal(new Journal(s,15003).get('chat:72'),null);assert.equal(s.getItem('yingji:demo:chat:72'),null);
 reloaded.complete('chat:72',body,{status:'partial_success'});assert.equal(j.get('chat:72'),null);assert.equal(j.get('result:'+body.request_id).status,'partial_success');
});
test('creation and chat use independent stable IDs',()=>{const j=new Journal(storage(),1);const a=j.prepare('create',{user_id:1}),b=j.prepare('chat:72',{user_id:1,session_id:72});assert.notEqual(a.request_id,b.request_id);assert.deepEqual(j.prepare('create',{}),a);});
test('an old completion cannot clear newer pending',()=>{const j=new Journal(storage(),1);const old=j.prepare('chat:1',{});j.clear('chat:1');const fresh=j.prepare('chat:1',{});j.complete('chat:1',old,{});assert.deepEqual(j.get('chat:1'),fresh);});
test('storage failure prevents preparing a request',()=>{const j=new Journal({getItem:()=>null,setItem:()=>{throw Error('quota')}},1);assert.throws(()=>j.prepare('create',{}),/quota/);});
for(const fields of [{text:'x'},{seen:true},{sentiment:'love'},{layer:'temporary'},{confidence:2},{confidence:-.1},{confidence:'0.5'},{confidence:NaN},{}])test('memory rejects '+JSON.stringify(fields),()=>assert.throws(()=>memoryFields(fields)));
test('movie event and active constraints',()=>{assert.throws(()=>memoryFields({layer:'long'},{type:'movie',status:'active'}));assert.throws(()=>memoryFields({seen:'yes'},{status:'deleted'}));assert.deepEqual(memoryFields({layer:'event',seen:'unknown',sentiment:'neutral',confidence:0},{type:'movie',status:'active'}),{layer:'event',seen:'unknown',sentiment:'neutral',confidence:0});});
for(const status of [400,404,409,413,500,503])test('preserve HTTP/code/message '+status,async()=>{await assert.rejects(request('/x','POST',{}, {fetcher:async()=>response({error:{code:'specific_code',message:'具体说明'}},status)}),e=>e.status===status&&e.code==='specific_code'&&e.message==='具体说明'&&explain(e).includes(String(status)));});
test('409 explanation is code-specific',()=>{assert.notEqual(explain({status:409,code:'request_conflict',message:'x'}),explain({status:409,code:'request_in_progress',message:'x'}));});
test('network failure retained',async()=>{await assert.rejects(request('/x','POST',{}, {fetcher:async()=>{throw Error('offline')}}),e=>e.status===0&&e.code==='network_error');});
test('timeout retained',async()=>{await assert.rejects(request('/x','POST',{}, {timeout:5,fetcher:async(u,{signal})=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted'))))}),e=>e.status===0&&e.code==='timeout');});
test('non-JSON success is unconfirmed',async()=>{await assert.rejects(request('/x','POST',{}, {fetcher:async()=>new Response('oops')}),e=>e.status===200&&e.code==='invalid_response');});
