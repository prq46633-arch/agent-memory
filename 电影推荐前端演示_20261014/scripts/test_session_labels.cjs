'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const labels=require('../frontend/session-labels.js'),{Backend4}=require('../frontend/api-client.js');
const session={session_id:50,user_id:7,started_at:'2026-11-01T12:30:00Z',turn_count:3,ended_at:null};
const options={language:'zh',now:new Date('2026-11-01T14:00:00Z')};
test('session uses Shanghai date, topic and rounds without exposing its database ID',()=>{
  assert.equal(labels.label(session,'推荐一部科幻电影',options),'今天 20:30 · 科幻电影推荐 · 3轮');
  assert.equal(labels.label({...session,ended_at:'2026-11-01T13:00:00Z'},'推荐喜剧',options),'今天 20:30 · 喜剧电影推荐 · 3轮 · 已结束');
});
test('today and yesterday use Shanghai midnight, including year boundaries',()=>{
  const opts={language:'zh',now:new Date('2027-01-01T00:00:00+08:00')};
  assert.equal(labels.when('2026-12-31T15:50:00Z',opts),'昨天 23:50');
  assert.equal(labels.when('2026-12-31T16:00:00Z',opts),'今天 00:00');
  assert.equal(labels.when('2025-10-01T08:30:00Z',opts),'2025年10月1日 16:30');
});
test('topic skips greetings, excludes rejected genres and preserves a quoted title',()=>{
  assert.equal(labels.preview([{role:'user',text:'你好！'},{role:'assistant',text:'恐怖片'},{role:'user',text:'我想看喜剧，不要恐怖'}]),'我想看喜剧，不要恐怖');
  assert.equal(labels.topic('我想看喜剧，不要恐怖',{language:'zh'}),'喜剧电影推荐');
  assert.equal(labels.topic('推荐类似《星际穿越》的电影',{language:'zh'}),'《星际穿越》相关电影');
  assert.equal(labels.topic('',{language:'zh',turns:0}),'新对话');
  assert.equal(labels.topic('你好',{language:'zh',turns:1}),'电影交流');
});
test('English labels reflect the selected interface language',()=>{
  assert.equal(labels.label(session,'想看科幻电影',{...options,language:'en'}),'Today 20:30 · Science fiction picks · 3 turns');
});
test('session label API has a read-only user-scoped contract',async()=>{
  let call;
  const api=new Backend4({fetcher:async(url,request)=>{call={url,request};return new Response(JSON.stringify({labels:[{session_id:50,preview:'科幻电影'}]}));}});
  assert.equal((await api.sessionLabels(7)).labels[0].preview,'科幻电影');
  assert.match(call.url,/\/sessions\/labels\?user_id=7$/);assert.equal(call.request.method,'GET');assert.equal(call.request.body,undefined);
});
test('session labels reject malformed and repeated identities',async()=>{
  for(const data of [{labels:[{session_id:50,preview:5}]},{labels:[{session_id:50,preview:'a'},{session_id:50,preview:'b'}]}]){
    const api=new Backend4({fetcher:async()=>new Response(JSON.stringify(data))});
    await assert.rejects(api.sessionLabels(7),e=>e.code==='invalid_response');
  }
});
