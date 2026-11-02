const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const f=require('./backend4-fixtures.cjs'),frontend=path.resolve(__dirname,'../frontend');
const prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8002')}:15002:`;
const body={user_id:15002,session_id:72,request_id:'original',strategy:'selective',message:'Keep original message'};
async function harness(browser,status){
 const context=await browser.newContext(),page=await context.newPage(),calls=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await context.addInitScript(({prefix,body})=>{
  localStorage.setItem('yingji:ui-language','en');localStorage.setItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user','15002');
  localStorage.setItem(prefix+'session','72');localStorage.setItem(prefix+'chat:72',JSON.stringify(body));
  localStorage.setItem(prefix+'chat-meta:72',JSON.stringify({attempts:1,uncertain:true,error:{status:0,code:'network_error'}}));
 },{prefix,body});
 await context.route('http://127.0.0.1:8765/**',async route=>{
  const p=new URL(route.request().url()).pathname,file=path.resolve(frontend,p==='/'?'index.html':p.replace('/static/',''));
  if(!file.startsWith(frontend+path.sep)||!fs.existsSync(file))return route.fulfill({status:404});
  return route.fulfill({body:fs.readFileSync(file),contentType:({'.js':'application/javascript','.html':'text/html','.css':'text/css','.png':'image/png'})[path.extname(file)]||'application/octet-stream'});
 });
 await context.route('http://127.0.0.1:8002/**',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;calls.push({p,method:req.method()});
  const json=(v,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(v)});
  if(p==='/api/v1/health')return json({status:'ok',dependency_mode:'real'});
  if(p==='/api/v1/sessions')return json({sessions:[f.session()]});
  if(p==='/api/v1/sessions/72/messages')return json({messages:[]});
  if(p==='/api/v1/users/15002/memories')return json({memories:[f.memory()]});
  if(p==='/api/v1/users/15002/memory-facts')return json({user_id:15002,session_id:72,facts:[{memory_id:3,active_for_session:true,hard_negative:false,seen_exclusion:false,evidence:{evidence:'Synthetic evidence'}}]});
  if(p==='/api/v1/users/15002/requests/original'){
   if(status==='missing')return json({code:'request_not_found',message:'request_not_found'},404);
   return json({user_id:15002,session_id:72,request_id:'original',turn_id:1,status,
    response:status==='completed'?f.chat(body):null,automatic_retry_allowed:false,
    stages:[{stage:'extraction',status:'confirmed',duration_ms:12,error_code:null}]});
  }
  return json({code:'not_found',message:'not_found'},404);
 });
 await page.goto('http://127.0.0.1:8765/');await page.locator('[data-b4="request-status"]:enabled').waitFor();
 return {context,page,calls,errors};
}
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});let count=0;
 try{
  for(const status of ['completed','in_progress','failed','missing']){
   const x=await harness(browser,status);await x.page.click('[data-b4="request-status"]');
   if(status==='missing')await x.page.locator('#backend-notice').filter({hasText:'request_not_found'}).waitFor();
   else await x.page.getByRole('heading',{name:'Original request status'}).waitFor();
   const pending=await x.page.evaluate(prefix=>localStorage.getItem(prefix+'chat:72'),prefix);
   assert.equal(pending===null,status==='completed');assert.equal(x.calls.filter(c=>c.method==='POST').length,0);
   if(status==='completed')assert.equal((await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'result:original')),prefix)).request_id,'original');
   if(status==='failed'){await x.page.locator('[data-action="close"]').click();await x.page.locator('[data-b4="review-failed"]:enabled').first().waitFor();}
   assert.deepEqual(x.errors,[]);await x.context.close();console.log('PASS read-only request lookup '+status);count++;
  }
  const x=await harness(browser,'in_progress');
  await x.page.evaluate(()=>document.querySelector('[data-memory-detail4]')?.click());
  if(await x.page.locator('#modal[open]').count())await x.page.getByRole('heading',{name:'Effective memory status'}).waitFor();
  else {await x.page.locator('[data-page="memory"]').first().click();await x.page.locator('[data-memory-detail4]').first().click();await x.page.getByRole('heading',{name:'Effective memory status'}).waitFor();}
  assert.ok((await x.page.locator('#modal-content').innerText()).includes('Synthetic evidence'));
  assert.deepEqual(x.errors,[]);await x.context.close();console.log('PASS effective memory evidence shown');count++;
  console.log(count+' request/effective-state UI scenarios passed');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
