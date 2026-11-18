const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Backend4,Journal,integer,parseId,request,memoryFields,validateChat,response,replayAllowed,explain}=require('../frontend/api-client.js');
const f=require('./backend4-fixtures.cjs');
const storage=()=>{const map=new Map();return {get length(){return map.size;},key:i=>[...map.keys()][i]??null,getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,String(v)),removeItem:k=>map.delete(k)};};
const http=(data,status=200)=>new Response(JSON.stringify(data),{status});
const body=(extra={})=>({user_id:15002,session_id:72,request_id:crypto.randomUUID(),strategy:'selective',message:'电影',...extra});
const aWith=(data,status=200)=>new Backend4({fetcher:async()=>http(data,status)});
test('all 10 routes use the exact HTTP v1.0 method, path, query and body',async()=>{
  const calls=[],a=new Backend4({fetcher:async(url,o)=>{
    calls.push([url,o.method,o.body&&JSON.parse(o.body),o.credentials]);const p=new URL(url).pathname;
    if(p.endsWith('/health'))return http({status:'ok',dependency_mode:'mock'});
    if(p.endsWith('/chat'))return http(f.chat(JSON.parse(o.body)));
    if(p.endsWith('/sessions'))return http(o.method==='POST'?f.session():{sessions:[f.session()]},o.method==='POST'?201:200);
    if(p.endsWith('/end'))return http({session_id:72,changes:[f.change()]});
    if(p.endsWith('/messages'))return http({messages:[f.history()]});
    if(p.includes('/sessions/'))return http(f.session());
    if(p.includes('/users/'))return http({memories:[f.memory()]});
    return http({memory:f.memory({status:o.method==='DELETE'?'deleted':'active'}),change:f.log()});
  }});
  await a.health();await a.chat(body());await a.create({user_id:15002,request_id:'create-id'});await a.sessions(15002);await a.session(15002,72);await a.end(15002,72);await a.messages(15002,72,{last_n:10});await a.memories(15002,{status:'all',layer:'long',about:'self'});await a.edit(15002,3,{sentiment:'want',seen:'no',layer:'long',confidence:.5});await a.remove(15002,3,'手动 删除');
  assert.deepEqual(calls.map(c=>[c[0].replace('http://127.0.0.1:8002/api/v1',''),c[1]]),[
    ['/health','GET'],['/chat','POST'],['/sessions','POST'],['/sessions?user_id=15002','GET'],['/sessions/72?user_id=15002','GET'],['/sessions/72/end','POST'],['/sessions/72/messages?user_id=15002&last_n=10','GET'],['/users/15002/memories?status=all&layer=long&about=self','GET'],['/memories/3','PATCH'],['/memories/3?user_id=15002&reason=%E6%89%8B%E5%8A%A8+%E5%88%A0%E9%99%A4','DELETE']]);
  assert.ok(calls.every(c=>c[3]==='omit'));assert.deepEqual(calls[5][2],{user_id:15002});assert.equal(calls[9][2],undefined);assert.deepEqual(calls[8][2].fields,{sentiment:'want',seen:'no',layer:'long',confidence:.5});
});
test('same actual session supports no/all/selective without rewriting raw message',async()=>{
  const calls=[],a=new Backend4({fetcher:async(url,o)=>{const b=JSON.parse(o.body);calls.push(b);return http(f.chat(b));}});
  for(const strategy of ['no','all','selective']){const r=await a.chat(body({strategy,message:' 电影 \n'}));assert.equal(r.session_id,72);}
  assert.deepEqual(calls.map(b=>b.strategy),['no','all','selective']);assert.ok(calls.every(b=>b.message===' 电影 \n'));
});
for(const value of [0,-1,1.5,NaN,Infinity,true,null,undefined,'15002','demo','guest','1e2','1.5','0','-1','9007199254740992'])test('JSON ID rejects '+String(value),()=>assert.throws(()=>integer(value)));
test('JSON identity strings are not coerced at API boundary',()=>{
  const a=aWith({});assert.throws(()=>a.create({user_id:'15002',request_id:'id'}),e=>e.code==='invalid_user_id');assert.throws(()=>a.chat(body({session_id:'72'})),e=>e.code==='invalid_session_id');
});
for(const value of ['15002','0015002','1'])test('ASCII form ID accepts '+value,()=>assert.equal(parseId(value),Number(value)));
for(const value of ['',' 1','+1','1e2','1.0','１２','١','0','-1','guest','9007199254740992'])test('form ID rejects '+value,()=>assert.throws(()=>parseId(value)));
test('Unicode limits use Python codepoints and preserve whitespace',()=>{
  validateChat(body({request_id:'🪐'.repeat(128),message:'🎬'.repeat(10000)}));
  assert.throws(()=>validateChat(body({request_id:'🪐'.repeat(129)})),e=>e.code==='invalid_request_id');
  assert.throws(()=>validateChat(body({message:'🎬'.repeat(10001)})),e=>e.code==='invalid_message');
  for(const message of ['', ' \n',true,null])assert.throws(()=>validateChat(body({message})));
});
test('strict request whitelist and exact validation codes',()=>{
  assert.throws(()=>validateChat(null),e=>e.code==='invalid_request');assert.throws(()=>validateChat({}),e=>e.code==='missing_request_fields');
  assert.throws(()=>validateChat(body({profile:'real'})),e=>e.code==='unknown_request_fields');assert.throws(()=>validateChat(body({strategy:'select'})),e=>e.code==='invalid_strategy');
  const a=aWith({});assert.throws(()=>a.create({user_id:1,request_id:'x',title:'invented'}));assert.throws(()=>a.messages(1,1,{last_n:0}));assert.throws(()=>a.messages(1,1,{limit:2}));assert.throws(()=>a.memories(1,{status:'paused'}));assert.throws(()=>a.memories(1,{about:'stranger'}));
});
test('Session is unwrapped six keys and created replies may be 201 or 200',async()=>{
  for(const status of [200,201])assert.deepEqual(await aWith(f.session(),status).create({user_id:15002,request_id:'same-id'}),f.session());
  await assert.rejects(aWith({session:f.session()}).session(15002,72),e=>e.code==='invalid_response');
  await assert.rejects(aWith(f.session(999)).session(15002,72));await assert.rejects(aWith(f.session(15002,9)).session(15002,72));
});
test('EndResponse has five-key differences; mutation has eight-key Log',()=>{
  response.end({session_id:72,changes:[f.change()]});response.mutation({memory:f.memory(),change:f.log()});response.mutation({memory:f.memory(),change:null});
  assert.throws(()=>response.end({session_id:72,changes:[f.log()]}));assert.throws(()=>response.mutation({memory:f.memory(),change:f.change()}));
});
test('History fixed 14 fields, no request_id and five null execution fields',()=>{
  const h=f.history();assert.equal(Object.keys(h).length,14);response.messages({messages:[h]});assert.equal(h.status,null);assert.ok(!Object.hasOwn(h,'request_id'));
  assert.throws(()=>response.messages({messages:[{...h,request_id:'invented'}]}));assert.throws(()=>response.messages({messages:[{...h,status:'success'}]}));
});
test('History legacy fields, null snapshots and legitimate empty result remain distinct',()=>{
  const legacy=f.history({snapshot_status:'legacy',recommendations:[{movie_id:8,reason:'旧理由',used_memory_ids:[]}]});
  const missing=f.history({snapshot_status:'missing',recommendations:null}),empty=f.history({recommendations:[]});response.messages({messages:[legacy,missing,empty]});
  assert.equal(legacy.recommendations[0].title,undefined);assert.equal(missing.recommendations,null);assert.deepEqual(empty.recommendations,[]);
});
test('chat partial_success preserves assistant-saved cards and unknown feedback',async()=>{
  const b=body(),r=f.chat(b,{status:'partial_success',usage_feedback_status:'unknown',write_status:{user_message:'confirmed',candidates:'confirmed',assistant_message:'confirmed',memory_usage:'unknown'},failed_steps:[{step:'memory_usage',code:'dependency_error'}]});
  assert.deepEqual(await aWith(r).chat(b),r);assert.equal(r.recommendation_status,'saved');
});
test('chat identity mismatch or incomplete cards is unconfirmed',async()=>{
  const b=body();await assert.rejects(aWith(f.chat(b,{request_id:'wrong'})).chat(b));await assert.rejects(aWith(f.chat(b,{recommendations:[{movie_id:8,reason:'legacy',used_memory_ids:[]}]})).chat(b));
});
test('Memory keeps all 18 keys including null values',()=>{const m=f.memory();assert.equal(Object.keys(m).length,18);response.memory(m);const bad={...m};delete bad.last_used_at;assert.throws(()=>response.memory(bad));});
test('unknown request survives refresh, other strategy and independent user/API context',()=>{
  const s=storage(),j=new Journal(s,15002),b=j.prepare('chat:72',{user_id:15002,session_id:72,message:'电影',strategy:'no'});
  assert.deepEqual(new Journal(s,15002).prepare('chat:72',{message:'changed',strategy:'all'}),b);
  assert.equal(new Journal(s,15003).get('chat:72'),null);assert.equal(new Journal(s,15002,'http://127.0.0.1:8001').get('chat:72'),null);assert.equal(s.getItem('yingji:demo:chat:72'),null);
});
test('previous user-only pending migrates only to the fixed original API',()=>{
  const s=storage(),old=body();s.setItem('yingji:backend4:15002:chat:72',JSON.stringify(old));
  assert.equal(new Journal(s,15002,'http://other.invalid').get('chat:72'),null);assert.deepEqual(new Journal(s,15002).get('chat:72'),old);
});

test('all saved avatar choices coexist with journal pruning, pending recovery and acknowledgements',()=>{
  const choices=['pioneer','captain','companion','cat','luna','nova','fox','rabbit','owl','sprout'];
  for(const origin of ['http://127.0.0.1:8000','http://127.0.0.1:8002'])for(const avatar of choices){
    const s=storage(),j=new Journal(s,15002,origin),original=j.prepare('chat:72',body({strategy:'no',message:' raw \n'}));
    s.setItem(j.prefix+'avatar',avatar);
    s.setItem(j.prefix+'future-appearance-setting','not JSON either');
    j.set('chat-meta:72',{uncertain:true,error:{code:'network_error'}});
    j.prune();
    assert.deepEqual(new Journal(s,15002,origin).recovery().requests[0].body,original);
    assert.ok(!j.entries().some(([key])=>['avatar','future-appearance-setting'].includes(key)));
    assert.equal(s.getItem(j.prefix+'avatar'),avatar);
    assert.equal(s.getItem(j.prefix+'future-appearance-setting'),'not JSON either');
    j.complete('chat:72',original,f.chat(original));
    assert.equal(j.get('chat:72'),null);assert.equal(j.get('result:'+original.request_id).request_id,original.request_id);
    assert.equal(s.getItem(j.prefix+'avatar'),avatar);
  }
});

test('legacy raw avatar and pending survive migration together without being rewritten',()=>{
  const s=storage(),original=body();
  s.setItem('yingji:backend4:15002:avatar','companion');
  s.setItem('yingji:backend4:15002:chat:72',JSON.stringify(original));
  const j=new Journal(s,15002);j.prune();
  assert.deepEqual(j.recovery().requests[0].body,original);
  assert.equal(s.getItem(j.prefix+'avatar'),'companion');
  assert.equal(s.getItem('yingji:backend4:15002:avatar'),'companion');
});

test('malformed pending is never silently discarded or replaced by a fresh request',()=>{
  const s=storage(),j=new Journal(s,15002);s.setItem(j.prefix+'chat:72','broken pending');
  assert.throws(()=>j.unresolved(),SyntaxError);
  assert.throws(()=>j.prepare('chat:72',body()),SyntaxError);
  assert.equal(s.getItem(j.prefix+'chat:72'),'broken pending');
});
test('migration cannot overwrite newer pending or resurrect completed pending',()=>{
  const s=storage(),j=new Journal(s,15002),b=j.prepare('chat:72',{});s.setItem('yingji:backend4:15002:chat:72',JSON.stringify({request_id:'old'}));
  assert.deepEqual(new Journal(s,15002).get('chat:72'),b);j.complete('chat:72',b,{status:'success'});assert.equal(new Journal(s,15002).get('chat:72'),null);
});
test('create and chat have independent stable IDs',()=>{const j=new Journal(storage(),1),a=j.prepare('create',{user_id:1}),b=j.prepare('chat:72',{user_id:1,session_id:72});assert.notEqual(a.request_id,b.request_id);assert.deepEqual(j.prepare('create',{}),a);});
test('acknowledged partial result clears only corresponding pending and remains stored',()=>{const j=new Journal(storage(),1),b=j.prepare('chat:72',{});j.complete('chat:72',b,{status:'partial_success'});assert.equal(j.get('chat:72'),null);assert.equal(j.get('result:'+b.request_id).status,'partial_success');});
test('an old completion cannot clear newer pending',()=>{const j=new Journal(storage(),1),old=j.prepare('chat:1',{});j.clear('chat:1');const fresh=j.prepare('chat:1',{});j.complete('chat:1',old,{});assert.deepEqual(j.get('chat:1'),fresh);});
test('storage failure prevents preparing a network operation',()=>{const j=new Journal(storage(),1);j.storage.setItem=()=>{throw Error('quota');};assert.throws(()=>j.prepare('create',{}),/quota/);});
for(const fields of [{text:'x'},{seen:true},{sentiment:'love'},{layer:'temporary'},{confidence:2},{confidence:-.1},{confidence:'0.5'},{confidence:NaN},{confidence:true},{},[],null])test('memory rejects '+JSON.stringify(fields),()=>assert.throws(()=>memoryFields(fields)));
test('movie event and active edit constraints and full valid four-field edit',()=>{
  assert.throws(()=>memoryFields({layer:'long'},{type:'movie',status:'active'}));assert.throws(()=>memoryFields({seen:'yes'},{status:'deleted'}));
  assert.deepEqual(memoryFields({layer:'event',seen:'unknown',sentiment:'neutral',confidence:0},{type:'movie',status:'active'}),{layer:'event',seen:'unknown',sentiment:'neutral',confidence:0});
});
const errors={
  400:['invalid_request','missing_request_fields','unknown_request_fields','invalid_user_id','invalid_session_id','invalid_request_id','invalid_message','invalid_strategy','invalid_value','invalid_field'],
  404:['user_not_found','memory_not_found','session_not_found','request_not_found','not_found'],
  409:['not_active','duplicate_memory','session_ended','turn_conflict','request_conflict','request_in_progress','request_failed','request_needs_recovery','stale_attempt','request_state_invalid','user_busy','retry_disabled'],
  413:['response_too_large'],500:['assistant_message_missing','invalid_stored_response','invalid_chat_result','chat_turn_error','chat_turn_failed','internal_error'],503:['registration_unknown','service_unavailable']
};
for(const [s,codes] of Object.entries(errors))for(const code of codes)test(`mapped HTTP error ${s}/${code} (synthetic, not natural reachability)`,async()=>{
  const status=Number(s),message=f.errorMessage(status,code);
  await assert.rejects(request('/x','POST',{}, {fetcher:async()=>http({code,message},status)}),e=>e.status===status&&e.code===code&&e.message===message&&explain(e).includes(code));
});
test('413 never asks to shorten input or use a new request ID',()=>{assert.ok(!explain({status:413,code:'response_too_large',message:'响应超过持久化上限。'}).includes('请缩短'));assert.equal(replayAllowed({status:413,code:'response_too_large'}),false);});
test('in_progress/recovery/failed/retry_disabled block POST replay; user_busy remains manual',()=>{
  for(const code of ['request_in_progress','request_needs_recovery','request_failed','retry_disabled','request_conflict','registration_unknown'])assert.equal(replayAllowed({status:409,code}),false);
  assert.equal(replayAllowed({status:409,code:'user_busy'}),true);assert.equal(replayAllowed({status:0,code:'network_error'}),true);
  assert.equal(replayAllowed({status:409,code:'unrecognized_code'}),false);
});
test('network error retains unknown outcome',async()=>{await assert.rejects(request('/x','POST',{}, {fetcher:async()=>{throw Error('offline');}}),e=>e.status===0&&e.code==='network_error');});
test('timeout retains unknown outcome',async()=>{await assert.rejects(request('/x','POST',{}, {timeout:5,fetcher:async(u,{signal})=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted'))))}),e=>e.status===0&&e.code==='timeout');});
test('non-JSON response remains unconfirmed',async()=>{await assert.rejects(request('/x','POST',{}, {fetcher:async()=>new Response('oops')}),e=>e.status===200&&e.code==='invalid_response');});

const {HistoryWindow}=require('../frontend/history-window.js');
const {backendOrigin}=require('../frontend/api-client.js');
test('history loads bounded suffixes and resets on session change',()=>{
  const h=new HistoryWindow();assert.equal(h.limit,20);h.accept([f.history({turn_id:500})]);assert.equal(h.canLoadMore,true);
  for(let i=0;i<30;i++)h.more();assert.equal(h.limit,200);assert.equal(h.canLoadMore,false);
  h.reset();assert.equal(h.limit,20);h.accept([f.history({turn_id:1})]);assert.equal(h.canLoadMore,false);
  h.reset();h.accept([]);assert.equal(h.canLoadMore,false);
});
for(const url of ['https://example.com','http://127.0.0.1:8000/path','http://user:secret@127.0.0.1:8000','file:///tmp/a','http://127.0.0.1:8000?x=1','http://127.0.0.1:8000/'])test('backend endpoint rejects '+url,()=>assert.throws(()=>backendOrigin(url)));
test('local explicit real/mock endpoints accepted',()=>{assert.equal(backendOrigin('http://127.0.0.1:8002'),'http://127.0.0.1:8002');});
test('receipt retention bounds acknowledged data and never drops unresolved original payloads',()=>{
  const j=new Journal(storage(),15002),original=j.prepare('chat:999',{user_id:15002,session_id:999,message:'do not evict',strategy:'all'});
  j.set('chat-meta:999',{error:{status:0,code:'timeout'},uncertain:true});
  for(let i=0;i<150;i++){const b={...body(),session_id:i%4+1};j.set('chat:'+b.session_id,b);j.complete('chat:'+b.session_id,b,f.chat(b));}
  assert.equal(j.entries().filter(([k])=>k.startsWith('result:')).length,80);
  for(let sid=1;sid<=4;sid++)assert.ok(j.get('results:'+sid).length<=20);
  assert.deepEqual(j.get('chat:999'),original);assert.equal(j.get('chat-meta:999').uncertain,true);
});
test('legacy duplicate receipts are pruned without resurrecting or clearing pending',()=>{
  const j=new Journal(storage(),15002),rows=Array.from({length:100},()=>f.chat(body()));
  j.set('results:72',rows);for(const r of rows)j.set('result:'+r.request_id,r);
  const original=j.prepare('chat:72',body());j.prune();assert.equal(j.get('results:72').length,20);
  assert.equal(j.entries().filter(([k])=>k.startsWith('result:')).length,80);assert.deepEqual(j.get('chat:72'),original);
});
test('recovery export retains exact original body, strategy, error and endpoint',()=>{
  const j=new Journal(storage(),15002,'http://127.0.0.1:8002'),original=j.prepare('chat:72',body({message:' raw \n',strategy:'no'}));
  j.set('chat-meta:72',{error:{status:503,code:'registration_unknown',message:'unknown'}});
  const r=j.recovery();assert.equal(r.origin,'http://127.0.0.1:8002');assert.equal(r.format,'yingji-recovery-v1');assert.deepEqual(r.requests[0].body,original);assert.equal(r.requests[0].meta.error.code,'registration_unknown');
});
test('acknowledgement storage failure retains pending rather than pretending completion',()=>{
  const j=new Journal(storage(),15002),b=j.prepare('chat:72',body());j.storage.setItem=()=>{throw Error('quota');};
  assert.throws(()=>j.complete('chat:72',b,f.chat(b)),/quota/);assert.deepEqual(j.get('chat:72'),b);
});
test('long model wait can be configured without changing the pending request body',async()=>{
  const b=body(),a=new Backend4({chatTimeout:5,fetcher:async(url,{signal})=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted'))))});
  await assert.rejects(a.chat(b),e=>e.code==='timeout');assert.equal(b.strategy,'selective');
});
test('demo pending survives refresh and stays isolated from other user and backend4',()=>{
  const {DemoRequests}=require('../frontend/api-client.js'),s=storage(),j=new DemoRequests(s,'demo'),b=j.prepare('demo-session','原消息');
  assert.deepEqual(new DemoRequests(s,'demo').prepare('demo-session','changed'),b);
  assert.equal(new DemoRequests(s,'guest').get('pending:demo-session'),null);assert.equal(new Journal(s,15002).get('chat:72'),null);
  j.set('pending-meta:demo-session',{error:{code:'network_error'}});assert.deepEqual(j.recovery().requests[0].body,b);
  j.complete('demo-session',b,{reply:'saved'});assert.equal(j.get('pending:demo-session'),null);
});
