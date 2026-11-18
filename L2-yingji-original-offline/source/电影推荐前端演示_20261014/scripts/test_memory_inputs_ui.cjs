const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {harness,idle}=require('./test_backend4_ui.cjs');
const out=path.resolve(__dirname,'../outputs/manual_memory_20261031');fs.mkdirSync(out,{recursive:true});
const saves=x=>x.calls.filter(c=>c.method==='POST'&&/^\/api\/v1\/users\/\d+\/memories$/.test(c.p));
const open=async(x,mode)=>{await x.page.click('[data-page="memory"]');await x.page.click(`[data-memory-input="${mode}"]`);await x.page.locator(mode==='manual'?'#memory-input-manual':'#memory-input-preview').waitFor();};
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge'});let count=0;
 async function scenario(name,fn,options={existing:true}){const x=await harness(browser,options);try{await fn(x);count++;console.log('PASS '+name);}finally{await x.close();}}
 try{
  await scenario('manual memory persists fields and creates no chat or session',async x=>{
   await open(x,'manual');await x.page.selectOption('#mi-about','partner');await x.page.selectOption('#mi-genre','romance');await x.page.selectOption('#mi-strength','strong');await x.page.fill('#mi-source','Explicitly entered partner preference');
   await x.page.click('#memory-input-manual button[type="submit"],#memory-input-manual button:not([type])');await x.page.locator('#modal').waitFor({state:'hidden'});await idle(x.page);
   const b=saves(x)[0].b;assert.equal(b.candidates[0].about,'partner');assert.equal(b.candidates[0].value,'romance');assert.equal(x.s.memories.at(-1).source_text,'Explicitly entered partner preference');
   assert.equal(x.calls.filter(c=>c.p==='/api/v1/chat'||c.method==='POST'&&c.p==='/api/v1/sessions').length,0);assert.equal(await x.page.locator('[data-memory-card="101"]').count(),1);
   await x.page.reload();await idle(x.page);await x.page.click('[data-page="memory"]');assert.equal(await x.page.locator('[data-memory-card="101"]').count(),1);
  },{existing:false});
  await scenario('preview is write-free until explicit selection and saves only the selected candidate',async x=>{
   const before=x.s.memories.length;await open(x,'preview');await x.page.fill('#mi-text','I like sci-fi; my partner likes romance.');await x.page.click('#memory-input-preview button:not([type])');await x.page.locator('#memory-input-confirm').waitFor();
   assert.equal(x.s.memories.length,before);assert.equal(saves(x).length,0);await x.page.uncheck('input[name="candidate"][value="0"]');
   await x.page.screenshot({path:path.join(out,'preview-desktop.png')});await x.page.click('#memory-input-confirm button:not([type])');await x.page.locator('#modal').waitFor({state:'hidden'});await idle(x.page);
   assert.equal(saves(x)[0].b.candidates.length,1);assert.equal(saves(x)[0].b.candidates[0].about,'partner');assert.equal(x.s.memories.length,before+1);
  });
  await scenario('cancel preserves the manual draft and never saves',async x=>{
   await open(x,'manual');await x.page.selectOption('#mi-genre','comedy');await x.page.click('#memory-input-manual [data-action="close"]');
   await x.page.click('[data-memory-input="manual"]');await x.page.locator('#memory-input-manual').waitFor();assert.equal(await x.page.inputValue('#mi-genre'),'comedy');assert.equal(saves(x).length,0);
  });
  await scenario('lost save response survives reload and reuses the original request without duplicate records',async x=>{
   x.s.loseMemorySave=true;await open(x,'manual');await x.page.selectOption('#mi-genre','comedy');await x.page.click('#memory-input-manual button:not([type])');await x.page.locator('[data-memory-input="retry"]').waitFor();
   const original=saves(x)[0].b,before=x.s.memories.length;await x.page.reload();await idle(x.page);await x.page.click('[data-page="memory"]');await x.page.click('[data-memory-input="manual"]');await x.page.locator('[data-memory-input="retry"]').waitFor();
   await x.page.click('[data-memory-input="retry"]');await x.page.locator('#modal').waitFor({state:'hidden'});await idle(x.page);assert.deepEqual(saves(x)[1].b,original);assert.equal(x.s.memories.length,before);
  });
  await scenario('empty extraction and failed preview never save and retain text',async x=>{
   x.s.previewEmpty=true;await open(x,'preview');await x.page.fill('#mi-text','Hello there');await x.page.click('#memory-input-preview button:not([type])');await x.page.getByText('No memories were extracted. Nothing was saved.').waitFor();assert.equal(saves(x).length,0);
   await x.page.click('[data-memory-input="back"]');assert.equal(await x.page.inputValue('#mi-text'),'Hello there');x.s.previewEmpty=false;x.s.previewFail=true;await x.page.click('#memory-input-preview button:not([type])');await x.page.locator('#memory-input-error:not([hidden])').waitFor();assert.equal(saves(x).length,0);assert.equal(await x.page.inputValue('#mi-text'),'Hello there');
  });
  await scenario('Chinese narrow-screen form is usable and film memories are saved as events',async x=>{
   await x.page.setViewportSize({width:375,height:812});await open(x,'manual');await x.page.selectOption('#mi-type','movie');await x.page.fill('#mi-value','Toy Story');await x.page.selectOption('#mi-seen','yes');await x.page.fill('#mi-year','1995');
   assert.equal(await x.page.inputValue('#mi-layer'),'event');await x.page.locator('#mi-source').scrollIntoViewIfNeeded();await x.page.screenshot({path:path.join(out,'manual-mobile-zh.png')});assert.equal(await x.page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await x.page.click('#memory-input-manual button:not([type])');await x.page.locator('#modal').waitFor({state:'hidden'});await idle(x.page);assert.equal(saves(x)[0].b.candidates[0].layer,'event');assert.equal(saves(x)[0].b.candidates[0].seen,'yes');
  },{existing:true,uiLanguage:'zh'});
  console.log(`Memory input browser tests: ${count}/${count} passed.`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
