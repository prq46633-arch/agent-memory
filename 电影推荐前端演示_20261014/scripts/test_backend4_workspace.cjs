// All HTTP uses strict contract doubles. This does not certify real backend HTTP.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs');
const {harness,send,idle}=require('./test_backend4_ui.cjs'),f=require('./backend4-fixtures.cjs');
let passed=0;
const writes=x=>x.calls.filter(c=>!['GET','OPTIONS'].includes(c.method));
const modal=page=>page.locator('#modal');
async function downloaded(page,selector){const [d]=await Promise.all([page.waitForEvent('download'),page.click(selector)]);return JSON.parse(fs.readFileSync(await d.path(),'utf8'));}
async function closeDialog(page){await page.keyboard.press('Escape');await modal(page).waitFor({state:'hidden'});}
function seed(x){
  const genre=(id,extra)=>f.memory({memory_id:id,type:'genre',movie_id:null,movie_title:null,movie_year:null,value:'sci-fi',layer:'long',seen:'unknown',...extra});
  x.s.memories.push(genre(4,{confidence:.4}),genre(5,{status:'expired',layer:'short',about:'friend',value:'comedy',confidence:.9}),genre(6,{status:'forgotten',about:'family',value:'drama',confidence:.2}));
}
(async()=>{
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
 async function scenario(name,fn,options={existing:true}){const x=await harness(browser,options);try{await fn(x);passed++;console.log('PASS '+name);}finally{await x.close();}}
 try{
  await scenario('new session acknowledgements remain stored but are not rendered or exported as chat confirmations',async x=>{
   const {page}=x;await page.click('[data-b4="new"]');await idle(page);
   const created=x.calls.find(c=>c.method==='POST'&&c.p==='/api/v1/sessions'),prefix='yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8000')+':15002:';
   const stored=()=>page.evaluate(({prefix,id})=>({result:JSON.parse(localStorage.getItem(prefix+'result:'+id)),index:JSON.parse(localStorage.getItem(prefix+'ack-index'))}),{prefix,id:created.b.request_id});
   const before=await stored();assert.equal(before.result.session_id,72);assert.ok(before.index.includes(created.b.request_id));
   for(const reload of [false,true]){
    if(reload){await page.reload();await idle(page);}
    const count=writes(x).length;await page.click('[data-b4="activity"]');await idle(page);
    assert.equal(await modal(page).isVisible(),true,await page.locator('#backend-notice').innerText());
    assert.ok((await modal(page).innerText()).includes('Chat confirmations · 0'));
    const activity=await downloaded(page,'#modal [data-b4="export-activity"]');assert.deepEqual(activity.chat,[]);assert.equal(activity.user_id,15002);assert.equal(activity.origin,'http://127.0.0.1:8000');
    const recovery=await downloaded(page,'#modal [data-b4="export-pending"]');assert.deepEqual(recovery.requests,[]);assert.equal(writes(x).length,count);await closeDialog(page);
   }
   assert.deepEqual(await stored(),before);assert.equal(writes(x).length,1);
  },{existing:false});
  await scenario('mixed creation, partial chat, memory edit and end receipts survive reload with correct exports',async x=>{
   const {page}=x;await page.click('[data-b4="new"]');await idle(page);x.s.chatMode='partial';await send(page,'Partial chat after session creation');await idle(page);
   await page.click('[data-page="memory"]');await page.click('[data-edit4="3"]');await page.fill('[name="confidence"]','0.81');await page.fill('[name="reason"]','Activity regression correction');await page.click('#backend-edit button');await modal(page).waitFor({state:'hidden'});await idle(page);
   await page.click('[data-b4="new"]');await idle(page);await page.reload();await idle(page);
   const before=writes(x).length;await page.click('[data-b4="activity"]');await idle(page);assert.equal(await modal(page).isVisible(),true,await page.locator('#backend-notice').innerText());
   const data=await downloaded(page,'#modal [data-b4="export-activity"]');assert.equal(data.chat.length,1);assert.equal(data.chat[0].status,'partial_success');assert.equal(data.chat[0].write_status.memory_usage,'unknown');assert.equal(data.mutations.length,1);assert.equal(data.mutations[0].result.change.reason,'Activity regression correction');assert.equal(Object.keys(data.mutations[0].result.change).length,8);assert.equal(data.ends.length,1);assert.equal(Object.keys(data.ends[0].changes[0]).length,5);assert.equal(data.pending.length,0);
   const recovery=await downloaded(page,'#modal [data-b4="export-pending"]');assert.equal(recovery.requests.length,0);assert.equal(writes(x).length,before);await closeDialog(page);
   await page.fill('#backend-user','15003');await page.click('#backend-user-form button');await idle(page);await page.click('[data-b4="activity"]');await idle(page);const other=await downloaded(page,'#modal [data-b4="export-activity"]');assert.equal(other.user_id,15003);assert.equal(other.chat.length,0);assert.equal(other.mutations.length,0);
  },{existing:false});
  await scenario('creation acknowledgements do not block export of an unknown original chat request',async x=>{
   const {page}=x;await page.click('[data-b4="new"]');await idle(page);x.s.chatMode='network-after';await send(page,'Original pending after creation');await page.locator('[data-b4="retry"]:enabled').waitFor();const original=x.calls.find(c=>c.p==='/api/v1/chat').b;
   await page.reload();await idle(page);const before=writes(x).length;await page.click('[data-b4="activity"]');await idle(page);assert.equal(await modal(page).isVisible(),true,await page.locator('#backend-notice').innerText());
   const data=await downloaded(page,'#modal [data-b4="export-activity"]');assert.equal(data.chat.length,0);assert.equal(data.pending.length,1);assert.deepEqual(data.pending[0].body,original);
   const recovery=await downloaded(page,'#modal [data-b4="export-pending"]');assert.deepEqual(recovery.requests[0].body,original);assert.equal(writes(x).length,before);assert.equal(x.calls.filter(c=>c.p==='/api/v1/chat').length,1);
  },{existing:false});
  await scenario('capabilities, lifecycle and strategy guide explain real limits without issuing writes',async x=>{
   const {page}=x,before=x.calls.length;
   await page.click('[data-b4="capabilities"]');await modal(page).waitFor();
   assert.ok((await modal(page).innerText()).includes('Full memory timeline'));assert.ok((await modal(page).innerText()).includes('Not available'));
   await page.click('#modal [data-b4="strategy-help"]');assert.ok((await modal(page).innerText()).includes('does not turn off saving'));
   await page.click('[data-strategy4="all"]');assert.equal(await page.inputValue('#backend-strategy'),'all');
   await page.click('[data-page="memory"]');await page.click('[data-b4="lifecycle"]');assert.equal(await page.locator('.backend-layer-map li').count(),3);
   await closeDialog(page);assert.equal(x.calls.length,before);assert.equal(writes(x).length,0);
   await page.evaluate(()=>localStorage.removeItem('yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8000')+':user'));await page.reload();await page.locator('[data-b4="capabilities"]:enabled').waitFor();
   await page.click('[data-b4="capabilities"]');await page.click('#modal [data-b4="activity"]');await page.locator('#backend-modal-error').waitFor();assert.ok((await page.locator('#backend-modal-error').innerText()).includes('Connect a backend4 user first'));assert.equal(writes(x).length,0);
  });
  await scenario('combined status/layer/about filters reach HTTP and persist; search/sort stay local',async x=>{
   seed(x);const {page}=x;await page.click('[data-page="memory"]');await page.click('[data-b4="refresh-memories"]');await idle(page);
   await page.selectOption('#backend-memory-status','all');await idle(page);assert.equal(await page.locator('[data-memory-card]').count(),4);
   await page.selectOption('#backend-memory-layer','long');await idle(page);assert.equal(await page.locator('[data-memory-card]').count(),2);
   await page.selectOption('#backend-memory-about','self');await idle(page);assert.equal(await page.locator('[data-memory-card]').count(),1);
   const query=new URLSearchParams(x.calls.at(-1).search);assert.equal(query.get('status'),'all');assert.equal(query.get('layer'),'long');assert.equal(query.get('about'),'self');
   const before=x.calls.length;await page.fill('#backend-memory-search','not-a-match');assert.equal(await page.locator('[data-memory-card]').count(),0);
   await page.fill('#backend-memory-search','sci-fi');await page.locator('#backend-memory-search').press('Home');await page.locator('#backend-memory-search').press('x');await page.locator('#backend-memory-search').press('Delete');assert.equal(await page.inputValue('#backend-memory-search'),'xci-fi');await page.fill('#backend-memory-search','sci-fi');await page.selectOption('#backend-memory-sort','subject');assert.equal(x.calls.length,before);
   await page.reload();await idle(page);await page.click('[data-page="memory"]');assert.equal(await page.inputValue('#backend-memory-layer'),'long');assert.equal(await page.inputValue('#backend-memory-about'),'self');assert.equal(await page.inputValue('#backend-memory-search'),'sci-fi');
   await page.click('[data-b4="reset-filters"]');await idle(page);assert.equal(await page.locator('[data-memory-card]').count(),2);assert.equal(writes(x).length,0);
  });
  await scenario('memory export includes exactly the visible result and its filters',async x=>{
   seed(x);await x.page.click('[data-page="memory"]');await x.page.click('[data-b4="refresh-memories"]');await idle(x.page);
   await x.page.fill('#backend-memory-search','sci-fi');const data=await downloaded(x.page,'[data-b4="export-memories"]');
   assert.equal(data.format,'yingji-memory-snapshot-v1');assert.equal(data.user_id,15002);assert.equal(data.origin,'http://127.0.0.1:8000');assert.deepEqual(data.memories.map(m=>m.memory_id),[4]);assert.equal(data.search,'sci-fi');assert.equal(writes(x).length,0);
  });
  await scenario('four-field edit sends reason separately and records the actual eight-field log across reload',async x=>{
   const {page}=x;await page.click('[data-page="memory"]');await page.click('[data-edit4="3"]');await page.fill('[name="confidence"]','0.81');await page.fill('[name="reason"]','Corrected after review');await page.click('#backend-edit button');await modal(page).waitFor({state:'hidden'});await idle(page);
   const call=x.calls.find(c=>c.method==='PATCH');assert.equal(call.b.reason,'Corrected after review');assert.deepEqual(Object.keys(call.b.fields).sort(),['confidence','layer','seen','sentiment']);assert.equal(x.s.memories[0].confidence,.81);
   await page.reload();await idle(page);await page.click('[data-b4="activity"]');assert.ok((await modal(page).innerText()).includes('Memory operations · 1'));
   const data=await downloaded(page,'#modal [data-b4="export-activity"]');assert.equal(data.mutations.length,1);assert.equal(data.mutations[0].result.change.reason,'Corrected after review');assert.equal(Object.keys(data.mutations[0].result.change).length,8);assert.equal(writes(x).filter(c=>c.method==='PATCH').length,1);
  });
  await scenario('expired and forgotten memories can be soft-deleted with reasons, preserving history',async x=>{
   seed(x);const {page}=x,history=JSON.stringify(x.s.history.get(72));await page.click('[data-page="memory"]');
   for(const [state,id] of [['expired',5],['forgotten',6]]){
    await page.selectOption('#backend-memory-status',state);await idle(page);assert.equal(await page.locator(`[data-edit4="${id}"]`).count(),0);
    await page.click(`[data-remove4="${id}"]`);await page.fill('#backend-delete-reason','Remove '+state);await page.locator('#backend-delete').evaluate(f=>f.requestSubmit());await modal(page).waitFor({state:'hidden'});await idle(page);
    assert.equal(x.s.memories.find(m=>m.memory_id===id).status,'deleted');assert.equal(new URLSearchParams(x.calls.find(c=>c.method==='DELETE'&&c.p.endsWith('/'+id)).search).get('reason'),'Remove '+state);
   }
   assert.equal(writes(x).filter(c=>c.method==='DELETE').length,2);assert.equal(JSON.stringify(x.s.history.get(72)),history);
  });
  await scenario('memory details display source safely and match references from loaded recommendations',async x=>{
   x.s.memories[0].source_text='<script>window.unwanted=true</script>';
   x.s.history.set(72,[f.history({recommendations:[f.card({used_memory_ids:[3]})]})]);await x.page.click('#backend-refresh');await idle(x.page);
   await x.page.locator('.recommend-panel [data-memory-detail4="3"]').click();await modal(x.page).waitFor();assert.equal(await modal(x.page).locator('script').count(),0);
   assert.ok((await modal(x.page).innerText()).includes('Turn 1'));assert.equal(await x.page.locator('.backend-layer-map [aria-current="true"] strong').innerText(),'Event');assert.equal(await x.page.evaluate(()=>window.unwanted),undefined);assert.equal(writes(x).length,0);
  });
  await scenario('session details use the dedicated GET and do not infer ending or write',async x=>{
   x.s.sessions[0].turn_count=7;await x.page.click('[data-b4="inspect-session"]');await modal(x.page).waitFor();assert.equal(await x.page.locator('.backend-session-facts strong').innerText(),'7');
   assert.ok(x.calls.some(c=>c.p==='/api/v1/sessions/72'&&c.method==='GET'));assert.ok((await modal(x.page).innerText()).includes('Open'));assert.equal(writes(x).length,0);
  });
  await scenario('pending activity and strategy guide never replay an unknown request',async x=>{
   x.s.chatMode='network-after';await send(x.page,'Original unknown message');await x.page.locator('[data-b4="retry"]:enabled').waitFor();const body=x.calls.find(c=>c.p==='/api/v1/chat').b;
   await x.page.click('[data-b4="activity"]');assert.ok((await modal(x.page).innerText()).includes('Pending requests · 1'));
   const recovery=await downloaded(x.page,'#modal [data-b4="export-pending"]');assert.deepEqual(recovery.requests[0].body,body);await closeDialog(x.page);
   await x.page.click('#backend-strategy-help');await x.page.click('[data-strategy4="all"]');assert.equal(x.calls.filter(c=>c.p==='/api/v1/chat').length,1);
   assert.deepEqual(await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'chat:72')),`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8000')}:15002:`),body);
  });
  await scenario('confirmed receipt pipeline retains unknown partial states and end changes retain five fields',async x=>{
   x.s.chatMode='partial';await send(x.page,'Partial result');await x.page.locator('#backend-message:enabled').waitFor();
   await x.page.click('[data-b4="activity"]');await x.page.locator('#modal .backend-activity-item').first().locator('summary').click();assert.equal(await x.page.locator('#modal [data-write-state="unknown"]').count(),1);await closeDialog(x.page);
   await x.page.click('[data-b4="end"]');await idle(x.page);await x.page.click('[data-b4="activity"]');const data=await downloaded(x.page,'#modal [data-b4="export-activity"]');
   assert.equal(data.ends.length,1);assert.equal(Object.keys(data.ends[0].changes[0]).length,5);assert.equal(data.chat[0].status,'partial_success');assert.equal(data.chat[0].write_status.memory_usage,'unknown');
  });
  await scenario('a failed filter read shows an error instead of old rows as the new result',async x=>{
   await x.page.click('[data-page="memory"]');x.s.failMemories=true;await x.page.selectOption('#backend-memory-layer','long');await idle(x.page);
   assert.equal(await x.page.locator('[data-memory-card]').count(),0);assert.ok((await x.page.locator('#view').innerText()).includes('Memory result unavailable'));assert.ok((await x.page.locator('#view [role="alert"]').innerText()).includes('503'));
   x.s.failMemories=false;await x.page.click('[data-b4="reset-filters"]');await idle(x.page);assert.equal(await x.page.locator('[data-memory-card]').count(),1);
  });
  await scenario('local activity quota failure does not repeat or hide a confirmed memory edit',async x=>{
   await x.page.evaluate(()=>{const saved=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key.endsWith(':memory-activity'))throw new DOMException('quota','QuotaExceededError');return saved.call(this,key,value);};});
   await x.page.click('[data-page="memory"]');await x.page.click('[data-edit4="3"]');await x.page.fill('[name="confidence"]','0.82');await x.page.click('#backend-edit button');await modal(x.page).waitFor({state:'hidden'});await idle(x.page);
   assert.equal(x.s.memories[0].confidence,.82);await x.page.click('[data-b4="activity"]');assert.ok((await modal(x.page).innerText()).includes('operation was confirmed'));assert.equal(writes(x).length,1);await closeDialog(x.page);
   await x.page.evaluate(()=>{const saved=Storage.prototype.setItem;Storage.prototype.setItem=function(key,value){if(key.endsWith(':memory-view'))throw new DOMException('quota','QuotaExceededError');return saved.call(this,key,value);};});
   await x.page.fill('#backend-memory-search','fixture');assert.equal(await x.page.locator('[data-memory-card]').count(),1);assert.ok((await x.page.locator('#backend-notice').innerText()).includes('filters could not be saved'));
  });
  await scenario('new controls and dialogs fit mobile/tablet/desktop and preserve mode isolation',async x=>{
   await x.page.click('[data-page="memory"]');
   for(const width of [375,768,1024,1440]){
    await x.page.setViewportSize({width,height:900});assert.ok(await x.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'memory overflow '+width);
    await x.page.click('[data-b4="capabilities"]');assert.ok(await modal(x.page).evaluate(el=>el.scrollWidth<=el.clientWidth+1),'dialog overflow '+width);await closeDialog(x.page);
   }
   await x.page.selectOption('#mode-select','demo');await x.page.locator('#message-input').waitFor();assert.equal(await x.page.locator('.backend-workspace').count(),0);await x.page.click('[data-page="library"]');assert.equal(await x.page.locator('.feature-card').count(),1);
  });
  await scenario('keyboard dismissal restores focus after rendering and local activity stays with its user',async x=>{
   await x.page.click('[data-b4="capabilities"]');await closeDialog(x.page);await x.page.waitForFunction(()=>document.activeElement?.dataset.b4==='capabilities');
   await x.page.click('[data-page="memory"]');await x.page.click('[data-edit4="3"]');await x.page.fill('[name="confidence"]','0.83');await x.page.click('#backend-edit button');await modal(x.page).waitFor({state:'hidden'});await idle(x.page);
   await x.page.fill('#backend-user','15003');await x.page.click('#backend-user-form button');await idle(x.page);
   await x.page.click('[data-b4="activity"]');assert.ok((await modal(x.page).innerText()).includes('Memory operations · 0'));
   const data=await downloaded(x.page,'#modal [data-b4="export-activity"]');assert.equal(data.user_id,15003);assert.equal(data.mutations.length,0);assert.equal(data.pending.length,0);
  });
  console.log(`Backend workspace contract doubles: ${passed}/${passed} scenarios passed; no real HTTP or LLM calls.`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
