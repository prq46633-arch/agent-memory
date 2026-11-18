const {test}=require('node:test'),assert=require('node:assert/strict');
const {Backend4,Journal}=require('../frontend/api-client.js'),f=require('./backend4-fixtures.cjs');
const body={user_id:15002,session_id:72,request_id:'original',strategy:'selective',message:'keep exact original'};
const state=(extra={})=>({user_id:15002,session_id:72,request_id:'original',turn_id:1,status:'completed',response:f.chat(body),stages:[],automatic_retry_allowed:false,...extra});
test('status lookup is GET, preserves scoped IDs and validates exact original receipt',async()=>{
 let call;const api=new Backend4({fetcher:async(url,options)=>{call={url,options};return new Response(JSON.stringify(state()));}});
 assert.deepEqual((await api.requestStatus(15002,72,'original')).response,f.chat(body));
 assert.equal(call.options.method,'GET');assert.equal(call.options.body,undefined);assert.match(call.url,/users\/15002\/requests\/original\?session_id=72$/);
});
test('processing lookup has no invented response or automatic retry',async()=>{
 const api=new Backend4({fetcher:async()=>new Response(JSON.stringify(state({status:'in_progress',response:null,stages:[{stage:'extraction',status:'confirmed'}]})))});
 assert.equal((await api.requestStatus(15002,72,'original')).response,null);
});
test('wrong owner, request, session, turn and unfinished receipts are rejected',async()=>{
 for(const change of [{user_id:8},{request_id:'other'},{session_id:9},{turn_id:9},{status:'in_progress'},{automatic_retry_allowed:true},{stages:[{stage:'x',status:'invented'}]}]){
  const api=new Backend4({fetcher:async()=>new Response(JSON.stringify(state(change)))});
  await assert.rejects(api.requestStatus(15002,72,'original'));
 }
});
test('effective fact response must belong to requested user and session',async()=>{
 const good={user_id:15002,session_id:72,facts:[{memory_id:3,active_for_session:true,hard_negative:false,seen_exclusion:false}]};
 const api=new Backend4({fetcher:async()=>new Response(JSON.stringify(good))});assert.equal((await api.memoryFacts(15002,72)).facts.length,1);
 const wrong=new Backend4({fetcher:async()=>new Response(JSON.stringify({...good,user_id:7}))});await assert.rejects(wrong.memoryFacts(15002,72));
});
