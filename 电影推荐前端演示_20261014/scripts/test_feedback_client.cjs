const {test}=require('node:test'),assert=require('node:assert/strict');
const {Backend4,Journal}=require('../frontend/api-client.js');
const body={request_id:'feedback-original',session_id:72,turn_id:2,movie_id:8,action:'accepted',version:0,subjects:['self']};
const model={version:'recommendation-feedback-v1',revision:1,count:1,subjects:['self'],accepted_ids:[8],rejected_ids:[],genre_weights:{},genre_counts:{comedy:1}};
const ack={...body,user_id:7,value:'accepted',version:1,updated_at:'2026-10-31T00:00:00Z',model};delete ack.action;
test('feedback POST preserves the exact operation and validates scoped receipt',async()=>{
 let call;const api=new Backend4({fetcher:async(url,options)=>{call={url,options};return new Response(JSON.stringify(ack));}});
 assert.deepEqual(await api.saveFeedback(7,body),ack);assert.match(call.url,/users\/7\/recommendation-feedback$/);
 assert.equal(call.options.method,'POST');assert.deepEqual(JSON.parse(call.options.body),body);
});
test('feedback GET uses recipient and session scope and never writes',async()=>{
 let call;const api=new Backend4({fetcher:async(url,options)=>{call={url,options};return new Response(JSON.stringify({user_id:7,session_id:72,version:model.version,items:[],model}));}});
 assert.deepEqual((await api.feedback(7,72)).items,[]);assert.equal(call.options.method,'GET');assert.equal(call.options.body,undefined);assert.match(call.url,/session_id=72&last_n=200&subjects=self$/);
});
test('foreign or malformed acknowledgements cannot clear pending feedback',async()=>{
 for(const extra of [{user_id:9},{session_id:9},{turn_id:3},{movie_id:9},{subjects:['partner']},{request_id:'other'},{value:'not_interested'},{version:0},{version:99},{model:{...model,count:3}},{model:{...model,subjects:['partner']}}]){
  const api=new Backend4({fetcher:async()=>new Response(JSON.stringify({...ack,...extra}))});await assert.rejects(api.saveFeedback(7,body));
 }
});
test('duplicate scope and invalid identity are rejected before network writes',async()=>{
 let calls=0;const api=new Backend4({fetcher:async()=>{calls++;return new Response('{}');}});
 for(const extra of [{version:-1},{movie_id:true},{subjects:['self','self']},{subjects:['unknown']},{action:'watched'}]){
  assert.throws(()=>api.saveFeedback(7,{...body,...extra}));
 }assert.equal(calls,0);
});
test('unresolved feedback is durable, isolated by user and included in recovery exports',()=>{
 const data=new Map(),storage={get length(){return data.size;},key:n=>[...data.keys()][n],getItem:k=>data.get(k)??null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
 const journal=new Journal(storage,7),other=new Journal(storage,8);
 const saved=journal.prepare('feedback-input',body);assert.equal(journal.prepare('feedback-input',{...body,action:'clear'}).request_id,saved.request_id);
 assert.equal(other.get('feedback-input'),null);assert.deepEqual(journal.recovery().requests[0].body,saved);
 journal.complete('feedback-input',saved,{...ack,request_id:saved.request_id});assert.equal(journal.get('feedback-input'),null);
});
