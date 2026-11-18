// Browser interactions against a deterministic HTTP fixture; no external model calls.
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const f=require('./backend4-fixtures.cjs'),frontend=path.resolve(__dirname,'../frontend');
const prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8002')}:15002:`;
async function harness(browser,options={}){
 const context=await browser.newContext({viewport:{width:1440,height:1100}}),page=await context.newPage(),calls=[],errors=[];
 const state={value:'none',version:0,receipts:new Map(),legacy:false,scope:['self'],lose:false,conflict:false,failRead:false,...options};
 page.on('pageerror',e=>errors.push(e.message));
 await context.addInitScript(({prefix})=>{
  localStorage.setItem('yingji:ui-language','en');localStorage.setItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user','15002');localStorage.setItem(prefix+'session','72');
 },{prefix});
 await context.route('http://127.0.0.1:8765/**',async route=>{
  const p=new URL(route.request().url()).pathname,file=path.resolve(frontend,p==='/'?'index.html':p.replace('/static/',''));
  if(!file.startsWith(frontend+path.sep)||!fs.existsSync(file))return route.fulfill({status:404});
  return route.fulfill({body:fs.readFileSync(file),contentType:({'.js':'application/javascript','.html':'text/html','.css':'text/css','.png':'image/png'})[path.extname(file)]||'application/octet-stream'});
 });
 await context.route('http://127.0.0.1:8002/**',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname,body=req.postDataJSON();
  calls.push({p,method:req.method(),body});
  const json=(v,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(v)});
  if(p==='/api/v1/health')return json({status:'ok',dependency_mode:'real'});
  if(p==='/api/v1/sessions')return json({sessions:[f.session()]});
  if(p==='/api/v1/sessions/72/messages')return json({messages:[f.history()]});
  if(p==='/api/v1/users/15002/memories')return json({memories:[]});
  if(p==='/api/v1/recommendation-feedback/capabilities')return json({version:'recommendation-feedback-v1',minimum_genre_films:3,reversible:true,no_memory_reads_feedback:false});
  const model={version:'recommendation-feedback-v1',subjects:state.scope,count:state.value==='none'?0:1,revision:state.version,accepted_ids:state.value==='accepted'?[8]:[],rejected_ids:state.value==='not_interested'?[8]:[],genre_counts:{},genre_weights:{}};
  if(p==='/api/v1/users/15002/recommendation-feedback'){
   if(req.method()==='GET'){
    if(state.failRead)return json({code:'service_unavailable',message:'Unavailable'},503);
    if(state.legacy)state.scope=url.searchParams.get('subjects').split(',');
    return json({version:'recommendation-feedback-v1',user_id:15002,session_id:72,model,items:[{turn_id:1,movie_id:8,subjects:state.scope,legacy:state.legacy,value:state.value,version:state.version,updated_at:null}]});
   }
   if(state.receipts.has(body.request_id))return json(state.receipts.get(body.request_id));
   if(state.conflict){state.conflict=false;state.value='not_interested';state.version++;return json({code:'feedback_version_conflict',message:'Changed'},409);}
   assert.deepEqual(body.subjects,state.scope);assert.equal(body.version,state.version);
   state.value=body.action==='clear'?'none':body.action;state.version++;
   const result={...body,user_id:15002,value:state.value,version:state.version,updated_at:f.stamp,model:{...model,count:state.value==='none'?0:1,revision:state.version,accepted_ids:state.value==='accepted'?[8]:[],rejected_ids:state.value==='not_interested'?[8]:[]}};delete result.action;
   state.receipts.set(body.request_id,result);
   if(state.lose){state.lose=false;return route.abort('failed');}return json(result);
  }
  return json({code:'not_found',message:'Not found'},404);
 });
 await page.goto('http://127.0.0.1:8765/');
 await page.locator('.recommend-panel [data-feedback-action="accepted"]:enabled').waitFor();
 return {context,page,calls,errors,state};
}
const posts=x=>x.calls.filter(c=>c.method==='POST');
const accepted=x=>x.page.locator('.recommend-panel [data-feedback-action="accepted"]');
const rejected=x=>x.page.locator('.recommend-panel [data-feedback-action="not_interested"]');
async function waitState(locator,value){await locator.locator(`xpath=self::*[@aria-pressed="${value}" and not(@disabled)]`).waitFor();}
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});let count=0;
 try{
  const x=await harness(browser);
  await accepted(x).click();await waitState(accepted(x),'true');
  assert.equal(posts(x).length,1);assert.equal(await x.page.locator('[data-feedback-action="accepted"][aria-pressed="true"]').count(),2);
  await x.page.reload();await waitState(accepted(x),'true');assert.equal(posts(x).length,1);count++;
  await rejected(x).click();await waitState(rejected(x),'true');
  await x.page.locator('.recommend-panel [data-feedback-action="clear"]').click();await waitState(accepted(x),'false');
  assert.equal(x.state.value,'none');assert.equal(posts(x).length,3);assert.deepEqual(x.errors,[]);count++;
  await x.context.close();
  const lost=await harness(browser,{lose:true});await accepted(lost).click();
  await lost.page.locator('[data-feedback-retry]:enabled').waitFor();
  const original=posts(lost)[0].body;
  assert.equal(await accepted(lost).isDisabled(),true);
  await lost.page.evaluate(prefix=>localStorage.removeItem(prefix+'session'),prefix);
  await lost.page.reload();await lost.page.locator('[data-feedback-retry]:enabled').waitFor();assert.equal(posts(lost).length,1);
  await lost.page.click('[data-feedback-retry]');await lost.page.waitForFunction(prefix=>localStorage.getItem(prefix+'feedback-input')===null,prefix);
  await lost.page.selectOption('#backend-session','72');await waitState(accepted(lost),'true');
  assert.equal(posts(lost).length,2);assert.deepEqual(posts(lost)[1].body,original);assert.equal(lost.state.receipts.size,1);
  assert.equal(await lost.page.evaluate(prefix=>localStorage.getItem(prefix+'feedback-input'),prefix),null);
  assert.deepEqual(lost.errors,[]);count++;await lost.context.close();
  const conflict=await harness(browser,{conflict:true});await accepted(conflict).click();await waitState(rejected(conflict),'true');
  assert.equal(posts(conflict).length,1);assert.equal(conflict.state.value,'not_interested');assert.equal(await conflict.page.locator('[data-feedback-retry]').count(),0);
  assert.deepEqual(conflict.errors,[]);count++;await conflict.context.close();
  const legacy=await harness(browser,{legacy:true});
  await legacy.page.locator('.recommend-panel [data-feedback-scope]').selectOption('partner');await accepted(legacy).locator('xpath=self::*[not(@disabled)]').waitFor();
  await accepted(legacy).click();await waitState(accepted(legacy),'true');assert.deepEqual(posts(legacy)[0].body.subjects,['partner']);
  legacy.state.failRead=true;await legacy.page.reload();await legacy.page.locator('[data-feedback-refresh]:enabled').waitFor();
  assert.equal(await legacy.page.locator('[data-feedback-action]').count(),0);assert.equal(posts(legacy).length,1);assert.deepEqual(legacy.errors,[]);count++;await legacy.context.close();
  console.log(JSON.stringify({feedback_browser_checks:count,status:'passed'}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
