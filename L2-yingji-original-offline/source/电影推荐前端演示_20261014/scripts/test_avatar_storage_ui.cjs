// Isolated browser contexts and strict HTTP doubles; no real service data or model calls.
const {chromium}=require('playwright'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {harness,send,idle}=require('./test_backend4_ui.cjs');
const prefix=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8000')}:15002:`;
let passed=0;
async function pick(page,id){
  await page.locator('.orbit-avatar-trigger').click();
  await page.locator('#avatar-picker .avatar-option').filter({has:page.locator(`input[value="${id}"]`)}).click();
  assert.equal(await page.locator(`#avatar-picker input[value="${id}"]`).isChecked(),true);
  await page.getByRole('button',{name:'Use this avatar',exact:true}).click();
  await page.locator('#avatar-picker').waitFor({state:'hidden'});
}
(async()=>{
  const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
  try{
    const x=await harness(browser,{existing:true});
    try{
      for(const [id,name] of [['pioneer','Stella'],['captain','Atlas'],['companion','Echo'],['cat','Astro Cat'],['luna','Luna'],['nova','Nova'],['fox','Ember'],['rabbit','Moon Rabbit'],['owl','Night Owl'],['sprout','Sprout']]){
        await pick(x.page,id);await x.page.reload();await idle(x.page);
        assert.match(await x.page.locator('.orbit-avatar-trigger').getAttribute('aria-label'),new RegExp(name));
        assert.equal(await x.page.evaluate(prefix=>localStorage.getItem(prefix+'avatar'),prefix),id);
        assert.equal(await x.page.locator('#view [role="alert"]').count(),0);
        assert.equal(await x.page.inputValue('#backend-session'),'72');
        passed++;console.log(`PASS saved ${name} avatar survives backend4 reload`);
      }
      x.s.chatMode='network-before';await send(x.page,'  original uncertain message \n');
      await x.page.locator('[data-b4="check"]:enabled').waitFor();
      const writes=x.calls.filter(c=>c.method==='POST'),original=writes.find(c=>c.p==='/api/v1/chat').b;
      await pick(x.page,'companion');await x.page.reload();await idle(x.page);
      assert.equal(await x.page.locator('#backend-message').isDisabled(),true);
      assert.deepEqual(await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'chat:72')),prefix),original);
      await x.page.click('[data-b4="activity"]');
      await x.page.getByText('Original request and last error',{exact:true}).click();
      assert.ok((await x.page.locator('#modal').innerText()).includes(original.request_id));
      await x.page.keyboard.press('Escape');
      assert.equal(x.calls.filter(c=>c.method==='POST').length,writes.length);
      passed++;console.log('PASS Echo avatar, pending message and activity survive reload without resending');
      await x.page.selectOption('#mode-select','demo');await x.page.locator('#message-input').waitFor();
      await pick(x.page,'cat');await x.page.reload();await x.page.locator('#message-input').waitFor();
      assert.match(await x.page.locator('.orbit-avatar-trigger').getAttribute('aria-label'),/Astro Cat/);
      await x.page.selectOption('#mode-select','backend4');await idle(x.page);
      assert.match(await x.page.locator('.orbit-avatar-trigger').getAttribute('aria-label'),/Echo/);
      assert.deepEqual(await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'chat:72')),prefix),original);
      assert.equal(x.calls.filter(c=>c.p==='/api/v1/chat').length,1);
      passed++;console.log('PASS demo and backend4 preserve separate avatars and original pending IDs across mode changes');
      if(process.env.STARTUP_SCREENSHOT_DIR){
        fs.mkdirSync(process.env.STARTUP_SCREENSHOT_DIR,{recursive:true});
        await x.page.screenshot({path:path.join(process.env.STARTUP_SCREENSHOT_DIR,'echo-pending-reload.png'),fullPage:true});
      }
      assert.deepEqual(x.errors,[]);
    }finally{await x.close();}
    console.log(`Avatar storage browser contract doubles: ${passed}/${passed} checks passed. No real HTTP or LLM calls.`);
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
