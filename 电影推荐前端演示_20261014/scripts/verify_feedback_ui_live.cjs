// Actual UI/CORS writes; only the fresh synthetic account from live.json is used.
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const out=path.resolve(__dirname,'../outputs/recommendation_feedback_20261031');
(async()=>{
 const artifact=path.join(out,'live-ui.json');if(fs.existsSync(artifact))throw Error('Existing verification must not be replayed');
 const live=JSON.parse(fs.readFileSync(path.join(out,'live.json'),'utf8'));assert.equal(live.status,'passed');
 const uid=live.user_id,sid=live.ui_session_id,prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8002')}:${uid}:`;
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const context=await browser.newContext({viewport:{width:1440,height:1100}}),page=await context.newPage(),errors=[],writes=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.method()==='POST')writes.push({url:r.url(),body:r.postDataJSON()});});
  await context.addInitScript(({uid,sid,prefix})=>{
   localStorage.setItem('yingji:ui-language','zh');localStorage.setItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user',String(uid));localStorage.setItem(prefix+'session',String(sid));
  },{uid,sid,prefix});
  await page.goto('http://127.0.0.1:8765/');
  const accept=page.locator('.recommend-panel [data-feedback-action="accepted"]').first();await accept.locator('xpath=self::*[not(@disabled)]').waitFor();
  const mid=Number(await accept.getAttribute('data-feedback-movie'));
  const target=action=>page.locator(`.recommend-panel [data-feedback-movie="${mid}"][data-feedback-action="${action}"]`);
  await accept.click();await target('accepted').locator('xpath=self::*[@aria-pressed="true" and not(@disabled)]').waitFor();
  await target('not_interested').click();await target('not_interested').locator('xpath=self::*[@aria-pressed="true" and not(@disabled)]').waitFor();
  await page.screenshot({path:path.join(out,'feedback-desktop.png'),fullPage:true});
  await page.reload();await target('not_interested').locator('xpath=self::*[@aria-pressed="true" and not(@disabled)]').waitFor();
  await target('clear').click();await target('accepted').locator('xpath=self::*[@aria-pressed="false" and not(@disabled)]').waitFor();
  assert.equal(await target('clear').count(),0);
  await page.setViewportSize({width:390,height:844});
  await page.locator('[data-mobile="recommend"]').click();
  assert.equal(await target('accepted').isVisible(),true);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await page.screenshot({path:path.join(out,'feedback-mobile.png'),fullPage:true});
  assert.equal(writes.length,3);assert.deepEqual(writes.map(x=>x.body.action),['accepted','not_interested','clear']);
  assert.ok(writes.every(x=>x.url===`http://127.0.0.1:8002/api/v1/users/${uid}/recommendation-feedback`&&x.body.session_id===sid&&x.body.movie_id===mid));
  assert.deepEqual(errors,[]);assert.equal(await page.evaluate(prefix=>localStorage.getItem(prefix+'feedback-input'),prefix),null);
  const result={status:'passed',scope:'actual frontend/backend/CORS writes with synthetic user',user_id:uid,session_id:sid,movie_id:mid,business_writes:writes.length,actions:writes.map(x=>x.body.action),refresh_restores_feedback:true,undo_confirmed:true,mobile_no_horizontal_overflow:true,page_errors:errors,build:await page.locator('html').getAttribute('data-app-build')};
  fs.writeFileSync(artifact,JSON.stringify(result,null,2));console.log(JSON.stringify(result));await context.close();
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
