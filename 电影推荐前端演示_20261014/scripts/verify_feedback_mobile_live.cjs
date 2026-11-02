// Read-only follow-up screenshot with the mobile recommendation tab open.
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const out=path.resolve(__dirname,'../outputs/recommendation_feedback_20261031');
(async()=>{
 const live=JSON.parse(fs.readFileSync(path.join(out,'live-ui.json'),'utf8')),uid=live.user_id,sid=live.session_id;
 const prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8002')}:${uid}:`;
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage(),writes=[];
  page.on('request',r=>{if(r.method()==='POST')writes.push(r.url());});
  await context.addInitScript(({uid,sid,prefix})=>{
   localStorage.setItem('yingji:ui-language','zh');localStorage.setItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user',String(uid));localStorage.setItem(prefix+'session',String(sid));
  },{uid,sid,prefix});
  await page.goto('http://127.0.0.1:8765/');await page.locator('.recommend-panel [data-feedback-action]').first().waitFor({state:'attached'});
  await page.locator('[data-mobile="recommend"]').click();
  const buttons=page.locator('.recommend-panel [data-feedback-action]');await buttons.first().waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  for(const button of await buttons.all()){const bounds=await button.boundingBox();assert.ok(bounds&&bounds.height>=44&&bounds.width>=44);}
  await page.screenshot({path:path.join(out,'feedback-mobile-picks.png'),fullPage:true});assert.deepEqual(writes,[]);
  live.mobile_feedback_visible=true;live.mobile_feedback_targets_at_least_44px=true;fs.writeFileSync(path.join(out,'live-ui.json'),JSON.stringify(live,null,2));
  console.log(JSON.stringify({mobile_feedback:'passed',buttons:await buttons.count(),writes:0}));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
