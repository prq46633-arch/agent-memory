// Real 8000 backend + real 8765 page. Requires the isolated, seeded Mock launcher.
// One explicitly labelled fault injection forwards a real POST, then drops its reply.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const {Backend4,response}=require('../frontend/api-client.js');
const base='http://127.0.0.1:8000',front='http://127.0.0.1:8765',api=new Backend4();
const out=path.resolve(process.env.LIVE_REPORT_DIR||path.join(__dirname,'../docs/live-integration'));
const report={created_at:new Date().toISOString(),backend:base,frontend:front,synthetic_http_responses:false,checks:[],requests:[],not_naturally_triggered:['partial_success','413 response_too_large','500 internal-error families','503 registration_unknown/service_unavailable'],fault_injection:'one real completed POST response is dropped; not a natural network outage'};
let memoryId,fixtureSid,sid,otherSid;
const uid=15002028,seedUid=15002;
async function check(name,fn){try{await fn();report.checks.push({name,status:'passed'});console.log('PASS '+name);}catch(e){report.checks.push({name,status:'failed',error:e.message});console.error('FAIL '+name+': '+e.message);}}
async function raw(p,method='GET',body,headers={}){
 const r=await fetch(base+p,{method,signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json',Origin:front,...headers},...(body===undefined?{}:{body:JSON.stringify(body)})});
 const text=await r.text();let data;try{data=JSON.parse(text);}catch{data=text;}
 report.requests.push({method,path:p,status:r.status,code:data?.code});return {status:r.status,data,headers:Object.fromEntries(r.headers)};
}
async function waitIdle(page){await page.locator('[data-b4="new"]:enabled').waitFor();}
(async()=>{
 fs.mkdirSync(out,{recursive:true});
 if(process.env.LIVE_BACKEND4_ALLOW_WRITES!=='1')throw Error('Use LIVE_BACKEND4_ALLOW_WRITES=1 only with an isolated seeded Mock database.');
 const h=await api.health();assert.equal(h.dependency_mode,'mock');
 await check('real Health and exact allowed-Origin CORS preflight',async()=>{
  const r=await raw('/api/v1/health');assert.equal(r.status,200);assert.equal(r.headers['access-control-allow-origin'],front);
  const pre=await raw('/api/v1/chat','OPTIONS',undefined,{'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type'});assert.equal(pre.status,200);assert.equal(pre.headers['access-control-allow-origin'],front);
  const denied=await raw('/api/v1/health','GET',undefined,{Origin:'http://localhost:8765'});assert.equal(denied.headers['access-control-allow-origin'],undefined);
 });
 await check('real session creation 201 then replay 200, actual integer session ID',async()=>{
  const body={user_id:uid,request_id:crypto.randomUUID()},first=await raw('/api/v1/sessions','POST',body),again=await raw('/api/v1/sessions','POST',body);assert.equal(first.status,201);assert.equal(again.status,200);response.session(first.data);assert.equal(again.data.session_id,first.data.session_id);sid=first.data.session_id;
  const detail=await api.session(uid,sid),list=await api.sessions(uid);assert.equal(detail.session_id,sid);assert.ok(list.sessions.some(s=>s.session_id===sid));
 });
 await check('real no/all/selective chat in one session, ordered six-key cards',async()=>{
  for(const strategy of ['no','all','selective']){
   const r=await api.chat({user_id:uid,session_id:sid,request_id:crypto.randomUUID(),strategy,message:'  我想看一部轻松的电影  '});assert.equal(r.strategy,strategy);assert.equal(r.session_id,sid);assert.equal(r.status,'success');assert.ok(r.recommendations.length>0);assert.equal(Object.keys(r.recommendations[0]).length,6);if(strategy==='no')assert.deepEqual(r.used_memory_ids,[]);
  }
 });
 await check('real completed chat replay is identical; changed payload produces 409 request_conflict',async()=>{
  const body={user_id:uid,session_id:sid,request_id:crypto.randomUUID(),strategy:'all',message:'推荐电影'},first=await api.chat(body),again=await api.chat(body);assert.deepEqual(again,first);
  const conflict=await raw('/api/v1/chat','POST',{...body,strategy:'no'});assert.equal(conflict.status,409);assert.equal(conflict.data.code,'request_conflict');
 });
 await check('real HistoryMessage has no request ID, five null states, text and top-level recommendations',async()=>{
  const full=await api.messages(uid,sid),last=await api.messages(uid,sid,{last_n:1});assert.equal(full.messages.length,8);assert.equal(last.messages.length,2);
  for(const m of full.messages){assert.equal(Object.keys(m).length,14);assert.ok(!Object.hasOwn(m,'request_id'));for(const k of ['status','recommendation_status','usage_feedback_status','write_status','failed_steps'])assert.equal(m[k],null);}
  assert.ok(full.messages.some(m=>m.role==='assistant'&&Array.isArray(m.recommendations)));
 });
 await check('real 400 identity/whitelist validation and 404 ownership errors',async()=>{
  for(const [body,code] of [[{user_id:'15002',request_id:'invalid-id-type'},'invalid_user_id'],[{user_id:true,request_id:'invalid-bool'},'invalid_user_id'],[{user_id:uid,request_id:'unknown-field',extra:1},'invalid_request']]){const r=await raw('/api/v1/sessions','POST',body);assert.equal(r.status,400);assert.equal(r.data.code,code);}
  const duplicate=await raw(`/api/v1/sessions?user_id=${uid}&user_id=${uid}`);assert.equal(duplicate.status,400);assert.equal(duplicate.data.code,'invalid_request');
  const other=await raw(`/api/v1/sessions/${sid}?user_id=15002`);assert.equal(other.status,404);assert.equal(other.data.code,'session_not_found');
 });
 await check('real end returns five-key differences; repeated end retains history and rejects new chat',async()=>{
  const ended=await api.end(uid,sid);assert.equal(ended.session_id,sid);for(const c of ended.changes)assert.equal(Object.keys(c).length,5);assert.deepEqual((await api.end(uid,sid)).changes,[]);assert.ok((await api.session(uid,sid)).ended_at);assert.equal((await api.messages(uid,sid)).messages.length,8);
  const r=await raw('/api/v1/chat','POST',{user_id:uid,session_id:sid,request_id:crypto.randomUUID(),strategy:'no',message:'结束后发送'});assert.equal(r.status,409);assert.equal(r.data.code,'session_ended');
  otherSid=(await api.create({user_id:uid,request_id:crypto.randomUUID()})).session_id;assert.notEqual(otherSid,sid);
 });
 await check('real seeded Memory/Log, four-field edit and same-value null change',async()=>{
  const memories=(await api.memories(seedUid,{status:'active'})).memories;assert.ok(memories.length>=1,'seed with --seed-demo-memories');const memory=memories.find(m=>m.type==='genre');memoryId=memory.memory_id;fixtureSid=memory.session_id;
  const fields={sentiment:'dislike',seen:'yes',layer:'short',confidence:.65},edited=await api.edit(seedUid,memoryId,fields,memory);assert.deepEqual(Object.fromEntries(Object.keys(fields).map(k=>[k,edited.memory[k]])),fields);assert.equal(Object.keys(edited.change).length,8);
  assert.equal((await api.edit(seedUid,memoryId,fields,edited.memory)).change,null);
  const restore=Object.fromEntries(['sentiment','seen','layer','confidence'].map(k=>[k,memory[k]]));await api.edit(seedUid,memoryId,restore,edited.memory);
 });
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
 try{
  const context=await browser.newContext(),page=await context.newPage(),errors=[],chatRequests=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url()===base+'/api/v1/chat'&&r.method()==='POST')chatRequests.push(r.postDataJSON());});
  await check('real browser 8765 → 8000 CORS, session restore/end/new sequence',async()=>{
   await page.goto(front);await page.locator('#message-input').waitFor();await page.selectOption('#mode-select','backend4');await page.locator('#backend-user').waitFor();await page.fill('#backend-user',String(seedUid));await page.click('#backend-user-form button');await waitIdle(page);
   await page.selectOption('#backend-session',String(fixtureSid));await waitIdle(page);await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();const current=Number(await page.locator('#backend-session').inputValue());assert.notEqual(current,fixtureSid);assert.ok((await api.session(seedUid,fixtureSid)).ended_at);report.browser_session_id=current;
  });
  await check('real browser all three strategies, cards/reasons and unknown historical execution states',async()=>{
   for(const strategy of ['no','all','selective']){await page.selectOption('#backend-strategy',strategy);await page.fill('#backend-message','推荐一部电影 '+strategy);await page.click('#backend-chat button');await page.locator('#backend-message:enabled').waitFor();}
   assert.deepEqual(chatRequests.slice(-3).map(b=>b.strategy),['no','all','selective']);assert.equal(await page.locator('[data-receipt]').count(),3);assert.ok((await page.locator('#messages').innerText()).includes('Execution status: Unknown'));assert.ok((await page.locator('#messages').innerText()).includes('演示推荐'));
   await page.screenshot({path:path.join(out,'backend4-real-chat.png'),fullPage:true});
  });
  await check('fault injection: actual completed POST reply dropped, refresh keeps pending, original-ID replay returns original result',async()=>{
   let actualResult;await page.route(base+'/api/v1/chat',async route=>{const r=await route.fetch();assert.equal(r.status(),200);actualResult=await r.json();await route.abort('failed');},{times:1});
   await page.fill('#backend-message','真实HTTP已执行，模拟响应丢失');await page.click('#backend-chat button');await page.locator('[data-b4="retry"]:enabled').waitFor();const original=chatRequests.at(-1);await page.selectOption('#backend-strategy','no');
   await page.reload();await page.locator('[data-b4="retry"]:enabled').waitFor();const before=chatRequests.length;await page.click('[data-b4="check"]');await waitIdle(page);assert.equal(chatRequests.length,before);assert.equal(await page.locator('#backend-message').isDisabled(),true);
   await page.click('[data-b4="retry"]');assert.equal(chatRequests.length,before);await page.click('[data-b4="confirm-retry"]');await page.locator('#backend-message:enabled').waitFor();assert.deepEqual(chatRequests.at(-1),original);
   const prefix=`yingji:backend4:${encodeURIComponent(base)}:${seedUid}:`,stored=await page.evaluate(({prefix,sid})=>JSON.parse(localStorage.getItem(prefix+'results:'+sid)),{prefix,sid:report.browser_session_id});assert.deepEqual(stored.find(r=>r.request_id===original.request_id),actualResult);
   assert.equal((await api.messages(seedUid,report.browser_session_id)).messages.length,8);report.dropped_response_request_id=original.request_id;
  });
  await check('real browser memory edit, soft delete, eight-key Log and preserved historical cards',async()=>{
   const before=await api.messages(seedUid,report.browser_session_id);await page.click('[data-page="memory"]');await page.click(`[data-edit4="${memoryId}"]`);await page.selectOption('[name="sentiment"]','neutral');await page.selectOption('[name="seen"]','no');await page.selectOption('[name="layer"]','long');await page.fill('[name="confidence"]','0.75');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});await waitIdle(page);
   const edited=(await api.memories(seedUid,{status:'all'})).memories.find(m=>m.memory_id===memoryId);assert.equal(edited.sentiment,'neutral');assert.equal(edited.confidence,.75);
   await page.click(`[data-remove4="${memoryId}"]`);await page.click(`[data-delete4="${memoryId}"]`);await page.locator('#modal').waitFor({state:'hidden'});await waitIdle(page);await page.selectOption('#backend-memory-status','deleted');await waitIdle(page);assert.ok((await page.locator('.memory-grid').innerText()).includes('deleted'));
   assert.deepEqual(await api.messages(seedUid,report.browser_session_id),before);const repeated=await api.remove(seedUid,memoryId);assert.equal(repeated.memory.status,'deleted');assert.equal(repeated.change,null);await page.screenshot({path:path.join(out,'backend4-real-memory.png'),fullPage:true});
  });
  await check('real browser backend avatar saves and ended session remains read-only after restore',async()=>{
   await page.click('.orbit-avatar-trigger');await page.click('.avatar-option:has(input[value="cat"])');await page.click('.avatar-form button[type="submit"]');await page.locator('#avatar-picker').waitFor({state:'hidden'});assert.ok((await page.locator('#backend-notice').innerText()).includes('Astro Cat'));
   await page.click('[data-page="chat"]');await page.click('[data-b4="end"]');await waitIdle(page);assert.equal(await page.locator('#backend-message').isDisabled(),true);await page.reload();await waitIdle(page);assert.equal(await page.locator('#backend-message').isDisabled(),true);assert.equal((await api.messages(seedUid,report.browser_session_id)).messages.length,8);
  });
  await check('real browser numeric-user isolation and demo restoration',async()=>{
   await page.fill('#backend-user',String(uid));await page.click('#backend-user-form button');await waitIdle(page);assert.equal(await page.locator('#backend-session').inputValue(),'');assert.equal(await page.locator('[data-receipt]').count(),0);
   await page.selectOption('#backend-session',String(otherSid));await page.locator('#backend-message:enabled').waitFor();assert.equal(await page.locator('#messages article').count(),0);
   await page.selectOption('#mode-select','demo');await page.waitForFunction(()=>document.body.dataset.mode==='demo');await page.click('[data-page="chat"]');await page.locator('#message-input').waitFor();assert.equal(await page.locator('[data-page="library"]').isDisabled(),false);
  });
  await check('no JavaScript errors with the real backend',async()=>assert.deepEqual(errors,[]));report.browser_errors=errors;await context.close();
 }finally{await browser.close();}
 report.passed=report.checks.filter(c=>c.status==='passed').length;report.failed=report.checks.filter(c=>c.status==='failed').length;report.result=report.failed?'failed':'passed_scoped_real_mock_integration';fs.writeFileSync(path.join(out,'backend4-live-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({passed:report.passed,failed:report.failed,report:path.join(out,'backend4-live-report.json')}));process.exitCode=report.failed?1:0;
})().catch(e=>{console.error(e);process.exitCode=1;});
