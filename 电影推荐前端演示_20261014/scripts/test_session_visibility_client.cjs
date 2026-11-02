const {test}=require('node:test'),assert=require('node:assert/strict');
const {Backend4}=require('../frontend/api-client.js'),f=require('./backend4-fixtures.cjs');
test('visibility client sends strict scoped requests and checks confirmations',async()=>{
 const calls=[],api=new Backend4({fetcher:async(url,options)=>{calls.push([url,options]);return new Response(JSON.stringify(options.method==='GET'?{sessions:[f.session()]}:{session_id:72,hidden:url.endsWith('/hide')}));}});
 await api.sessions(15002,{visibility:'hidden'});await api.visibility(15002,72,true);await api.visibility(15002,72,false);
 assert.match(calls[0][0],/sessions\?user_id=15002&visibility=hidden$/);
 assert.deepEqual(calls.slice(1).map(([url,o])=>[url.split('/').at(-1),o.method,JSON.parse(o.body)]),[['hide','POST',{user_id:15002}],['restore','POST',{user_id:15002}]]);
 assert.throws(()=>api.visibility(15002,72,'true'));assert.throws(()=>api.sessions(15002,{visibility:'invalid'}));
 const wrong=new Backend4({fetcher:async()=>new Response(JSON.stringify({session_id:73,hidden:true}))});
 await assert.rejects(wrong.visibility(15002,72,true),e=>e.code==='invalid_response');
});
