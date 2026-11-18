// Real HTTP/browser checks. No routes are intercepted or fulfilled by test doubles.
// Run against an isolated demo database: LIVE_DEMO_ALLOW_WRITES=1 is required.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {chromium}=require('playwright');
const origin='http://127.0.0.1:8765',backend='http://127.0.0.1:8000',frontend=path.resolve(__dirname,'../frontend');
const out=path.resolve(process.env.LIVE_REPORT_DIR||path.join(__dirname,'../docs/live-integration'));
const report={created_at:new Date().toISOString(),frontend:origin,backend,network_interception:false,checks:[],backend_business_status:'not_run'};
async function check(name,fn){try{await fn();report.checks.push({name,status:'passed'});console.log('PASS '+name);}catch(e){report.checks.push({name,status:'failed',error:e.message});console.error('FAIL '+name+': '+e.message);}}
async function http(url,method='GET',body){const r=await fetch(url,{method,headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout(5000),...(body===undefined?{}:{body:JSON.stringify(body)})});const raw=await r.text();let data;try{data=JSON.parse(raw);}catch{data=raw;}return {status:r.status,data};}
async function demo(p,method='GET',body){const r=await http(origin+p,method,body);assert.equal(r.status,200,JSON.stringify(r));return r.data;}
const hash=v=>crypto.createHash('sha256').update(v).digest('hex');
(async()=>{
 fs.mkdirSync(out,{recursive:true});
 await check('8765 serves the current branch files byte-for-byte',async()=>{
   for(const file of ['index.html','api-client.js','backend4-ui.js','orbit-avatars.js']){const r=await fetch(origin+(file==='index.html'?'/':'/static/'+file));assert.equal(r.status,200);assert.equal(hash(Buffer.from(await r.arrayBuffer())),hash(fs.readFileSync(path.join(frontend,file))));}
 });
 await check('real demo HTTP health',async()=>{const h=await demo('/api/health');assert.equal(h.mode,'demo');assert.equal(h.status,'ok');});
 if(process.env.LIVE_DEMO_ALLOW_WRITES!=='1')throw Error('Set LIVE_DEMO_ALLOW_WRITES=1 only after starting the frontend with an isolated integration database.');
 let sid,mid;
 await check('real demo session, chat, recommendation and stable request replay',async()=>{
   const created=await demo('/api/v1/guest/sessions','POST',{});sid=created.id;
   const body={content:'我喜欢科幻片，推荐几部电影',request_id:crypto.randomUUID()},url=`/api/v1/guest/sessions/${sid}/messages`;
   const first=await demo(url,'POST',body),again=await demo(url,'POST',body);assert.ok(first.recommendations.length>0);assert.deepEqual(first,again);
   const history=await demo(`/api/v1/guest/sessions/${sid}`);assert.equal(history.messages.length,2);
 });
 await check('real demo memory pause/resume and cross-user ownership',async()=>{
   const state=await demo('/api/v1/guest/state');mid=state.memories.find(m=>m.kind==='preference'&&m.status==='active').id;
   await demo('/api/v1/guest/memories/'+mid,'PATCH',{status:'paused'});await demo('/api/v1/guest/memories/'+mid,'PATCH',{status:'active'});
   assert.equal((await http(origin+'/api/v1/demo/sessions/'+sid)).status,404);
   assert.equal((await http(origin+'/api/v1/demo/memories/'+mid,'PATCH',{status:'paused'})).status,404);
 });
 await check('real demo text extraction preview and save',async()=>{
   const content='我喜欢动画片',before=(await demo('/api/v1/guest/state')).memories.length;
   const preview=await demo('/api/v1/guest/memories/extract','POST',{session_id:sid,content});assert.ok(preview.facts.length>0);
   assert.equal((await demo('/api/v1/guest/state')).memories.length,before);
   await demo('/api/v1/guest/memories/batch','POST',{session_id:sid,source:content,facts:preview.facts});assert.ok((await demo('/api/v1/guest/state')).memories.some(m=>m.kind==='preference'&&m.target==='动画'&&m.status==='active'));
 });
 await check('real demo explicit memory/session deletion preserves saved facts',async()=>{
   await demo('/api/v1/guest/memories/'+mid,'DELETE');const before=(await demo('/api/v1/guest/state')).memories.length;
   await demo('/api/v1/guest/sessions/'+sid,'DELETE');assert.equal((await http(origin+'/api/v1/guest/sessions/'+sid)).status,404);
   assert.equal((await demo('/api/v1/guest/state')).memories.length,before);
 });
 try{const r=await http(backend+'/api/v1/health');report.backend_health=r;report.backend_business_status=r.status===200?'available_not_yet_tested':'blocked';if(r.status!==200)throw Error(JSON.stringify(r));}
 catch(e){report.backend_business_status='blocked';report.checks.push({name:'real backend4 HTTP/CORS/business integration',status:'blocked',error:'8000 unavailable: '+e.message});console.log('BLOCKED backend4 service unavailable; no substitute server started.');}
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
 try{
   const context=await browser.newContext(),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
   await check('real browser demo chat, movie cards, posters and watch list',async()=>{
     await page.goto(origin);await page.locator('#message-input').waitFor();await page.fill('#message-input','我喜欢科幻片，推荐几部电影');await page.click('#chat-form button.send');
     await page.locator('.feature-card').first().waitFor();await page.locator('#message-input:enabled').waitFor();
     await page.click('[data-page="library"]');await page.locator('.feature-card').first().waitFor();assert.ok(await page.locator('.poster img').first().evaluate(img=>img.complete&&img.naturalWidth>0));
     await page.locator('[data-feedback="wants"]').first().click();await page.locator('[data-feedback="wants"]:enabled').first().waitFor();
     await page.click('[data-page="watch"]');await page.click('[data-watch="wants"]');await page.locator('.feature-card').first().waitFor();
     await page.screenshot({path:path.join(out,'demo-live.png'),fullPage:true});
   });
   await check('real browser demo avatar saving and motion preference',async()=>{
     await page.click('.orbit-avatar-trigger');await page.click('.avatar-option:has(input[value="fox"])');await page.click('.avatar-form button[type="submit"]');await page.locator('#avatar-picker').waitFor({state:'hidden'});
     assert.equal(await page.evaluate(()=>localStorage.getItem('yingji:demo:demo:avatar')),'fox');await page.click('.orbit-motion-toggle');assert.equal(await page.locator('body').getAttribute('data-motion'),'off');
   });
   await check('real browser backend4 user identity and mode isolation',async()=>{
     await page.selectOption('#mode-select','backend4');await page.locator('#backend-user').waitFor();await page.fill('#backend-user','15002');await page.click('#backend-user-form button');await page.locator('.orbit-avatar-trigger').waitFor();
     assert.equal(await page.locator('#backend-session').inputValue(),'');assert.equal(await page.locator('[data-receipt]').count(),0);
     assert.equal(await page.locator('[data-page="library"]').isDisabled(),true);assert.equal(await page.locator('[data-page="watch"]').isDisabled(),true);
   });
   if(report.backend_business_status==='blocked')await check('real browser unavailable backend shows unknown mode and disables writes',async()=>{
     await page.waitForFunction(()=>document.querySelector('#backend-notice').textContent.includes('network_error'));
     assert.ok((await page.locator('.subbar').innerText()).includes('Unknown'));assert.equal(await page.locator('[data-b4="new"]').isDisabled(),true);assert.equal(await page.locator('#backend-message').isDisabled(),true);
     await page.screenshot({path:path.join(out,'backend4-unavailable-live.png'),fullPage:true});
   });
   await check('real browser backend4 avatar saves without demo-only callbacks',async()=>{
     await page.click('.orbit-avatar-trigger');await page.click('.avatar-option:has(input[value="cat"])');await page.click('.avatar-form button[type="submit"]');await page.locator('#avatar-picker').waitFor({state:'hidden'});
     assert.ok((await page.locator('#backend-notice').innerText()).includes('Astro Cat'));assert.equal(await page.evaluate(()=>localStorage.getItem('yingji:demo:demo:avatar')),'fox');
   });
   await check('real browser responsive layout and return to demo state',async()=>{
     for(const viewport of [{width:375,height:812},{width:812,height:375}]){await page.setViewportSize(viewport);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));}
     await page.selectOption('#mode-select','demo');await page.waitForFunction(()=>document.body.dataset.mode==='demo');await page.locator('.orbit-avatar-trigger').waitFor();await page.click('[data-page="chat"]');await page.locator('#message-input').waitFor();assert.equal(await page.locator('body').getAttribute('data-motion'),'off');assert.ok((await page.locator('.orbit-avatar-trigger').getAttribute('aria-label')).includes('Ember'));
   });
   await check('no browser JavaScript errors in actual pages',async()=>assert.deepEqual(errors,[]));
   report.browser_errors=errors;await context.close();
 }finally{await browser.close();}
 report.passed=report.checks.filter(c=>c.status==='passed').length;report.failed=report.checks.filter(c=>c.status==='failed').length;report.blocked=report.checks.filter(c=>c.status==='blocked').length;
 report.result=report.failed?'failed':report.blocked?'partial_backend_blocked':'frontend_checks_passed';fs.writeFileSync(path.join(out,'live-report.json'),JSON.stringify(report,null,2));
 console.log(JSON.stringify({passed:report.passed,failed:report.failed,blocked:report.blocked,report:path.join(out,'live-report.json')}));process.exitCode=report.failed?1:report.blocked?2:0;
})().catch(e=>{console.error(e);process.exitCode=1;});
