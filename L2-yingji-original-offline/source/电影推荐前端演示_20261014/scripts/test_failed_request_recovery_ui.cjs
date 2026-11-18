// Isolated browser contract tests; all HTTP responses are controlled doubles.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {harness,send,idle}=require('./test_backend4_ui.cjs');
const f=require('./backend4-fixtures.cjs');
const prefix='yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':15002:';
const writes=x=>x.calls.filter(call=>call.method==='POST');
const chats=x=>x.calls.filter(call=>call.p==='/api/v1/chat');
async function fail(x,error={status:500,code:'chat_turn_failed'}){
  x.s.chatError=error;await send(x.page,'  保留原始失败消息\n不得重发  ');
  await x.page.locator('.backend-composer-lock').waitFor();await idle(x.page);
  return chats(x).at(-1).b;
}
async function confirm(page){await page.click('#backend-archive-failure button[type="submit"]');await idle(page);}
async function stored(page,key){return page.evaluate(key=>JSON.parse(localStorage.getItem(key)),prefix+key);}
async function screenshot(page,name){if(process.env.RECOVERY_TEST_OUTPUT){fs.mkdirSync(process.env.RECOVERY_TEST_OUTPUT,{recursive:true});await page.screenshot({path:path.join(process.env.RECOVERY_TEST_OUTPUT,name+'.png'),fullPage:true});}}
(async()=>{
  const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});let count=0;
  async function scenario(name,fn){const x=await harness(browser,{existing:true});try{await fn(x);count++;console.log('PASS '+name);}finally{await x.close();}}
  try{
    await scenario('same-user new conversation offers review; cancel retains pending without any write',async x=>{
      const original=await fail(x),before=writes(x).length;
      await x.page.click('[data-b4="new"]');await x.page.locator('#backend-archive-failure').waitFor();
      assert.equal(await x.page.locator('#backend-message').isDisabled(),true);assert.ok((await x.page.locator('#modal').textContent()).includes(original.message));
      await x.page.click('#backend-archive-failure [data-action="close"]');await idle(x.page);
      assert.equal(writes(x).length,before);assert.deepEqual(await stored(x.page,'chat:72'),original);assert.equal(await stored(x.page,'archived-failure:'+original.request_id),null);
    });
    await scenario('explicit archive retains evidence and starts a writable session for the same user without replay',async x=>{
      const original=await fail(x);x.s.history.get(72).push(f.history({session_id:72,message_id:1,turn_id:1,role:'user',text:original.message,strategy:null,snapshot_status:'missing',recommendations:null}));
      await x.page.click('.backend-composer-lock [data-b4="review-failed"]');await screenshot(x.page,'review-desktop');await confirm(x.page);
      assert.equal(await x.page.inputValue('#backend-session'),'73');assert.equal(await x.page.inputValue('#backend-user'),'15002');assert.equal(await x.page.locator('#backend-message').isDisabled(),false);assert.equal(await x.page.inputValue('#backend-message'),'');
      assert.equal(chats(x).length,1);assert.equal(x.s.sessions.find(s=>s.session_id===72).ended_at,f.stamp);await screenshot(x.page,'recovered-desktop');
      const record=await stored(x.page,'archived-failure:'+original.request_id);assert.deepEqual(record.body,original);assert.equal(record.meta.error.code,'chat_turn_failed');assert.equal(await stored(x.page,'chat:72'),null);
      await x.page.reload();await idle(x.page);assert.equal(await x.page.inputValue('#backend-session'),'73');assert.equal(chats(x).length,1);
      await x.page.click('[data-b4="activity"]');await idle(x.page);assert.ok((await x.page.locator('#modal').innerText()).includes('Archived failed requests · 1'));
      const [download]=await Promise.all([x.page.waitForEvent('download'),x.page.click('#modal [data-b4="export-pending"]')]);
      const exported=JSON.parse(fs.readFileSync(await download.path(),'utf8'));assert.deepEqual(exported.requests,[]);assert.deepEqual(exported.archived_failures[0].body,original);
      await x.page.keyboard.press('Escape');await x.page.selectOption('#backend-session','72');await idle(x.page);
      assert.equal(await x.page.locator('#backend-message').isDisabled(),true);assert.ok((await x.page.locator('#messages').textContent()).includes(original.message));
    });
    await scenario('network failures keep their lock and expose no archive action',async x=>{
      x.s.chatMode='network-before';await send(x.page,'unknown network outcome');await x.page.locator('[data-b4="retry"]:enabled').waitFor();
      const original=chats(x)[0].b,before=writes(x).length;assert.equal(await x.page.locator('[data-b4="review-failed"]').count(),0);
      await x.page.click('[data-b4="new"]');await idle(x.page);assert.equal(await x.page.locator('#backend-archive-failure').count(),0);
      assert.equal(writes(x).length,before);assert.deepEqual(await stored(x.page,'chat:72'),original);assert.equal(await x.page.locator('#backend-message').isDisabled(),true);
    });
    await scenario('generic 500 and recovery-required errors cannot be archived',async x=>{
      await fail(x,{status:503,code:'registration_unknown'});assert.equal(await x.page.locator('[data-b4="review-failed"]').count(),0);
      await x.page.click('[data-b4="activity"]');await idle(x.page);assert.equal(await x.page.locator('[data-review-failed]').count(),0);assert.equal(chats(x).length,1);
    });
    await scenario('quota failure leaves original pending and sends no end/create request',async x=>{
      const original=await fail(x),before=writes(x).length;
      await x.page.evaluate(()=>{const set=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(k.includes('archived-failure:'))throw Error('quota');return set.call(this,k,v);};});
      await x.page.click('.backend-composer-lock [data-b4="review-failed"]');await confirm(x.page);
      assert.ok((await x.page.locator('#modal').innerText()).includes('quota'));assert.equal(writes(x).length,before);assert.deepEqual(await stored(x.page,'chat:72'),original);assert.equal(await x.page.locator('#backend-message').isDisabled(),true);
    });
    await scenario('end failure after archival keeps old session read-only and can continue later without chat replay',async x=>{
      const original=await fail(x);x.s.failEnd=true;
      await x.page.click('.backend-composer-lock [data-b4="review-failed"]');await confirm(x.page);
      assert.equal(await x.page.locator('#backend-message').isDisabled(),true);assert.equal(await x.page.inputValue('#backend-session'),'72');assert.equal(await stored(x.page,'chat:72'),null);assert.ok(await stored(x.page,'end:72'));
      assert.ok((await x.page.locator('.backend-composer-lock').innerText()).includes('Failure archived'));
      x.s.failEnd=false;await x.page.click('[data-b4="new"]');await x.page.locator('#backend-message:enabled').waitFor();
      assert.equal(await x.page.inputValue('#backend-session'),'73');assert.equal(chats(x).length,1);assert.deepEqual((await stored(x.page,'archived-failure:'+original.request_id)).body,original);
    });
    await scenario('lost creation receipt retains and reuses the creation ID without making another session',async x=>{
      await fail(x);x.s.loseCreate=true;await x.page.click('.backend-composer-lock [data-b4="review-failed"]');await confirm(x.page);
      const create=await stored(x.page,'create');assert.ok(create);assert.equal(await x.page.locator('#backend-message').isDisabled(),true);
      await x.page.reload();await idle(x.page);await x.page.click('[data-b4="new"]');await x.page.locator('#backend-message:enabled').waitFor();
      const creates=x.calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST');assert.equal(creates.length,2);assert.deepEqual(creates[0].b,creates[1].b);assert.equal(x.s.sessions.length,2);assert.equal(chats(x).length,1);
    });
    await scenario('activity offers the same reviewed recovery path and works on a narrow screen',async x=>{
      await fail(x);await x.page.setViewportSize({width:375,height:812});await x.page.click('[data-b4="activity"]');await idle(x.page);
      await x.page.click('#modal [data-review-failed="72"]');await x.page.locator('#backend-archive-failure').waitFor();
      const submit=x.page.locator('#backend-archive-failure button[type="submit"]');await submit.scrollIntoViewIfNeeded();await screenshot(x.page,'review-mobile');await confirm(x.page);
      assert.equal(await x.page.locator('#backend-message').isDisabled(),false);assert.equal(await x.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);assert.equal(chats(x).length,1);
    });
    console.log(`Failed-request browser contract tests: ${count}/${count} passed.`);
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
