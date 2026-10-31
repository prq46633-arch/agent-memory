// Read-only checks against the actual frontend and real backend; no model calls.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const origin='http://127.0.0.1:8002',front='http://127.0.0.1:8765',uid=20261030095348;
const out=path.resolve(__dirname,'../outputs/real_only_20261031');fs.mkdirSync(out,{recursive:true});
const account=`yingji:backend4:${encodeURIComponent(origin)}:user`,prefix=`yingji:backend4:${encodeURIComponent(origin)}:${uid}:`;
(async()=>{
 const health=await (await fetch(origin+'/api/v1/health')).json();assert.equal(health.dependency_mode,'real');
 const sessions=await (await fetch(origin+`/api/v1/sessions?user_id=${uid}`)).json();assert.ok(sessions.sessions.length);
 const sid=sessions.sessions[0].session_id;
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'}),checks=[];
 async function context(){
  const c=await browser.newContext();await c.addInitScript(({uid,sid,account,prefix})=>{
   if(localStorage.getItem('real-only-smoke'))return;
   localStorage.setItem('yingji:mode','demo');localStorage.setItem('yingji:backend4:origin','http://127.0.0.1:8000');
   localStorage.setItem('yingji:ui-language','en');localStorage.setItem(account,String(uid));
   localStorage.setItem(prefix+'session',JSON.stringify(sid));localStorage.setItem(prefix+'draft:'+sid,JSON.stringify('Keep the real draft'));
   localStorage.setItem('yingji:demo:session:demo','keep-old-demo-data');localStorage.setItem('real-only-smoke','yes');
  },{uid,sid,account,prefix});return c;
 }
 try{
  const c=await context(),page=await c.newPage(),errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>requests.push({url:r.url(),method:r.method()}));
  await page.goto(front);await page.locator('#view[aria-busy="false"]').waitFor();await page.waitForFunction(()=>document.querySelector('.subbar').textContent.includes('Real dependencies'));
  assert.equal(await page.locator('#mode-select,#user-select,#backend-origin-form').count(),0);
  assert.equal(await page.inputValue('#backend-user'),String(uid));assert.equal(await page.inputValue('#backend-message'),'Keep the real draft');
  assert.ok(requests.some(r=>r.url.startsWith(origin+'/api/v1/')));assert.ok(!requests.some(r=>r.url.includes(':8000/')||r.url.includes('/static/app.js')||r.url.includes('/static/demo-copy.js')||r.url.includes('/static/storage-migration.js')));
  await page.click('[data-page="memory"]');await page.locator('#backend-memory-search').waitFor();assert.ok(await page.locator('[data-memory-card]').count()||await page.locator('.backend-memory-card').count());
  await page.click('[data-page="watch"]');await page.locator('.viewing-page').waitFor();
  await page.click('[data-page="chat"]');await page.reload();await page.locator('#view[aria-busy="false"]').waitFor();assert.equal(await page.inputValue('#backend-message'),'Keep the real draft');
  for(const width of [375,1440]){await page.setViewportSize({width,height:1000});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(out,`real-only-${width}.png`),fullPage:true});}
  assert.equal(await page.evaluate(()=>localStorage.getItem('yingji:mode')),'demo');assert.equal(await page.evaluate(()=>localStorage.getItem('yingji:demo:session:demo')),'keep-old-demo-data');
  assert.ok(!requests.some(r=>!['GET','HEAD','OPTIONS'].includes(r.method)));assert.deepEqual(errors,[]);
  checks.push({name:'actual_real_backend_history_memory_viewing_and_reload',passed:true,requests:requests.filter(r=>r.url.includes('/api/'))});await c.close();
  for(const failure of ['network','mock']){
   const blocked=await context(),p=await blocked.newPage(),calls=[];
   await blocked.route(origin+'/**',async route=>{calls.push(route.request().url());assert.equal(new URL(route.request().url()).pathname,'/api/v1/health');if(failure==='network')return route.abort('failed');return route.fulfill({contentType:'application/json',body:JSON.stringify({status:'ok',dependency_mode:'mock'})});});
   await p.goto(front);await p.locator('#view[aria-busy="false"]').waitFor();await p.waitForFunction(()=>document.querySelector('#backend-notice').textContent.length>0);
   assert.equal(await p.locator('[data-b4="new"]').isDisabled(),true);assert.equal(await p.locator('[data-b4="recommend"]').isDisabled(),true);
   assert.equal(await p.locator('[data-b4="connect-real"],#mode-select').count(),0);assert.equal(calls.length,1);
   checks.push({name:failure+'_blocks_business_requests_without_demo_fallback',passed:true});await blocked.close();
  }
  const removed=await fetch(front+'/api/v1/demo/state');assert.equal(removed.status,404);
  const report={status:'passed',frontend:front,backend:origin,user_id:uid,session_id:sid,checks,no_business_writes:true,no_model_calls:true,demo_api_status:removed.status};
  fs.writeFileSync(path.join(out,'live-verification.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({status:'passed',checks:checks.length,no_business_writes:true,no_model_calls:true}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
