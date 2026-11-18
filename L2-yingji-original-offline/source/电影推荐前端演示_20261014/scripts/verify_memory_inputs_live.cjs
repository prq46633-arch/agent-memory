// Actual browser/CORS and model preview, using only a fresh synthetic diagnostic user.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const origin='http://127.0.0.1:8002',base=origin+'/api/v1',uid=Number(new Date().toISOString().replace(/\D/g,'').slice(0,14));
const out=path.resolve(__dirname,'../outputs/manual_memory_20261031');fs.mkdirSync(out,{recursive:true});
async function api(route,body){const r=await fetch(base+route,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});assert.ok(r.ok,`${route}: HTTP ${r.status}`);return r.json();}
(async()=>{
 const caps=await api('/memory-input/capabilities');assert.equal(caps.preview,true);
 const browser=await chromium.launch({headless:true,channel:'msedge'}),context=await browser.newContext({viewport:{width:1280,height:1000}}),page=await context.newPage(),errors=[],saves=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url()===base+`/users/${uid}/memories`&&r.method()==='POST')saves.push(r.postDataJSON());});
 try{
  await context.addInitScript(({origin,uid})=>{localStorage.setItem('yingji:ui-language','zh');localStorage.setItem('yingji:backend4:origin',origin);localStorage.setItem(`yingji:backend4:${encodeURIComponent(origin)}:user`,String(uid));},{origin,uid});
  await page.goto('http://127.0.0.1:8765/');await page.locator('[data-b4="new"]:enabled').waitFor();
  await page.click('[data-page="memory"]');await page.click('[data-memory-input="manual"]');await page.locator('#memory-input-manual').waitFor();
  await page.selectOption('#mi-genre','sci-fi');await page.fill('#mi-source','独立诊断用户手动录入的科幻偏好。');
  await page.screenshot({path:path.join(out,'live-manual-zh.png')});
  await page.click('#memory-input-manual button:not([type])');await page.locator('#modal').waitFor({state:'hidden'});
  const before=await api(`/users/${uid}/memories?status=all`);assert.equal(before.memories.length,1);
  await page.click('[data-memory-input="preview"]');await page.locator('#memory-input-preview').waitFor();
  const source='我本人长期喜欢喜剧电影；我的伴侣长期喜欢爱情电影。请分别记录两个人的偏好。';await page.fill('#mi-text',source);
  const pendingPreview=page.waitForResponse(r=>r.url().endsWith(`/users/${uid}/memories/preview`),{timeout:180000});
  await page.click('#memory-input-preview button:not([type])');const previewResponse=await pendingPreview;
  assert.equal(previewResponse.status(),200);const preview=await previewResponse.json();await page.locator('#memory-input-confirm').waitFor();
  assert.deepEqual(await api(`/users/${uid}/memories?status=all`),before);
  const selected=preview.candidates.findIndex(c=>c.about==='partner'&&c.type==='genre'&&c.value==='romance');assert.ok(selected>=0,'A partner romance candidate must be available');
  for(let i=0;i<preview.candidates.length;i++)await page.locator(`input[name="candidate"][value="${i}"]`).setChecked(i===selected);
  await page.screenshot({path:path.join(out,'live-preview-zh.png')});
  await page.click('#memory-input-confirm button:not([type])');await page.locator('#modal').waitFor({state:'hidden'});
  const after=await api(`/users/${uid}/memories?status=all`);assert.equal(after.memories.length,2);
  assert.ok(after.memories.some(m=>m.about==='partner'&&m.value==='romance'&&m.source_text===source));
  assert.ok(!after.memories.some(m=>m.value==='comedy'));assert.deepEqual((await api(`/sessions?user_id=${uid}`)).sessions,[]);
  assert.equal(saves.length,2);await api(`/users/${uid}/memories`,saves[1]);assert.deepEqual(await api(`/users/${uid}/memories?status=all`),after);
  await page.reload();await page.locator('[data-b4="new"]:enabled').waitFor();await page.click('[data-page="memory"]');assert.equal(await page.locator('[data-memory-card]').count(),2);assert.deepEqual(errors,[]);
  const result={status:'passed',user_id:uid,manual_saved:true,real_model_preview:true,preview_did_not_write:true,selected_only_saved:true,replay_did_not_reinforce:true,retained_after_reload:true,no_sessions_or_chat_created:true,memory_count:after.memories.length};
  fs.writeFileSync(path.join(out,'live-verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await context.close();await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
