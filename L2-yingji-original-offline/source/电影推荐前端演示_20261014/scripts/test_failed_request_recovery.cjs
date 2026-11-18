const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Journal,canArchiveFailure}=require('../frontend/api-client.js');
function storage(){const map=new Map();return {get length(){return map.size;},key:i=>[...map.keys()][i]??null,getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,String(v)),removeItem:k=>map.delete(k)};}
function pending(error={status:500,code:'chat_turn_failed',message:'Service could not complete this turn.'}){
  const s=storage(),j=new Journal(s,15002,'http://127.0.0.1:8002');
  const body=j.prepare('chat:72',{user_id:15002,session_id:72,strategy:'selective',message:'  原始消息\n不应重发  '});
  const meta={attempts:1,uncertain:true,dependency_mode:'real',error};j.set('chat-meta:72',meta);
  return {s,j,body,meta};
}
test('only explicit terminal failure acknowledgements allow local archival',()=>{
  for(const error of [{status:500,code:'chat_turn_failed'},{status:500,code:'chat_turn_error'},{status:500,code:'invalid_chat_result'},{status:409,code:'request_failed'}])assert.equal(canArchiveFailure(error),true);
  for(const error of [null,undefined,{}, {status:0,code:'network_error'},{status:0,code:'timeout'},{status:500,code:'internal_error'},{status:500,code:'invalid_response'},{status:500,code:'invalid_stored_response'},{status:503,code:'registration_unknown'},{status:409,code:'request_needs_recovery'},{status:409,code:'request_in_progress'},{status:409,code:'request_conflict'},{status:413,code:'response_too_large'},{status:503,code:'chat_turn_failed'},{status:'500',code:'chat_turn_failed'}])assert.equal(canArchiveFailure(error),false,JSON.stringify(error));
});
test('archive retains exact body, original strategy, errors and a read-only marker before unlocking',()=>{
  const {s,j,body,meta}=pending(),record=j.archiveFailedChat(72,body.request_id);
  assert.deepEqual(record.body,body);assert.deepEqual(record.meta,meta);assert.equal(record.backend_status,'failed');
  assert.equal(record.origin,'http://127.0.0.1:8002');assert.equal(j.get('chat:72'),null);assert.equal(j.get('chat-meta:72'),null);
  assert.equal(j.get('failed-session:72').request_id,body.request_id);assert.deepEqual(j.archivedFailures(),[record]);
  const restored=new Journal(s,15002,'http://127.0.0.1:8002');assert.deepEqual(restored.recovery().requests,[]);assert.deepEqual(restored.recovery().archived_failures,[record]);
  restored.prune();assert.deepEqual(restored.archivedFailures(),[record]);
});
test('archiving a confirmed failure never clears another pending request or changes its draft',()=>{
  const {j,body}=pending(),other=j.prepare('chat:73',{user_id:15002,session_id:73,message:'other',strategy:'all'});
  j.set('draft:72','separate draft');j.archiveFailedChat(72,body.request_id);
  assert.deepEqual(j.get('chat:73'),other);assert.equal(j.get('draft:72'),'separate draft');assert.equal(j.unresolved().length,1);
});
test('unknown outcome remains pending and cannot create a fake failure record',()=>{
  const {j,body,meta}=pending({status:503,code:'registration_unknown'});
  assert.throws(()=>j.archiveFailedChat(72,body.request_id),e=>e.code==='failure_unconfirmed');
  assert.deepEqual(j.get('chat:72'),body);assert.deepEqual(j.get('chat-meta:72'),meta);assert.deepEqual(j.archivedFailures(),[]);assert.equal(j.get('failed-session:72'),null);
});
test('stale dialog and mismatched ownership cannot archive a different operation',()=>{
  const {j,body}=pending();assert.throws(()=>j.archiveFailedChat(72,'stale-id'),e=>e.code==='pending_changed');
  j.set('chat:72',{...body,user_id:15003});assert.throws(()=>j.archiveFailedChat(72,body.request_id),e=>e.code==='pending_changed');
  assert.equal(j.get('chat:72').user_id,15003);assert.deepEqual(j.archivedFailures(),[]);
});
for(const failureKey of ['archived-failure:','failed-session:'])test('storage failure at '+failureKey+' retains the original pending request',()=>{
  const {j,body,meta}=pending(),set=j.storage.setItem;
  j.storage.setItem=(key,value)=>{if(key.includes(failureKey))throw Error('quota');return set(key,value);};
  assert.throws(()=>j.archiveFailedChat(72,body.request_id),/quota/);assert.deepEqual(j.get('chat:72'),body);assert.deepEqual(j.get('chat-meta:72'),meta);
});
test('archived failures stay isolated by backend address and user',()=>{
  const {s,j,body}=pending();j.archiveFailedChat(72,body.request_id);
  assert.deepEqual(new Journal(s,15003,'http://127.0.0.1:8002').archivedFailures(),[]);
  assert.deepEqual(new Journal(s,15002,'http://127.0.0.1:8000').archivedFailures(),[]);
});
