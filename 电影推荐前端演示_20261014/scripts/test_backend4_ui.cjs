// Every HTTP request is intercepted. This is not real backend4/CORS integration.
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const f=require('./backend4-fixtures.cjs');
const frontend=path.resolve(__dirname,'../frontend'),prefix=uid=>`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8000')}:${uid}:`;
const accountKey=`yingji:backend4:${encodeURIComponent('http://127.0.0.1:8000')}:user`;
let scenarios=0;
async function scenario(name,fn){await fn();scenarios++;console.log('PASS '+name);}
async function harness(browser,{uid=15002,existing=false,healthMode='mock',uiLanguage='en'}={}){
  const context=await browser.newContext(),page=await context.newPage(),errors=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  const s={sessions:existing?[f.session(uid,72)]:[],memories:[f.memory({user_id:uid})],history:new Map([[72,[]]]),users:new Set(existing?[uid]:[]),created:new Map(),completed:new Map(),next:existing?73:72,messageId:1,mode:healthMode,chatMode:'success',chatError:null,failEnd:false,loseEnd:false,loseCreate:false,healthFail:false,held:null,release:null};
  await context.addInitScript(({uid,existing,accountKey,prefix,uiLanguage})=>{
    if(localStorage.getItem('test:initialized'))return;
    localStorage.setItem('yingji:mode','backend4');localStorage.setItem('yingji:ui-language',uiLanguage);localStorage.setItem(accountKey,String(uid));
    if(existing)localStorage.setItem(prefix+'session','72');localStorage.setItem('test:initialized','yes');
  },{uid,existing,accountKey,prefix:prefix(uid),uiLanguage});
  const demoMovie={id:'F01',title:'星海回声',genre:'科幻',year:2024,duration:100,tagline:'演示影片',reasons:['演示理由'],memory_ids:[]};
  const demoSession={id:'demo-session',title:'演示对话',created_at:f.stamp};
  await context.route('http://127.0.0.1:8765/**',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname.startsWith('/api/')){
      const data=url.pathname.endsWith('/state')?{memories:[],sessions:[demoSession],changes:[],movies:[demoMovie],genres:['科幻']}:url.pathname.endsWith('/sessions/demo-session')?{session:demoSession,messages:[]}:demoSession;
      return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
    }
    const name=url.pathname==='/'?'index.html':url.pathname.replace('/static/',''),file=path.resolve(frontend,name);
    if(!file.startsWith(frontend+path.sep)||!fs.existsSync(file))return route.fulfill({status:404});
    const types={'.js':'application/javascript','.html':'text/html','.css':'text/css','.png':'image/png','.svg':'image/svg+xml'};
    return route.fulfill({body:fs.readFileSync(file),contentType:types[path.extname(file)]||'application/octet-stream'});
  });
  await context.route('http://127.0.0.1:8000/**',async route=>{
    const request=route.request(),url=new URL(request.url()),p=url.pathname,b=request.postDataJSON(),method=request.method();calls.push({p,b,method,search:url.search});
    const json=(data,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)}),error=(code,status)=>json({code,message:f.errorMessage(status,code)},status);
    const id=Number(p.split('/')[4]),queryUser=Number(url.searchParams.get('user_id'));
    if(p==='/api/v1/health')return s.healthFail?error('service_unavailable',503):json({status:'ok',dependency_mode:s.mode});
    if(p==='/api/v1/sessions'&&method==='POST'){
      assert.deepEqual(Object.keys(b).sort(),['request_id','user_id']);assert.ok(Number.isSafeInteger(b.user_id));
      const key=b.user_id+':'+b.request_id,repeated=s.created.has(key);
      if(!s.created.has(key)){const created=f.session(b.user_id,s.next++);s.sessions.unshift(created);s.history.set(created.session_id,[]);s.created.set(key,created);s.users.add(b.user_id);}
      if(s.loseCreate){s.loseCreate=false;return route.abort('failed');}return json(s.created.get(key),repeated?200:201);
    }
    if(p==='/api/v1/sessions'){const visibility=url.searchParams.get('visibility')||'visible';return s.users.has(queryUser)?json({sessions:s.sessions.filter(x=>x.user_id===queryUser&&(visibility==='all'||(s.hiddenSessions?.has(x.session_id)||false)===(visibility==='hidden')))}):error('user_not_found',404);}
    if(p.endsWith('/hide')||p.endsWith('/restore')){
      assert.equal(method,'POST');assert.deepEqual(b,{user_id:uid});
      if(s.failVisibility)return error('service_unavailable',503);
      if(!s.sessions.some(x=>x.session_id===id&&x.user_id===b.user_id))return error('session_not_found',404);
      s.hiddenSessions??=new Set();const hidden=p.endsWith('/hide');if(hidden)s.hiddenSessions.add(id);else s.hiddenSessions.delete(id);
      if(s.loseVisibility){s.loseVisibility=false;return route.abort('failed');}
      return json({session_id:id,hidden});
    }
    if(p.endsWith('/end')){
      assert.deepEqual(b,{user_id:uid});if(s.failEnd)return error('service_unavailable',503);
      const current=s.sessions.find(x=>x.session_id===id&&x.user_id===b.user_id);if(!current)return error('session_not_found',404);
      const changes=current.ended_at?[]:[f.change()];current.ended_at=f.stamp;
      if(s.loseEnd){s.loseEnd=false;return route.abort('failed');}return json({session_id:id,changes});
    }
    if(p.endsWith('/messages')){if(!s.sessions.some(x=>x.session_id===id&&x.user_id===queryUser))return error('session_not_found',404);const rows=s.history.get(id),last=Number(url.searchParams.get('last_n'));return json({messages:last?rows.filter(m=>m.turn_id>Math.max(0,...rows.map(m=>m.turn_id))-last):rows});}
    if(p.startsWith('/api/v1/sessions/')){const current=s.sessions.find(x=>x.session_id===id&&x.user_id===queryUser);return current?json(current):error('session_not_found',404);}
    if(p==='/api/v1/chat'){
      assert.deepEqual(Object.keys(b).sort(),['message','request_id','session_id','strategy','user_id']);assert.ok(Number.isSafeInteger(b.user_id)&&Number.isSafeInteger(b.session_id));
      if(s.chatMode==='hold'){s.held=b;await new Promise(resolve=>{s.release=resolve;});}
      const key=b.user_id+':'+b.request_id;
      if(s.completed.has(key)){const previous=s.completed.get(key);if(JSON.stringify(previous.body)!==JSON.stringify(b))return error('request_conflict',409);return json(previous.result);}
      if(s.chatMode==='network-before')return route.abort('failed');if(s.chatError)return error(s.chatError.code,s.chatError.status);
      const current=s.sessions.find(x=>x.session_id===b.session_id&&x.user_id===b.user_id);if(!current)return error('session_not_found',404);if(current.ended_at)return error('session_ended',409);
      current.turn_count++;const turn=current.turn_count,result=f.chat(b,{turn_id:turn});
      if(s.chatMode==='partial'){result.status='partial_success';result.usage_feedback_status='unknown';result.write_status.memory_usage='unknown';result.failed_steps=[{step:'memory_usage',code:'dependency_error'}];}
      s.history.get(b.session_id).push(f.history({message_id:s.messageId++,session_id:b.session_id,turn_id:turn,role:'user',text:b.message,strategy:null,snapshot_status:'missing',recommendations:null}),f.history({message_id:s.messageId++,session_id:b.session_id,turn_id:turn,text:result.reply,strategy:b.strategy,recommendations:result.recommendations}));
      s.completed.set(key,{body:b,result});if(s.chatMode==='network-after')return route.abort('failed');return json(result);
    }
    if(p.startsWith('/api/v1/users/')){
      const user=Number(p.split('/')[4]);if(!s.users.has(user))return error('user_not_found',404);
      if(s.failMemories)return error('service_unavailable',503);const status=url.searchParams.get('status')||'active',layer=url.searchParams.get('layer'),about=url.searchParams.get('about');assert.ok([...url.searchParams.keys()].every(k=>['status','layer','about'].includes(k)));return json({memories:s.memories.filter(m=>m.user_id===user&&(status==='all'||m.status===status)&&(!layer||m.layer===layer)&&(!about||m.about===about))});
    }
    if(/^\/api\/v1\/memories\/\d+$/.test(p)){
      const m=s.memories.find(m=>m.memory_id===Number(p.split('/').at(-1)));if(!m)return error('memory_not_found',404);if(method==='PATCH'){
        assert.deepEqual(Object.keys(b).sort(),['fields','reason','user_id']);assert.ok(Object.keys(b.fields).every(k=>['sentiment','seen','layer','confidence'].includes(k)));
        const before={},after={};for(const [k,v] of Object.entries(b.fields))if(m[k]!==v){before[k]=m[k];after[k]=v;}
        Object.assign(m,b.fields);return json({memory:m,change:Object.keys(before).length?f.log({memory_id:m.memory_id,before,after,reason:b.reason}):null});
      }
      assert.equal(b,null);assert.equal(queryUser,uid);const previous=m.status,repeated=previous==='deleted';m.status='deleted';return json({memory:m,change:repeated?null:f.log({memory_id:m.memory_id,reason:url.searchParams.get('reason')||'User delete',op:'delete',before:{status:previous},after:{status:'deleted'}})});
    }
    throw Error('Unexpected contract-double route '+method+' '+p);
  });
  await page.goto('http://127.0.0.1:8765/');await page.locator('[data-b4="new"]:enabled').waitFor();
  return {context,page,s,calls,errors,async close(){assert.deepEqual(errors,[]);await context.close();}};
}
const chatCalls=h=>h.calls.filter(c=>c.p==='/api/v1/chat');
async function send(page,text){await page.fill('#backend-message',text);await page.click('#backend-chat button');}
async function idle(page){await page.locator('[data-b4="new"]:enabled').waitFor();}
async function manualReplay(page){await page.click('[data-b4="retry"]');await page.locator('[data-b4="confirm-retry"]').waitFor();await page.click('[data-b4="confirm-retry"]');}
module.exports={harness,send,idle};
if(require.main===module)(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.BROWSER_CHANNEL?{channel:process.env.BROWSER_CHANNEL}:{})});
 try{
  const h=await harness(browser),{page,s,calls}=h;
  await scenario('a new user sees first-session guidance and can explicitly create an unwrapped Session',async()=>{
    assert.ok((await page.locator('#backend-notice').innerText()).includes('first picks'));await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();assert.equal(s.sessions[0].session_id,72);assert.equal(Object.keys(s.sessions[0]).length,6);
  });
  await scenario('no/all/selective in one real returned session, untrimmed message preserved',async()=>{
    for(const strategy of ['no','all','selective']){await page.selectOption('#backend-strategy',strategy);await send(page,' 电影 '+strategy+' \n');await page.locator('#backend-message:enabled').waitFor();}
    assert.deepEqual(chatCalls(h).map(c=>c.b.strategy),['no','all','selective']);assert.ok(chatCalls(h).every(c=>c.b.session_id===72&&c.b.message.startsWith(' ')));
    assert.equal(await page.locator('#messages [data-history-turn]').count(),6);assert.equal(await page.locator('[data-receipt]').count(),3);assert.ok((await page.locator('#messages').innerText()).includes('Execution status: Unknown'));
  });
  await scenario('partial_success stays a local receipt across refresh; history remains unknown',async()=>{
    s.chatMode='partial';await send(page,'部分成功');await page.locator('#backend-message:enabled').waitFor();
    await page.reload();await page.locator('#backend-message:enabled').waitFor();await page.locator('.backend-receipts > summary').click();const r=page.locator('[data-receipt]').last();assert.ok((await r.innerText()).includes('partial_success'));await r.locator('summary').click();assert.ok((await r.innerText()).includes('memory_usage'));assert.equal(await page.locator('#messages .memory-card').count(),4);
    assert.ok(!(await page.locator('#messages').innerText()).includes('Execution status: success'));
  });
  await scenario('lost completed reply: GET history never clears pending, manual POST uses exact original body',async()=>{
    s.chatMode='network-after';await send(page,'未确认请求');await page.locator('[data-b4="retry"]:enabled').waitFor();const original=chatCalls(h).at(-1).b;
    await page.selectOption('#backend-strategy','no');await page.reload();await page.locator('[data-b4="retry"]:enabled').waitFor();assert.ok((await page.locator('section.backend-warning').innerText()).includes('Original strategy selective'));
    const count=chatCalls(h).length;await page.click('[data-b4="check"]');await idle(page);assert.equal(chatCalls(h).length,count);assert.equal(await page.locator('#backend-message').isDisabled(),true);
    await page.click('[data-b4="retry"]');assert.equal(chatCalls(h).length,count);assert.ok((await page.locator('#modal').innerText()).includes('not a read-only check'));await page.click('[data-b4="confirm-retry"]');await page.locator('#backend-message:enabled').waitFor();assert.deepEqual(chatCalls(h).at(-1).b,original);assert.equal(s.sessions.find(x=>x.session_id===72).turn_count,5);
  });
  await scenario('legacy cards and missing/invalid snapshots are not invented as empty lists',async()=>{
    const rows=s.history.get(72);rows.push(f.history({message_id:s.messageId++,turn_id:6,text:'旧卡片',snapshot_status:'legacy',recommendations:[{movie_id:9,reason:'旧理由',used_memory_ids:[]}]}),f.history({message_id:s.messageId++,turn_id:7,text:'损坏快照',snapshot_status:'invalid',recommendations:null}),f.history({message_id:s.messageId++,turn_id:8,text:'合法空推荐',recommendations:[]}));
    await page.click('#backend-refresh');await idle(page);for(const turn of [6,7,8])await page.locator(`[data-history-turn="${turn}"] .backend-round > summary`).click();assert.ok((await page.locator('#messages').innerText()).includes('Film ID 9'));assert.ok((await page.locator('#messages').innerText()).includes('cannot be treated as an empty result'));assert.ok((await page.locator('#messages').innerText()).includes('This turn has no recommendations.'));
  });
  await scenario('four-field edit, null change, soft delete and deleted status filter',async()=>{
    await page.click('[data-page="memory"]');await page.click('[data-edit4="3"]');await page.selectOption('[name="sentiment"]','like');await page.selectOption('[name="seen"]','yes');await page.fill('[name="confidence"]','0.8');await page.selectOption('[name="layer"]','long');await page.click('#backend-edit button');await page.locator('#backend-modal-error').waitFor();assert.ok((await page.locator('#backend-modal-error').innerText()).includes('event'));assert.equal(s.memories[0].seen,'no');await page.selectOption('[name="layer"]','event');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});await idle(page);assert.equal(s.memories[0].seen,'yes');
    await page.click('[data-edit4="3"]');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});await idle(page);assert.ok((await page.locator('#backend-memory-change').innerText()).includes('no new log entry'));
    const originalHistory=JSON.stringify(s.history.get(72));await page.click('[data-remove4="3"]');await page.click('[data-delete4="3"]');await page.locator('#modal').waitFor({state:'hidden'});await idle(page);assert.equal(s.memories[0].status,'deleted');assert.equal(JSON.stringify(s.history.get(72)),originalHistory);assert.equal(await page.locator('[data-edit4]').count(),0);
    await page.selectOption('#backend-memory-status','deleted');await idle(page);assert.ok((await page.locator('.memory-grid').innerText()).includes('Soft-deleted'));assert.equal(await page.locator('.statistics .stat').count(),4);
  });
  await scenario('503 end failure prevents creation and retains original sid',async()=>{
    await page.click('[data-page="chat"]');s.failEnd=true;const count=calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').length;await page.click('[data-b4="new"]');await idle(page);assert.equal(calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').length,count);assert.equal(await page.locator('#backend-session').inputValue(),'72');
  });
  await scenario('lost end acknowledgement is re-acknowledged with 200 before creating after refresh',async()=>{
    s.failEnd=false;s.loseEnd=true;await page.click('[data-b4="new"]');await idle(page);await page.reload();await idle(page);const before=calls.length;await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();const recent=calls.slice(before);assert.ok(recent.findIndex(c=>c.p.endsWith('/end'))<recent.findIndex(c=>c.p==='/api/v1/sessions'&&c.method==='POST'));assert.equal(s.sessions.length,2);
  });
  await scenario('lost create reply reuses creation ID; ended session remains readable',async()=>{
    s.loseCreate=true;await page.click('[data-b4="new"]');await idle(page);const create=calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').at(-1).b;await page.reload();await idle(page);await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();assert.deepEqual(calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').at(-1).b,create);assert.equal(s.sessions.length,3);
    await page.selectOption('#backend-session','72');await idle(page);assert.equal(await page.locator('#backend-message').isDisabled(),true);assert.ok((await page.locator('#messages').innerText()).includes('旧卡片'));
  });
  await scenario('backend4 responsive sizes and reduced-motion control remain usable',async()=>{
    await page.click('.orbit-avatar-trigger');await page.click('.avatar-option:has(input[value="cat"])');await page.click('.avatar-form button[type="submit"]');await page.locator('#avatar-picker').waitFor({state:'hidden'});assert.ok((await page.locator('#backend-notice').innerText()).includes('Astro Cat'));
    for(const viewport of [{width:1440,height:900},{width:375,height:812},{width:812,height:375}]){await page.setViewportSize(viewport);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'backend overflow '+viewport.width);}
    await page.emulateMedia({reducedMotion:'reduce'});await page.waitForFunction(()=>document.body.dataset.motion==='off');
    if(process.env.UI_SCREENSHOT_DIR){fs.mkdirSync(process.env.UI_SCREENSHOT_DIR,{recursive:true});await page.setViewportSize({width:1280,height:900});await page.screenshot({path:path.join(process.env.UI_SCREENSHOT_DIR,'backend4-handoff.png'),fullPage:true});}
  });
  await scenario('user switch isolates session, pending and receipts',async()=>{
    await page.fill('#backend-user','15003');await page.click('#backend-user-form button');await page.locator('[data-b4="new"]:enabled').waitFor();assert.equal(await page.locator('#backend-session').inputValue(),'');assert.equal(await page.locator('[data-receipt]').count(),0);assert.equal(await page.locator('#messages [data-history-turn]').count(),0);
  });
  // Use a separate context for each unresolved error so tests never clear product pending.
  await h.close();
  await scenario('new invalid input is rejected before pending; initial HTTP 400 permits correction',async()=>{
    const x=await harness(browser,{existing:true});await send(x.page,'x'.repeat(10001));await idle(x.page);assert.equal(chatCalls(x).length,0);assert.equal(await x.page.evaluate(prefix=>localStorage.getItem(prefix+'chat:72'),prefix(15002)),null);
    x.s.chatError={status:400,code:'invalid_message'};await send(x.page,'新的消息');await idle(x.page);assert.equal(await x.page.locator('#backend-message').isDisabled(),false);assert.equal(await x.page.locator('section.backend-warning').count(),0);
    x.s.chatError=null;await send(x.page,'已修正消息');await x.page.locator('#backend-message:enabled').waitFor();assert.notEqual(chatCalls(x)[0].b.request_id,chatCalls(x)[1].b.request_id);await x.close();
  });
  await scenario('legacy pending without attempt metadata remains unresolved after a later 400',async()=>{
    const x=await harness(browser,{existing:true}),original={user_id:15002,session_id:72,request_id:'legacy-unknown-id',strategy:'all',message:'旧版本未确认消息'};
    await x.page.evaluate(({prefix,original})=>localStorage.setItem(prefix+'chat:72',JSON.stringify(original)),{prefix:prefix(15002),original});await x.page.reload();await idle(x.page);x.s.chatError={status:400,code:'invalid_message'};
    await manualReplay(x.page);await idle(x.page);assert.equal(await x.page.locator('#backend-message').isDisabled(),true);assert.ok((await x.page.locator('section.backend-warning').innerText()).includes(original.request_id));assert.deepEqual(chatCalls(x)[0].b,original);await x.close();
  });
  for(const [status,code] of [[409,'request_in_progress'],[409,'request_needs_recovery'],[409,'request_failed'],[409,'retry_disabled'],[409,'request_conflict'],[413,'response_too_large'],[500,'invalid_stored_response'],[503,'registration_unknown']]){
    await scenario(`synthetic mapped error ${status}/${code} stops replay and survives reload`,async()=>{
      const x=await harness(browser,{existing:true});x.s.chatError={status,code};await send(x.page,'保留请求');await idle(x.page);assert.ok((await x.page.locator('section.backend-warning').innerText()).includes(code));assert.equal(await x.page.locator('[data-b4="retry"]').count(),0);const original=chatCalls(x)[0].b;
      await x.page.click('[data-b4="check"]');await idle(x.page);await x.page.reload();await idle(x.page);assert.equal(chatCalls(x).length,1);assert.equal(await x.page.locator('#backend-message').isDisabled(),true);assert.ok((await x.page.locator('section.backend-warning').innerText()).includes(original.request_id));await x.close();
    });
  }
  await scenario('health real permits explicit writes; unknown disables writes',async()=>{
    const x=await harness(browser,{existing:true});x.s.mode='real';await x.page.click('#backend-refresh');await x.page.waitForFunction(()=>document.querySelector('.subbar').textContent.includes('Real dependencies'));assert.equal(await x.page.locator('#backend-message').isDisabled(),false);
    x.s.healthFail=true;await x.page.click('#backend-refresh');await x.page.waitForFunction(()=>document.querySelector('.subbar').textContent.includes('Unknown'));assert.equal(await x.page.locator('[data-b4="new"]').isDisabled(),true);
    x.s.healthFail=false;x.s.mode='mock';await x.page.click('#backend-refresh');await x.page.locator('#backend-message:enabled').waitFor();assert.equal(chatCalls(x).length,0);await x.close();
  });
  await scenario('late response from previous user cannot overwrite the newly selected user',async()=>{
    const x=await harness(browser,{existing:true});x.s.chatMode='hold';await send(x.page,'旧用户延迟响应');while(!x.s.release)await new Promise(resolve=>setTimeout(resolve,10));
    await x.page.fill('#backend-user','15003');await x.page.click('#backend-user-form button');await x.page.locator('[data-b4="new"]:enabled').waitFor();x.s.release();
    assert.equal(await x.page.locator('#backend-session').inputValue(),'');assert.equal(await x.page.locator('[data-receipt]').count(),0);assert.ok(!(await x.page.locator('#view').innerText()).includes('旧用户延迟响应'));
    assert.notEqual(await x.page.evaluate(prefix=>localStorage.getItem(prefix+'chat:72'),prefix(15002)),null);await x.close();
  });
  await scenario('late backend reply cannot overwrite demo; demo library/poster/watch/avatar/motion survive',async()=>{
    const x=await harness(browser,{existing:true});x.s.chatMode='hold';await send(x.page,'延迟响应');await x.page.waitForFunction(prefix=>Object.keys(localStorage).includes(prefix+'chat:72'),prefix(15002));
    while(!x.s.release)await new Promise(resolve=>setTimeout(resolve,10));await x.page.selectOption('#mode-select','demo');await x.page.waitForFunction(()=>document.body.dataset.mode==='demo');x.s.release();
    await x.page.locator('#message-input').waitFor();await x.page.click('[data-page="library"]');await x.page.locator('.feature-card').waitFor();assert.ok(await x.page.locator('.poster img').evaluate(img=>img.complete&&img.naturalWidth>0));await x.page.click('[data-page="watch"]');assert.ok((await x.page.locator('#view').innerText()).includes('Watchlist'));assert.ok(!(await x.page.locator('#view').innerText()).includes('延迟响应'));
    await x.page.click('.orbit-avatar-trigger');await x.page.locator('#avatar-picker[open]').waitFor();await x.page.keyboard.press('Escape');assert.equal(await x.page.locator('.orbit-motion-toggle').count(),1);
    for(const viewport of [{width:1440,height:900},{width:375,height:812},{width:812,height:375}]){await x.page.setViewportSize(viewport);assert.ok(await x.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'demo overflow '+viewport.width);}await x.close();
  });
  await scenario('shared illustrated chat shell and help appear in backend4 and demo',async()=>{
    const x=await harness(browser,{existing:true});
    for(const selector of ['.page-head','.orbit-porthole','.chat-layout','.conversation','.recommend-panel','.orbit-welcome-guide'])assert.equal(await x.page.locator(selector).count(),1);
    await x.page.click('#about');assert.ok((await x.page.locator('#modal').innerText()).includes('pending requests'));await x.page.click('[data-action="close"]');
    await x.page.selectOption('#mode-select','demo');await x.page.locator('#message-input').waitFor();
    for(const selector of ['.page-head','.orbit-porthole','.chat-layout','.conversation','.recommend-panel','.orbit-welcome-guide'])assert.equal(await x.page.locator(selector).count(),1);
    await x.close();
  });
  await scenario('one chat refresh uses two GETs, keeps draft on refresh and clears it after acknowledgement',async()=>{
    const x=await harness(browser,{existing:true});await x.page.fill('#backend-message','保留草稿');await x.page.reload();await idle(x.page);assert.equal(await x.page.inputValue('#backend-message'),'保留草稿');
    const before=x.calls.length;await send(x.page,'成功发送');await x.page.locator('#backend-message:enabled').waitFor();
    const calls=x.calls.slice(before);assert.equal(calls.filter(c=>c.method==='GET').length,2);assert.equal(chatCalls(x).length,1);assert.ok(calls.some(c=>c.search.includes('last_n=20')));assert.equal(await x.page.inputValue('#backend-message'),'');await x.close();
  });
  await scenario('500-turn history loads 20 then 40 through last_n; complete export never expands DOM',async()=>{
    const x=await harness(browser,{existing:true});x.s.sessions[0].turn_count=500;
    x.s.history.set(72,Array.from({length:500},(_,i)=>[f.history({message_id:i*2+1,turn_id:i+1,role:'user',text:'长会话'+i,strategy:null,recommendations:null,snapshot_status:'missing'}),f.history({message_id:i*2+2,turn_id:i+1})]).flat());
    await x.page.click('#backend-refresh');await idle(x.page);assert.equal(await x.page.locator('[data-history-turn]').count(),40);assert.equal(await x.page.locator('[data-history-turn="1"]').count(),0);
    const before=x.calls.length;await x.page.click('[data-b4="more"]');await idle(x.page);assert.equal(await x.page.locator('[data-history-turn]').count(),80);assert.equal(x.calls.slice(before).length,1);assert.ok(x.calls.at(-1).search.includes('last_n=40'));
    const [download]=await Promise.all([x.page.waitForEvent('download'),x.page.click('[data-b4="export-history"]')]);await idle(x.page);const exported=JSON.parse(fs.readFileSync(await download.path(),'utf8'));
    assert.equal(exported.messages.length,1000);assert.equal(await x.page.locator('[data-history-turn]').count(),80);assert.ok(!x.calls.at(-1).search.includes('last_n'));
    await x.close();
  });
  await scenario('pending export contains original body and mode change never replays against another dependency',async()=>{
    const x=await harness(browser,{existing:true});x.s.chatMode='network-before';await send(x.page,'待核查内容');await x.page.locator('[data-b4="retry"]:enabled').waitFor();const original=chatCalls(x)[0].b;
    await x.page.selectOption('#backend-strategy','all');await x.page.locator('.backend-pending-center > summary').click();const [download]=await Promise.all([x.page.waitForEvent('download'),x.page.click('[data-b4="export-pending"]')]);
    const exported=JSON.parse(fs.readFileSync(await download.path(),'utf8'));assert.deepEqual(exported.requests[0].body,original);assert.equal(exported.requests[0].meta.dependency_mode,'mock');
    x.s.mode='real';await x.page.click('#backend-refresh');await idle(x.page);assert.equal(await x.page.locator('[data-b4="retry"]').count(),0);assert.equal(chatCalls(x).length,1);await x.close();
  });
  await scenario('another tab cannot write while first tab has a held request',async()=>{
    const x=await harness(browser,{existing:true});x.s.chatMode='hold';await send(x.page,'跨标签页原请求');while(!x.s.release)await new Promise(resolve=>setTimeout(resolve,10));
    const other=await x.context.newPage();await other.goto('http://127.0.0.1:8765/');await idle(other);const count=x.calls.filter(c=>c.method==='POST').length;
    await other.click('[data-b4="new"]');await idle(other);assert.ok((await other.locator('#backend-notice').innerText()).includes('user_busy'));assert.equal(x.calls.filter(c=>c.method==='POST').length,count);
    x.s.release();await x.page.locator('#backend-message:enabled').waitFor();assert.equal(chatCalls(x).length,1);await other.close();await x.close();
  });
  await scenario('configuring a different backend origin restores its own account and pending context',async()=>{
    const x=await harness(browser,{existing:true});await x.page.locator('.backend-connection > summary').click();await x.page.fill('#backend-origin','https://example.com');await x.page.click('#backend-origin-form button');assert.ok((await x.page.locator('#backend-notice').innerText()).includes('invalid_origin'));assert.equal(await x.page.inputValue('#backend-session'),'72');await x.close();
  });
  await scenario('demo unknown chat survives reload, blocks changed content and manually replays the original ID',async()=>{
    const x=await harness(browser,{existing:true});await x.page.selectOption('#mode-select','demo');await x.page.locator('#message-input').waitFor();
    const sent=[];let lose=true;
    await x.context.route('http://127.0.0.1:8765/api/v1/demo/sessions/demo-session/messages',async route=>{sent.push(route.request().postDataJSON());if(lose)return route.abort('failed');return route.fulfill({contentType:'application/json',body:JSON.stringify({reply:'原请求结果',recommendations:[],used_memory_ids:[],memory_changes:[]})});});
    await x.page.fill('#message-input','演示未决消息');await x.page.click('#chat-form .send');await x.page.locator('[data-action="retry-pending"]:enabled').waitFor();const original=sent[0];
    await x.page.reload();await x.page.locator('[data-action="retry-pending"]:enabled').waitFor();assert.equal(await x.page.locator('#message-input').isDisabled(),true);assert.ok((await x.page.locator('section.backend-warning').innerText()).includes(original.request_id));
    await x.page.click('[data-action="check-pending"]');assert.equal(sent.length,1);lose=false;await x.page.click('[data-action="retry-pending"]');await x.page.click('[data-action="confirm-retry-demo"]');await x.page.locator('#message-input:enabled').waitFor();assert.deepEqual(sent,[original,original]);
    await x.close();
  });
  console.log(`Browser contract doubles: ${scenarios}/${scenarios} scenarios passed. No real backend4 HTTP/CORS tests performed.`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
