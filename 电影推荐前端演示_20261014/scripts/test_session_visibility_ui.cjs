// Browser behavior uses controlled HTTP; backend persistence is tested separately.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {harness,idle,send}=require('./test_backend4_ui.cjs'),f=require('./backend4-fixtures.cjs');
const out=path.resolve(__dirname,'../outputs/session_visibility_20261030');fs.mkdirSync(out,{recursive:true});
const writes=x=>x.calls.filter(c=>!['GET','OPTIONS'].includes(c.method));
const openHistory=async page=>{await page.click('[data-action="history"]');await page.locator('#history').waitFor();};
(async()=>{
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});let count=0;
 async function scenario(name,fn){const x=await harness(browser,{existing:true});try{await fn(x);count++;console.log('PASS '+name);}finally{await x.close();}}
 try{
  await scenario('hide current session persists across reload and restores the saved draft without lifecycle or chat writes',async x=>{
   const {page,s}=x;await page.fill('#backend-message','Saved unsent draft');const original=structuredClone(s.sessions);
   await openHistory(page);await page.click('[data-hide-session4="72"]');await idle(page);
   assert.equal(await page.inputValue('#backend-session'),'');assert.equal(await page.locator('#backend-message').isDisabled(),true);
   assert.equal(await page.locator('[data-b4-session="72"]').count(),0);assert.deepEqual(s.sessions,original);
   assert.deepEqual(writes(x).map(c=>c.p),['/api/v1/sessions/72/hide']);
   await page.reload();await idle(page);assert.equal(await page.locator('#backend-session option[value="72"]').count(),0);
   await openHistory(page);await page.click('[data-b4="hidden-sessions"]');await page.locator('[data-restore-session4="72"]').waitFor();
   await page.screenshot({path:path.join(out,'hidden-sessions-desktop.png')});
   await page.click('[data-restore-session4="72"]');await idle(page);await page.locator('#modal').waitFor();assert.match(await page.locator('#modal').innerText(),/No hidden sessions/);
   await page.keyboard.press('Escape');await page.click('[data-b4-session="72"]');await idle(page);
   assert.equal(await page.inputValue('#backend-message'),'Saved unsent draft');assert.deepEqual(s.sessions,original);
   assert.deepEqual(writes(x).map(c=>c.p),['/api/v1/sessions/72/hide','/api/v1/sessions/72/restore']);
  });
  await scenario('hide another session preserves the current session and its draft',async x=>{
   x.s.sessions.push(f.session(15002,71));await x.page.click('#backend-refresh');await idle(x.page);
   await x.page.fill('#backend-message','Keep current draft');await openHistory(x.page);await x.page.click('[data-hide-session4="71"]');await idle(x.page);
   assert.equal(await x.page.inputValue('#backend-session'),'72');assert.equal(await x.page.inputValue('#backend-message'),'Keep current draft');
   assert.equal(await x.page.locator('[data-b4-session="71"]').count(),0);assert.equal(x.s.sessions.length,2);
  });
  await scenario('failed hide leaves the visible session and saved data intact',async x=>{
   x.s.failVisibility=true;await openHistory(x.page);await x.page.click('[data-hide-session4="72"]');await idle(x.page);
   assert.equal(await x.page.locator('[data-b4-session="72"]').count(),1);assert.equal(await x.page.inputValue('#backend-session'),'72');assert.equal(x.s.hiddenSessions,undefined);
  });
  await scenario('an unconfirmed chat cannot be hidden and the original request remains stored',async x=>{
   x.s.chatMode='network-before';await send(x.page,'Pending original');await idle(x.page);await openHistory(x.page);
   assert.equal(await x.page.locator('[data-hide-session4="72"]').isDisabled(),true);
   assert.equal(writes(x).filter(c=>c.p.endsWith('/hide')).length,0);assert.equal(await x.page.evaluate(()=>Object.keys(localStorage).some(k=>k.endsWith('chat:72'))),true);
  });
  await scenario('lost hide receipt is resolved by a read after refresh without repeating a chat or ending it',async x=>{
   x.s.loseVisibility=true;await openHistory(x.page);await x.page.click('[data-hide-session4="72"]');await idle(x.page);
   await x.page.reload();await idle(x.page);assert.equal(await x.page.inputValue('#backend-session'),'');assert.equal(await x.page.locator('[data-b4-session="72"]').count(),0);
   assert.deepEqual(writes(x).map(c=>c.p),['/api/v1/sessions/72/hide']);assert.equal(x.s.sessions[0].ended_at,null);
  });
  await scenario('narrow-screen hidden-session controls stay in view and keyboard restore returns the session',async x=>{
   await x.page.setViewportSize({width:375,height:812});await openHistory(x.page);await x.page.click('[data-hide-session4="72"]');await idle(x.page);
   await openHistory(x.page);await x.page.click('[data-b4="hidden-sessions"]');const restore=x.page.locator('[data-restore-session4="72"]');await restore.waitFor();
   await restore.scrollIntoViewIfNeeded();await x.page.screenshot({path:path.join(out,'hidden-sessions-mobile.png')});
   assert.equal(await x.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);const box=await restore.boundingBox();assert.ok(box.width>=44&&box.height>=44);
   await restore.focus();await x.page.keyboard.press('Enter');await idle(x.page);assert.equal(await x.page.locator('#backend-session option[value="72"]').count(),1);
  });
  console.log(`Session visibility browser tests: ${count}/${count} passed.`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
