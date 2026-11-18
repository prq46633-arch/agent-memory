// UI localization only. Every network call is intercepted; no model is called.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {harness,send,idle}=require('./test_backend4_ui.cjs');
const out=path.resolve(__dirname,'../outputs/ui_language_20261030');fs.mkdirSync(out,{recursive:true});
const chats=x=>x.calls.filter(c=>c.p==='/api/v1/chat');
const waitLanguage=(page,value)=>page.waitForFunction(value=>document.documentElement.lang===value,value);
(async()=>{
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});let passed=0;
 const check=async(name,fn)=>{await fn();passed++;console.log('PASS '+name);};
 try{
  const x=await harness(browser,{existing:true,uiLanguage:'zh'}),{page,s}=x;
  await check('Chinese UI localizes navigation, controls and accessible names',async()=>{
   await waitLanguage(page,'zh-CN');assert.equal(await page.locator('#ui-language-select').inputValue(),'zh');
   assert.match(await page.locator('nav [data-page="chat"]').textContent(),/电影对话/);
   assert.match(await page.locator('#backend-refresh').textContent(),/刷新状态/);
   assert.equal(await page.locator('#backend-strategy option[value="no"]').textContent(),'无记忆');
   assert.equal(await page.locator('#ui-language-select').getAttribute('aria-label'),'界面语言');
  });
  await check('interface switch changes no requests and retains the draft verbatim',async()=>{
   await page.fill('#backend-message','  English input remains English.  ');const before=x.calls.length;
   await page.selectOption('#ui-language-select','en');await waitLanguage(page,'en');
   assert.equal(await page.locator('#backend-message').inputValue(),'  English input remains English.  ');
   assert.equal(x.calls.length,before);assert.match(await page.locator('#backend-refresh').textContent(),/Refresh status/);
   await page.selectOption('#ui-language-select','zh');await waitLanguage(page,'zh-CN');
  });
  await check('raw input and model text are never translated; request remains five fields',async()=>{
   s.reply='Save';
   await send(page,'Save');await idle(page);
   const sent=chats(x).at(-1).b;
   assert.deepEqual(Object.keys(sent).sort(),['message','request_id','session_id','strategy','user_id']);
   assert.equal(sent.message,'Save');
   await page.selectOption('#ui-language-select','en');await waitLanguage(page,'en');
   await page.selectOption('#ui-language-select','zh');await waitLanguage(page,'zh-CN');
   assert.equal(await page.locator('.assistant-text').last().textContent(),'Save');
   assert.equal(await page.locator('.msg.user .bubble').last().textContent(),'Save');
  });
  await check('Chinese recommendation controls preserve canonical genre values and raw notes',async()=>{
   await page.click('[data-b4="recommend"]');await page.locator('#backend-recommend').waitFor();
   await page.selectOption('#recommend-genre','Sci-Fi');await page.fill('#recommend-notes','  A raw English note.  ');
   await page.click('#backend-recommend button[type="submit"]');await idle(page);
   const body=chats(x).at(-1).b;assert.ok(body.message.startsWith('Recommend up to three movies'));
   assert.ok(body.message.includes('science fiction'));assert.ok(body.message.endsWith('  A raw English note.  '));
   assert.equal(Object.hasOwn(body,'reply_language'),false);
  });
  await check('dynamic memory page, modal and enum values work in Chinese',async()=>{
   await page.click('nav [data-page="memory"]');await page.locator('#backend-memory-status').waitFor();
   await page.waitForFunction(()=>document.querySelector('#view h1')?.textContent==='我的记忆');
   await page.click('[data-edit4]');await page.locator('#backend-edit').waitFor();
   await page.waitForFunction(()=>document.querySelector('#modal-content h2')?.textContent.includes('编辑记忆'));
   assert.equal(await page.locator('#backend-edit-sentiment option[value="like"]').textContent(),'喜欢');
   assert.equal(await page.locator('#backend-edit-sentiment').inputValue(),s.memories[0].sentiment);
   await page.selectOption('#backend-edit-sentiment','dislike');
   await page.selectOption('#ui-language-select','en');await waitLanguage(page,'en');
   assert.equal(await page.locator('#backend-edit-sentiment').inputValue(),'dislike');
   assert.match(await page.locator('#modal-content h2').textContent(),/Edit memory/);
   await page.click('#backend-edit button');await page.waitForFunction(()=>!document.querySelector('#modal').open);
   const edit=x.calls.filter(c=>c.method==='PATCH').at(-1);assert.equal(edit.b.fields.sentiment,'dislike');
   await page.selectOption('#ui-language-select','zh');await waitLanguage(page,'zh-CN');
  });
  await check('language survives reload and page changes without changing account or session',async()=>{
   const account=await page.locator('#backend-user').inputValue();await page.reload();await idle(page);
   assert.equal(await page.locator('#ui-language-select').inputValue(),'zh');
   assert.equal(await page.locator('#backend-user').inputValue(),account);
   await page.click('[data-page="memory"]');await page.locator('#backend-memory-search').waitFor();
   await waitLanguage(page,'zh-CN');assert.match(await page.locator('nav [data-page="chat"]').textContent(),/电影对话/);
   await page.selectOption('#ui-language-select','en');await waitLanguage(page,'en');
   await page.click('[data-page="chat"]');await idle(page);assert.equal(await page.locator('#ui-language-select').inputValue(),'en');assert.equal(await page.locator('#mode-select').count(),0);
  });
  await check('phone and desktop layouts keep the keyboard-accessible language switch visible',async()=>{
   await page.selectOption('#ui-language-select','zh');await waitLanguage(page,'zh-CN');
   for(const width of [375,1440]){
    await page.setViewportSize({width,height:1050});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    const box=await page.locator('#ui-language-select').boundingBox();assert.ok(box.height>=44);
    await page.screenshot({path:path.join(out,`ui-chinese-${width}.png`),fullPage:true});
   }
   await page.focus('#ui-language-select');await page.keyboard.press('End');await page.keyboard.press('Enter');await waitLanguage(page,'en');
   await page.screenshot({path:path.join(out,'ui-english-1440.png'),fullPage:true});
  });
  await check('switching language leaves an unknown pending request intact and replays its original body',async()=>{
   await page.click('nav [data-page="chat"]');s.chatMode='network-before';await send(page,'An English pending request.');
   await page.locator('[data-b4="retry"]:enabled').waitFor();const body=chats(x).at(-1).b;
   await page.selectOption('#ui-language-select','zh');await waitLanguage(page,'zh-CN');s.chatMode='success';
   await page.click('[data-b4="retry"]');await page.click('[data-b4="confirm-retry"]');await idle(page);
   assert.deepEqual(chats(x).at(-1).b,body);
  });
  await check('fresh interface preference defaults to Chinese without a language field in the API',async()=>{
   await page.evaluate(()=>localStorage.removeItem('yingji:ui-language'));await page.reload();await idle(page);
   await waitLanguage(page,'zh-CN');assert.equal(await page.locator('#ui-language-select').inputValue(),'zh');
   assert.ok(chats(x).every(c=>!Object.hasOwn(c.b,'reply_language')));
  });
  const untranslated=await page.evaluate(()=>[...document.querySelectorAll('#view h1,#view .page-head p,.backend-controls label,.subbar span,#modal-content h2')].filter(e=>!e.closest('[data-i18n-skip]')).map(e=>e.innerText));
  await x.close();
  fs.writeFileSync(path.join(out,'ui-results.json'),JSON.stringify({status:'passed',checks:passed,untranslatedReview:untranslated},null,2));
  console.log(`${passed} UI language checks passed`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
