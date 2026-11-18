// Actual 8765 browser -> 8002 DeepSeek-bound backend. No request interception.
// Requires a completed evaluation report. Performs three explicit new chat turns.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright'),{Backend4}=require('../frontend/api-client.js');
const input=process.env.DEEPSEEK_EVALUATION,output=process.env.DEEPSEEK_LIVE_OUTPUT||path.resolve('local-real/deepseek-browser');
if(!input)throw Error('DEEPSEEK_EVALUATION is required');
fs.mkdirSync(output,{recursive:true});
const file=path.join(output,'results.json');if(fs.existsSync(file))throw Error('Choose a new output directory; never overwrite unresolved requests');
const evaluation=JSON.parse(fs.readFileSync(input,'utf8'));assert.equal(evaluation.status,'passed');
const baseline=evaluation.cases.find(c=>c.name==='positive_preference'&&c.strategy==='all'),uid=baseline.user_id;
const origin='http://127.0.0.1:8002',api=new Backend4({origin}),front='http://127.0.0.1:8765';
const report={date:new Date().toISOString(),transport:'actual browser and HTTP; no interception',origin,user_id:uid,status:'running',checks:[],chat_requests:[],responses:[],page_errors:[]};
let browser,page,sid;
function save(){fs.writeFileSync(file+'.tmp',JSON.stringify(report,null,2));fs.renameSync(file+'.tmp',file);}
async function check(name,fn){try{await fn();report.checks.push({name,status:'passed'});console.log('PASS '+name);}catch(e){report.checks.push({name,status:'failed',error:e.message});throw e;}finally{save();}}
async function idle(){await page.locator('[data-b4="new"]:enabled').waitFor();}
(async()=>{
 try{
  await check('real dependency service and original Mock both remain available',async()=>{assert.equal((await api.health()).dependency_mode,'real');assert.equal((await new Backend4().health()).dependency_mode,'mock');});
  browser=await chromium.launch({headless:true,...(process.env.BROWSER_CHANNEL?{channel:process.env.BROWSER_CHANNEL}:{})});
  const context=await browser.newContext({viewport:{width:1440,height:1000}});page=await context.newPage();page.on('pageerror',e=>{report.page_errors.push(e.message);save();});
  await context.addInitScript(({origin,uid,sid})=>{if(localStorage.getItem('real:init'))return;const p='yingji:backend4:'+encodeURIComponent(origin)+':';localStorage.setItem('yingji:mode','backend4');localStorage.setItem('yingji:backend4:origin',origin);localStorage.setItem(p+'user',String(uid));localStorage.setItem(p+uid+':session',JSON.stringify(sid));localStorage.setItem('real:init','1');},{origin,uid,sid:baseline.response.session_id});
  page.on('request',r=>{if(r.url()===origin+'/api/v1/chat'&&r.method()==='POST'){report.chat_requests.push(r.postDataJSON());save();}});
  await page.goto(front);await idle();
  await check('actual browser reads ended real history, unknown execution states and real memory',async()=>{
   assert.ok((await page.locator('.subbar').innerText()).includes('Real dependencies'));assert.equal(await page.locator('#backend-message').isDisabled(),true);assert.equal(await page.locator('.recommend-panel .feature-card').count(),3);
   await page.locator('.backend-status > summary').first().click();assert.ok((await page.locator('#messages').innerText()).includes('Execution status: Unknown'));
  });
  await check('new session gets a fresh backend ID and independent creation request',async()=>{
   await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();sid=Number(await page.locator('#backend-session').inputValue());assert.notEqual(sid,baseline.response.session_id);assert.ok(Number.isSafeInteger(sid)&&sid>0);report.session_id=sid;
  });
  for(const strategy of ['no','all','selective'])await check('actual same-session '+strategy+' chat, saved cards and cleared matching pending',async()=>{
   await page.selectOption('#backend-strategy',strategy);await page.fill('#backend-message','请按适用的电影口味推荐三部电影，并解释理由。');
   const responsePromise=page.waitForResponse(r=>r.url()===origin+'/api/v1/chat'&&r.request().method()==='POST',{timeout:910000});
   await page.click('#backend-chat .send');const http=await responsePromise,response=await http.json();report.responses.push(response);save();assert.equal(http.status(),200);assert.equal(response.status,'success');
   await page.locator('#backend-message:enabled').waitFor({timeout:30000});assert.equal(response.session_id,sid);assert.equal(response.strategy,strategy);
   const body=report.chat_requests.at(-1);assert.equal(body.request_id,response.request_id);assert.equal(body.strategy,strategy);
   if(strategy==='no')assert.deepEqual(response.used_memory_ids,[]);else assert.ok(response.used_memory_ids.some(id=>baseline.extracted_memories.some(m=>m.memory_id===id)));
   assert.equal(await page.locator('.recommend-panel .feature-card').count(),response.recommendations.length);assert.ok(response.recommendations.length>0);
   assert.equal(await page.locator('section.backend-warning').count(),0);assert.equal(await page.evaluate(({origin,uid,sid})=>localStorage.getItem('yingji:backend4:'+encodeURIComponent(origin)+':'+uid+':chat:'+sid),{origin,uid,sid}),null);
  });
  await check('refresh restores session, all three receipts and real extracted memory',async()=>{
   assert.equal(new Set(report.chat_requests.map(b=>b.request_id)).size,3);await page.reload();await idle();assert.equal(Number(await page.locator('#backend-session').inputValue()),sid);assert.equal(await page.locator('[data-receipt]').count(),3);
   assert.equal((await api.messages(uid,sid)).messages.length,6);await page.click('[data-page="memory"]');assert.ok((await page.locator('.memory-grid').innerText()).includes('sci-fi'));
   await page.screenshot({path:path.join(output,'real-memory.png'),fullPage:true});await page.click('[data-page="chat"]');await page.screenshot({path:path.join(output,'real-chat.png'),fullPage:true});
  });
  await check('mode switch preserves demo library and restores isolated real session',async()=>{
   await page.selectOption('#mode-select','demo');await page.locator('#message-input').waitFor();await page.click('[data-page="library"]');assert.equal(await page.locator('.feature-card').count(),12);
   await page.selectOption('#mode-select','backend4');await idle();assert.equal(Number(await page.locator('#backend-session').inputValue()),sid);assert.equal(await page.locator('[data-receipt]').count(),3);assert.ok((await page.locator('.subbar').innerText()).includes('Real dependencies'));
  });
  await check('ending real session retains history and no browser JavaScript errors',async()=>{
   await page.click('[data-b4="end"]');await idle();assert.equal(await page.locator('#backend-message').isDisabled(),true);assert.equal((await api.messages(uid,sid)).messages.length,6);assert.deepEqual(report.page_errors,[]);
  });
  report.status='passed';save();
 }catch(e){report.status='blocked';report.error=e.message;throw e;}
 finally{
  if(page&&!page.isClosed())try{report.remaining_pending=await page.evaluate(()=>Object.fromEntries(Object.entries(localStorage).filter(([k])=>/:(chat|create|end)(:|$)/.test(k))));}catch{}
  save();await browser?.close();
 }
})().catch(e=>{console.error(e.message);process.exitCode=1;});
