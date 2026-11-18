// Real 8765 page + real 8002 HTTP, using only a fresh diagnostic user and no LLM chat.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const origin='http://127.0.0.1:8002',base=origin+'/api/v1',out=path.resolve(__dirname,'../outputs/session_visibility_20261030');
const uid=Number(new Date().toISOString().replace(/\D/g,'').slice(0,14)),writes=[];
async function api(route,body){const r=await fetch(base+route,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});assert.ok(r.ok,`${route}: HTTP ${r.status}`);return r.json();}
(async()=>{
 assert.equal((await api('/health')).dependency_mode,'real');
 const created=await api('/sessions',{user_id:uid,request_id:crypto.randomUUID()}),sid=created.session_id;
 const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
 const context=await browser.newContext({viewport:{width:1280,height:900}}),page=await context.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().startsWith(base)&&r.method()==='POST')writes.push(new URL(r.url()).pathname);});
 try{
  await context.addInitScript(({origin,uid,sid})=>{if(localStorage.getItem('visibility:initialized'))return;localStorage.setItem('yingji:mode','backend4');localStorage.setItem('yingji:backend4:origin',origin);localStorage.setItem(`yingji:backend4:${encodeURIComponent(origin)}:user`,String(uid));localStorage.setItem(`yingji:backend4:${encodeURIComponent(origin)}:${uid}:session`,JSON.stringify(sid));localStorage.setItem('visibility:initialized','yes');},{origin,uid,sid});
  await page.goto('http://127.0.0.1:8765/');await page.locator('[data-b4="new"]:enabled').waitFor();
  assert.equal(await page.getAttribute('html','data-app-build'),'boot-20261030-session-visibility-1');
  assert.equal(await page.inputValue('#backend-session'),String(sid));
  await page.click('[data-action="history"]');await page.click(`[data-hide-session4="${sid}"]`);await page.locator('[data-b4="new"]:enabled').waitFor();
  assert.equal(await page.inputValue('#backend-session'),'');
  assert.equal((await api(`/sessions?user_id=${uid}`)).sessions.length,0);
  assert.deepEqual((await api(`/sessions?user_id=${uid}&visibility=hidden`)).sessions.map(s=>s.session_id),[sid]);
  assert.equal((await api(`/sessions/${sid}?user_id=${uid}`)).ended_at,null);
  await page.reload();await page.locator('[data-b4="new"]:enabled').waitFor();assert.equal(await page.inputValue('#backend-session'),'');
  await page.click('[data-action="history"]');await page.click('[data-b4="hidden-sessions"]');await page.locator(`[data-restore-session4="${sid}"]`).waitFor();
  await page.screenshot({path:path.join(out,'live-hidden-sessions.png')});
  await page.click(`[data-restore-session4="${sid}"]`);await page.locator('[data-b4="new"]:enabled').waitFor();
  assert.match(await page.locator('#modal').innerText(),/No hidden sessions/);
  assert.deepEqual((await api(`/sessions?user_id=${uid}`)).sessions.map(s=>s.session_id),[sid]);
  assert.deepEqual((await api(`/sessions/${sid}/messages?user_id=${uid}`)).messages,[]);
  assert.deepEqual((await api(`/users/${uid}/memories?status=all`)).memories,[]);
  assert.deepEqual(writes,[`/api/v1/sessions/${sid}/hide`,`/api/v1/sessions/${sid}/restore`]);assert.deepEqual(errors,[]);
  const report={status:'passed',user_id:uid,session_id:sid,actual_frontend_origin:'http://127.0.0.1:8765',actual_backend_origin:origin,hide_confirmed:true,hidden_after_refresh:true,restore_confirmed:true,session_not_ended_by_hide:true,no_chat_or_memory_writes:true,browser_write_paths:writes};
  fs.writeFileSync(path.join(out,'live-verification.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{
  await context.close();await browser.close();await api(`/sessions/${sid}/end`,{user_id:uid});
 }
})().catch(e=>{console.error(e);process.exitCode=1;});
