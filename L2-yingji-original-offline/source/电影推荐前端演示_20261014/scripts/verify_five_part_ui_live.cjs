// Actual frontend/backend GETs with an isolated browser and synthetic user only.
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const project=path.resolve(__dirname,'..'),out=path.join(project,'outputs/five_part_20261031');
(async()=>{
 const live=JSON.parse(fs.readFileSync(process.argv[2]||path.join(out,'live.json'),'utf8'));assert.equal(live.status,'passed');
 const suffix=process.argv[2]?'-final':'';
 const operation=live.operations.find(x=>x.path==='/chat'),body=operation.body;
 const prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8002')}:${live.user_id}:`;
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[],requests=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().startsWith('http://127.0.0.1:8002/'))requests.push({url:r.url(),method:r.method()});});
  await context.addInitScript(({body,prefix})=>{
   localStorage.setItem('yingji:ui-language','zh');localStorage.setItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user',String(body.user_id));
   localStorage.setItem(prefix+'session',String(body.session_id));localStorage.setItem(prefix+'chat:'+body.session_id,JSON.stringify(body));
   localStorage.setItem(prefix+'chat-meta:'+body.session_id,JSON.stringify({attempts:1,uncertain:true,error:{status:0,code:'network_error'}}));
  },{body,prefix});
  await page.goto('http://127.0.0.1:8765/');await page.locator('[data-b4="request-status"]:enabled').waitFor();
  await page.locator('[data-b4="request-status"]').click();await page.getByRole('heading',{name:'原请求状态'}).waitFor();
  assert.equal(await page.evaluate(({prefix,body})=>localStorage.getItem(prefix+'chat:'+body.session_id),{prefix,body}),null);
  await page.screenshot({path:path.join(out,'request-status-live'+suffix+'.png'),fullPage:true});
  await page.locator('[data-action="close"]').click();await page.locator('[data-page="memory"]').first().click();
  await page.locator('[data-memory-detail4]').first().click();await page.getByRole('heading',{name:'有效记忆状态'}).waitFor();
  await page.screenshot({path:path.join(out,'memory-evidence-live'+suffix+'.png'),fullPage:true});
  assert.deepEqual(errors,[]);assert.equal(requests.filter(r=>!['GET','OPTIONS'].includes(r.method)).length,0);
  const report={status:'passed',scope:'actual frontend and backend GET/CORS; isolated synthetic browser',user_id:live.user_id,
   request_recovered_without_resend:true,effective_evidence_shown:true,business_writes:0,page_errors:errors,build:await page.locator('html').getAttribute('data-app-build')};
  fs.writeFileSync(path.join(out,'live-ui'+suffix+'.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));await context.close();
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
