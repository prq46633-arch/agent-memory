// Real local HTTP/browser checks. No request interception or substituted responses.
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {Backend4}=require('../frontend/api-client.js');
const out=process.env.LIVE_OUTPUT||path.resolve('local-real/live-checks');
fs.mkdirSync(out,{recursive:true});
const result={date:new Date().toISOString(),transport:'real HTTP/browser; no interception',checks:[],page_errors:[],observations:{}};
const api=new Backend4(),uid=2026102907,front='http://127.0.0.1:8765';
let browser,context,page,sid,lastBody,lastResult;
async function check(name,fn){try{await fn();result.checks.push({name,status:'passed'});console.log('PASS '+name);}catch(e){result.checks.push({name,status:'failed',error:e.message});throw e;}finally{save();}}
function save(){fs.writeFileSync(path.join(out,'live-results.json'),JSON.stringify(result,null,2));}
async function json(url,method='GET',body){const r=await fetch(front+url,{method,headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})});assert.ok(r.ok,await r.clone().text());return r.json();}
async function idle(){await page.locator('[data-b4="new"]:enabled').waitFor();}
(async()=>{
 try{
  await check('current demo and backend Mock health, served assets match working files',async()=>{
   assert.equal((await api.health()).dependency_mode,'mock');assert.equal((await json('/api/health')).mode,'demo');
   for(const name of ['api-client.js','app.js','backend4-ui.js','ui-shell.js','history-window.js'])assert.equal(await (await fetch(front+'/static/'+name)).text(),fs.readFileSync(path.join(__dirname,'../frontend',name),'utf8'));
  });
  await check('create real isolated test session and seed 45 actual Mock chat turns',async()=>{
   sid=(await api.create({user_id:uid,request_id:crypto.randomUUID()})).session_id;
   for(let i=0;i<45;i++){lastBody={user_id:uid,session_id:sid,request_id:crypto.randomUUID(),strategy:['no','all','selective'][i%3],message:'联调合成消息 '+i};lastResult=await api.chat(lastBody);assert.equal(lastResult.strategy,lastBody.strategy);}
   assert.equal((await api.messages(uid,sid,{last_n:20})).messages.length,40);
  });
  await check('actual completed replay, fingerprint conflict, invalid strategy and missing session',async()=>{
   assert.deepEqual(await api.chat(lastBody),lastResult);
   await assert.rejects(api.chat({...lastBody,message:'同ID不同内容'}),e=>e.status===409&&e.code==='request_conflict'&&!!e.message);
   const bad=await fetch('http://127.0.0.1:8000/api/v1/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...lastBody,request_id:crypto.randomUUID(),strategy:'invalid'})});assert.equal(bad.status,400);assert.equal((await bad.json()).code,'invalid_strategy');
   await assert.rejects(api.session(uid,2147483647),e=>e.status===404&&e.code==='session_not_found');assert.equal((await api.session(uid,sid)).turn_count,45);
  });
  browser=await chromium.launch({headless:true,...(process.env.BROWSER_CHANNEL?{channel:process.env.BROWSER_CHANNEL}:{})});
  context=await browser.newContext({viewport:{width:1440,height:1000}});page=await context.newPage();page.on('pageerror',e=>result.page_errors.push(e.message));
  await context.addInitScript(({uid,sid})=>{if(localStorage.getItem('live:init'))return;const prefix='yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8000')+':';localStorage.setItem('yingji:mode','backend4');localStorage.setItem(prefix+'user',String(uid));localStorage.setItem(prefix+uid+':session',JSON.stringify(sid));localStorage.setItem('live:init','1');},{uid,sid});
  await page.goto(front);await idle();
  await check('backend4 shared illustrated shell and recent 20 turns in the real browser',async()=>{
   for(const selector of ['.page-head','.orbit-porthole','.chat-layout','.conversation','.recommend-panel'])assert.equal(await page.locator(selector).count(),1);
   assert.equal(await page.locator('[data-history-turn]').count(),40);assert.equal(await page.locator('[data-history-turn="1"]').count(),0);
   await page.screenshot({path:path.join(out,'backend4-desktop.png'),fullPage:true});
  });
  await check('chat has one POST plus two GETs and clears only its acknowledged pending',async()=>{
   const calls=[];const observe=r=>{if(r.url().startsWith('http://127.0.0.1:8000/api/v1/'))calls.push({method:r.method(),url:r.url()});};page.on('request',observe);
   await page.fill('#backend-message','这一轮换成All策略');await page.selectOption('#backend-strategy','all');await page.click('#backend-chat .send');await page.locator('#backend-message:enabled').waitFor();page.off('request',observe);
   assert.equal(calls.filter(c=>c.method==='POST').length,1);assert.equal(calls.filter(c=>c.method==='GET').length,2);result.observations.chat_requests=calls;
   assert.equal(await page.locator('section.backend-warning').count(),0);assert.equal((await api.session(uid,sid)).turn_count,46);
  });
  await check('real history expansion and full download keep DOM bounded',async()=>{
   await page.click('[data-b4="more"]');await idle();assert.equal(await page.locator('[data-history-turn]').count(),80);
   const [download]=await Promise.all([page.waitForEvent('download'),page.click('[data-b4="export-history"]')]);await idle();
   const data=JSON.parse(fs.readFileSync(await download.path(),'utf8'));assert.equal(data.messages.length,92);assert.equal(await page.locator('[data-history-turn]').count(),80);
  });
  await check('history drawer and help use the common controls',async()=>{
   await page.click('[data-action="history"]');assert.ok((await page.locator('#history').innerText()).includes('Session '+sid));await page.click('[data-action="close-history"]');
   await page.click('#about');assert.ok((await page.locator('#modal').innerText()).includes('pending requests'));await page.click('[data-action="close"]');
  });
  await check('backend4 mobile, landscape, enlarged text and reduced motion',async()=>{
   for(const v of [{width:375,height:812},{width:812,height:375}]){await page.setViewportSize(v);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));}
   await page.setViewportSize({width:375,height:812});await page.click('[data-mobile="recommend"]');await page.screenshot({path:path.join(out,'backend4-mobile.png'),fullPage:true});await page.click('[data-mobile="chat"]');
   await page.addStyleTag({content:'body {font-size:20px}'});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await page.emulateMedia({reducedMotion:'reduce'});await page.waitForFunction(()=>document.body.dataset.motion==='off');
  });
  await check('demo retains illustrated welcome, actual recommendation and avatar',async()=>{
   const fresh=await json('/api/v1/demo/sessions','POST',{});
   await page.evaluate(id=>{localStorage.setItem('yingji:demo:user','demo');localStorage.setItem('yingji:demo:session:demo',id);},fresh.id);
   await page.setViewportSize({width:1440,height:1000});await page.selectOption('#mode-select','demo');await page.locator('#message-input').waitFor();assert.equal(await page.locator('.orbit-welcome-guide').count(),1);
   await page.screenshot({path:path.join(out,'demo-desktop.png'),fullPage:true});await page.fill('#message-input','我喜欢科幻片，推荐电影');await page.click('#chat-form .send');await page.locator('.recommend-panel .feature-card').first().waitFor();assert.equal(await page.locator('section.backend-warning').count(),0);
   await page.click('.orbit-avatar-trigger');await page.locator('#avatar-picker[open]').waitFor();await page.keyboard.press('Escape');
  });
  await check('demo library, posters, want-to-watch and memory entry remain functional',async()=>{
   await page.click('[data-page="library"]');assert.equal(await page.locator('.feature-card').count(),12);assert.ok(await page.locator('.poster img').first().evaluate(img=>img.complete&&img.naturalWidth>0));
   const title=await page.locator('.feature-card h3').first().innerText();await page.locator('.feature-card').first().locator('[data-feedback="wants"]').click();await page.waitForFunction(()=>!document.querySelector('[data-feedback="wants"]')?.disabled);
   await page.click('[data-page="watch"]');await page.click('[data-watch="wants"]');assert.ok((await page.locator('#view').innerText()).includes(title));
   await page.click('[data-page="memory"]');await page.click('[data-action="add-memory"]');assert.equal(await page.locator('#extract-form').count(),1);await page.keyboard.press('Escape');
  });
  await check('demo actual 25-turn history returns bounded suffix and complete export',async()=>{
   const s=await json('/api/v1/guest/sessions','POST',{});
   // 25 actual requests suffice to verify the new live suffix path (1000 rows are separately tested in temporary SQL).
   for(let i=0;i<25;i++)await json('/api/v1/guest/sessions/'+s.id+'/messages','POST',{content:'推荐电影 '+i,request_id:crypto.randomUUID()});
   const limited=await json('/api/v1/guest/sessions/'+s.id+'?last_n=20'),all=await json('/api/v1/guest/sessions/'+s.id);assert.equal(limited.messages.length,40);assert.equal(limited.has_more,true);assert.equal(all.messages.length,50);
  });
  await check('ended backend session stays readable and test browser has no JavaScript errors',async()=>{
   await api.end(uid,sid);assert.equal((await api.messages(uid,sid,{last_n:20})).messages.length,40);assert.deepEqual(result.page_errors,[]);
  });
  await check('actual browser four-field memory edit and soft delete preserve backend history',async()=>{
   // Only the official launcher's synthetic user fixture in this isolated Mock DB is mutated.
   const fixtureUser=15002,fixture=(await api.memories(fixtureUser)).memories[0];assert.ok(fixture,'Start a fresh isolated Mock with --seed-demo-memories');
   const session=await api.create({user_id:fixtureUser,request_id:crypto.randomUUID()});await api.chat({user_id:fixtureUser,session_id:session.session_id,request_id:crypto.randomUUID(),strategy:'all',message:'记忆编辑与软删除联调'});
   const before=await api.messages(fixtureUser,session.session_id);
   await page.selectOption('#mode-select','backend4');await idle();await page.fill('#backend-user',String(fixtureUser));await page.click('#backend-user-form button');await idle();await page.click('[data-page="memory"]');assert.equal(await page.locator('.statistics .stat').count(),4);
   await page.click(`[data-edit4="${fixture.memory_id}"]`);await page.selectOption('[name="sentiment"]','like');await page.selectOption('[name="seen"]','no');await page.selectOption('[name="layer"]','long');await page.fill('[name="confidence"]','0.85');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});await idle();
   const edited=(await api.memories(fixtureUser)).memories.find(m=>m.memory_id===fixture.memory_id);for(const [k,v] of Object.entries({sentiment:'like',seen:'no',layer:'long',confidence:0.85}))assert.equal(edited[k],v);
   await page.click(`[data-remove4="${fixture.memory_id}"]`);await page.click(`[data-delete4="${fixture.memory_id}"]`);await page.locator('#modal').waitFor({state:'hidden'});await idle();await page.selectOption('#backend-memory-status','deleted');await idle();assert.ok((await page.locator('.memory-grid').innerText()).includes('Soft-deleted'));
   assert.equal((await api.memories(fixtureUser,{status:'all'})).memories.find(m=>m.memory_id===fixture.memory_id).status,'deleted');assert.deepEqual(await api.messages(fixtureUser,session.session_id),before);assert.equal((await api.remove(fixtureUser,fixture.memory_id)).change,null);await api.end(fixtureUser,session.session_id);assert.deepEqual(result.page_errors,[]);
  });
 }finally{save();await browser?.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
