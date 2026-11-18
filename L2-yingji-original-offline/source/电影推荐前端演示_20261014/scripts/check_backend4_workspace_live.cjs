// Actual HTTP/CORS. Use a fresh, isolated official Mock server with its two seed memories.
// Never points at the real-model service; no request interception or synthetic responses.
const {chromium}=require('playwright'),{Backend4}=require('../frontend/api-client.js');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const origin=process.env.WORKSPACE_MOCK_ORIGIN||'http://127.0.0.1:8003',front='http://127.0.0.1:8765',uid=15002;
const out=process.env.WORKSPACE_LIVE_OUTPUT;
assert.equal(process.env.WORKSPACE_WRITE_TEST,'isolated-mock','Explicit isolated Mock test configuration required');
assert.ok(out&&!fs.existsSync(out),'Use a new output directory');fs.mkdirSync(out,{recursive:true});
const api=new Backend4({origin}),result={date:new Date().toISOString(),transport:'actual HTTP/browser/CORS; no interception or substituted responses',origin,mode:'mock',new_llm_calls:0,checks:[],page_errors:[]};
let browser,page,context,sid,mid,beforeDelete;
const save=()=>fs.writeFileSync(path.join(out,'results.json'),JSON.stringify(result,null,2));
async function check(name,fn){try{await fn();result.checks.push({name,status:'passed'});console.log('PASS '+name);}catch(e){result.checks.push({name,status:'failed',error:e.message});throw e;}finally{save();}}
const idle=()=>page.locator('[data-b4="new"]:enabled').waitFor();
async function exported(selector){const [d]=await Promise.all([page.waitForEvent('download'),page.click(selector)]);return JSON.parse(fs.readFileSync(await d.path(),'utf8'));}
const close=async()=>{await page.keyboard.press('Escape');await page.locator('#modal').waitFor({state:'hidden'});};
(async()=>{
 try{
  await check('isolated official Mock fixture and current served workspace assets',async()=>{
   assert.equal((await api.health()).dependency_mode,'mock');const memories=(await api.memories(uid)).memories;assert.equal(memories.length,2);assert.ok(memories.every(m=>m.layer==='long'&&m.status==='active'));
   const sessions=(await api.sessions(uid)).sessions;assert.equal(sessions.length,1);assert.equal(sessions[0].ended_at,null);assert.equal(sessions[0].turn_count,0);sid=sessions[0].session_id;mid=memories[0].memory_id;
   for(const name of ['backend4-ui.js','backend4-presentation.js','style.css'])assert.equal(await(await fetch(front+'/static/'+name)).text(),fs.readFileSync(path.join(__dirname,'../frontend',name),'utf8'));
  });
  browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'msedge',headless:true});context=await browser.newContext({viewport:{width:1440,height:1000}});page=await context.newPage();page.on('pageerror',e=>result.page_errors.push(e.message));
  await context.addInitScript(({origin,uid,sid})=>{if(localStorage.getItem('workspace-live:init'))return;const prefix='yingji:backend4:'+encodeURIComponent(origin)+':';localStorage.setItem('yingji:mode','backend4');localStorage.setItem('yingji:backend4:origin',origin);localStorage.setItem(prefix+'user',String(uid));localStorage.setItem(prefix+uid+':session',String(sid));localStorage.setItem('workspace-live:init','1');},{origin,uid,sid});
  await page.goto(front);await idle();
  await check('actual memory filters, search, snapshot export and responsive controls',async()=>{
   await page.click('[data-page="memory"]');await page.selectOption('#backend-memory-layer','long');await idle();await page.selectOption('#backend-memory-about','self');await idle();assert.equal(await page.locator('[data-memory-card]').count(),2);
   await page.fill('#backend-memory-search',String(mid));const snapshot=await exported('[data-b4="export-memories"]');assert.equal(snapshot.filters.layer,'long');assert.equal(snapshot.filters.about,'self');assert.ok(snapshot.memories.some(m=>m.memory_id===mid));
   await page.click('[data-b4="reset-filters"]');await idle();await page.screenshot({path:path.join(out,'mock-memory-desktop.png'),fullPage:true});
  });
  await check('actual Mock chat writes a confirmed receipt and visual execution states',async()=>{
   await page.click('[data-page="chat"]');await page.selectOption('#backend-strategy','all');await page.fill('#backend-message','Workspace integration check');await page.click('#backend-chat .send');await page.locator('#backend-message:enabled').waitFor();assert.equal((await api.messages(uid,sid)).messages.length,2);
   await page.click('[data-b4="activity"]');const activity=await exported('#modal [data-b4="export-activity"]');assert.equal(activity.chat.length,1);assert.equal(activity.pending.length,0);assert.equal(activity.chat[0].status,'success');assert.equal(activity.chat[0].strategy,'all');await close();
  });
  await check('actual four-field PATCH sends the user reason and persists a short-term preference',async()=>{
   await page.click('[data-page="memory"]');await page.click(`[data-edit4="${mid}"]`);await page.selectOption('[name="layer"]','short');await page.fill('[name="confidence"]','0.8');await page.fill('[name="reason"]','Workspace actual HTTP correction');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});await idle();
   const m=(await api.memories(uid)).memories.find(m=>m.memory_id===mid);assert.equal(m.layer,'short');assert.equal(m.confidence,.8);
   await page.click('[data-b4="activity"]');const activity=await exported('#modal [data-b4="export-activity"]');assert.equal(activity.mutations.length,1);assert.equal(activity.mutations[0].result.change.reason,'Workspace actual HTTP correction');assert.equal(Object.keys(activity.mutations[0].result.change).length,8);await close();
  });
  await check('actual end session expires the short memory and displays five-field changes',async()=>{
   await page.click('[data-b4="end"]');await idle();assert.ok((await api.session(uid,sid)).ended_at);const expired=(await api.memories(uid,{status:'expired'})).memories;assert.ok(expired.some(m=>m.memory_id===mid));
   await page.click('[data-b4="activity"]');const activity=await exported('#modal [data-b4="export-activity"]');assert.equal(activity.ends.length,1);assert.ok(activity.ends[0].changes.some(c=>c.memory_id===mid&&c.after?.status==='expired'));assert.ok(activity.ends[0].changes.every(c=>Object.keys(c).length===5));await close();beforeDelete=await api.messages(uid,sid);
  });
  await check('actual DELETE of expired memory records the reason without removing history',async()=>{
   await page.selectOption('#backend-memory-status','expired');await idle();await page.click(`[data-remove4="${mid}"]`);await page.fill('#backend-delete-reason','Workspace expired-memory cleanup');await page.click(`[data-delete4="${mid}"]`);await page.locator('#modal').waitFor({state:'hidden'});await idle();
   assert.ok((await api.memories(uid,{status:'deleted'})).memories.some(m=>m.memory_id===mid));assert.deepEqual(await api.messages(uid,sid),beforeDelete);
   await page.click('[data-b4="activity"]');const activity=await exported('#modal [data-b4="export-activity"]');assert.equal(activity.mutations.length,2);assert.equal(activity.mutations[1].result.change.before.status,'expired');assert.equal(activity.mutations[1].result.change.after.status,'deleted');assert.equal(activity.mutations[1].result.change.reason,'Workspace expired-memory cleanup');await page.screenshot({path:path.join(out,'mock-activity-desktop.png'),fullPage:true});await close();
  });
  await check('reload restores receipts; dedicated session GET and original history remain available',async()=>{
   await page.reload();await idle();await page.click('[data-b4="inspect-session"]');assert.ok((await page.locator('#modal').innerText()).includes('Ended'));await close();
   await page.click('[data-b4="activity"]');assert.ok((await page.locator('#modal').innerText()).includes('Memory operations · 2'));const activity=await exported('#modal [data-b4="export-activity"]');assert.equal(activity.chat.length,1);assert.equal(activity.ends.length,1);await close();
   assert.equal(await page.locator('#backend-message').isDisabled(),true);
  });
  await check('new session uses actual backend ID; capabilities and mobile screens fit',async()=>{
   await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();assert.notEqual(Number(await page.inputValue('#backend-session')),sid);
   await page.click('[data-page="memory"]');await page.selectOption('#backend-memory-status','all');await idle();
   for(const width of [375,768,1024,1440]){await page.setViewportSize({width,height:1000});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);}
   await page.setViewportSize({width:375,height:900});await page.screenshot({path:path.join(out,'mock-memory-mobile.png'),fullPage:true});await page.click('[data-b4="capabilities"]');assert.ok(await page.locator('#modal').evaluate(el=>el.scrollWidth<=el.clientWidth+1));await page.screenshot({path:path.join(out,'mock-capabilities-mobile.png'),fullPage:true});await close();assert.deepEqual(result.page_errors,[]);
  });
  console.log(`Actual isolated Mock workspace: ${result.checks.length}/${result.checks.length} checks passed; no LLM calls.`);
 }finally{save();await browser?.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
