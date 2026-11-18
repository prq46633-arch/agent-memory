const {test}=require('node:test'),assert=require('node:assert/strict');
const {Backend4,Journal}=require('../frontend/api-client.js'),f=require('./backend4-fixtures.cjs');
test('manual entry and preview use scoped routes and validate receipts',async()=>{
 const calls=[],body={request_id:'manual-one',source_text:'explicit manual input',session_id:null,candidates:[{about:'self',layer:'long',type:'genre',value:'comedy',sentiment:'like'}]};
 const api=new Backend4({fetcher:async(url,o)=>{calls.push([url,o]);return new Response(JSON.stringify(url.endsWith('/capabilities')?{version:'manual-memory-input-v1',manual:true,preview:true}:url.endsWith('/preview')?{source_text:'text',candidates:[],warnings:[]}:{request_id:body.request_id,memories:[f.memory()],changes:[]}));}});
 await api.memoryInputCapabilities();await api.previewMemories(15002,{text:'text'});await api.saveMemories(15002,body);
 assert.match(calls[1][0],/users\/15002\/memories\/preview$/);assert.deepEqual(JSON.parse(calls[2][1].body),body);
 const wrong=new Backend4({fetcher:async()=>new Response(JSON.stringify({request_id:'other',memories:[],changes:[]}))});await assert.rejects(wrong.saveMemories(15002,body));
});
test('manual pending is exported and stays isolated by user and backend',()=>{
 const map=new Map(),storage={get length(){return map.size;},key:i=>[...map.keys()][i],getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
 const j=new Journal(storage,7);j.set('memory-input',{request_id:'original',source_text:'keep exact input',candidates:[]});assert.equal(j.recovery().requests[0].body.request_id,'original');assert.equal(new Journal(storage,8).unresolved().length,0);
});
