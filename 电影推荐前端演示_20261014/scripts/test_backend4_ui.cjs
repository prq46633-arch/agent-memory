// Browser contract doubles only. No request reaches a real backend4 HTTP service.
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const frontend=path.resolve(__dirname,'../frontend');
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.BROWSER_CHANNEL?{channel:process.env.BROWSER_CHANNEL}:{})});
 try{
  const context=await browser.newContext(),page=await context.newPage(),errors=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  let sessions=[],history={},next=72,failChat=false,partial=false,failEnd=false,failCreate=false,createResults=new Map(),holdChat=false,releaseChat;
  const memories=[{memory_id:3,status:'active',type:'movie',movie_title:'测试影片',layer:'event',seen:'no',sentiment:'want',confidence:.7}];
  const demoMovie={id:'F01',title:'星海回声',genre:'科幻',year:2024,duration:100,tagline:'演示影片',reasons:['演示理由'],memory_ids:[]};
  const demoSession={id:'demo-session',title:'演示对话',created_at:'2026-10-28T00:00:00Z'};
  await context.route('http://127.0.0.1:8765/**',async route=>{
   const url=new URL(route.request().url()),name=url.pathname==='/'?'index.html':url.pathname.replace('/static/','');
   if(url.pathname.startsWith('/api/')){
    const data=url.pathname.endsWith('/state')?{memories:[],sessions:[demoSession],changes:[],movies:[demoMovie],genres:['科幻']}:url.pathname.endsWith('/sessions/demo-session')?{session:demoSession,messages:[]}:demoSession;
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
   }
   const file=path.join(frontend,name);if(!file.startsWith(frontend)||!fs.existsSync(file))return route.fulfill({status:404});
   const ext=path.extname(file),types={'.js':'application/javascript','.html':'text/html','.css':'text/css','.png':'image/png','.svg':'image/svg+xml'};
   await route.fulfill({body:fs.readFileSync(file),contentType:types[ext]||'application/octet-stream'});
  });
  await context.route('http://127.0.0.1:8000/**',async route=>{
   const request=route.request(),url=new URL(request.url()),p=url.pathname,b=request.postDataJSON(),method=request.method();calls.push({p,b,method,search:url.search});
   const json=(data,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
   if(p==='/api/v1/sessions'&&method==='POST'){
    if(!createResults.has(b.request_id)){const s={session_id:next++,status:'active',title:'测试会话'};sessions.push(s);history[s.session_id]=[];createResults.set(b.request_id,s);}
    if(failCreate){failCreate=false;return route.abort('failed');}return json({session:createResults.get(b.request_id)});
   }
   if(p==='/api/v1/sessions')return json({sessions});
   if(p.endsWith('/end')){if(failEnd)return json({code:'storage_unavailable',message:'结束失败'},503);const id=Number(p.split('/')[4]);sessions.find(s=>s.session_id===id).status='ended';return json({session:sessions.find(s=>s.session_id===id)});}
   if(p.endsWith('/messages'))return json({messages:history[Number(p.split('/')[4])]});
   if(p.startsWith('/api/v1/sessions/'))return json({session:sessions.find(s=>s.session_id===Number(p.split('/')[4]))});
   if(p==='/api/v1/chat'){
    if(holdChat)await new Promise(resolve=>{releaseChat=resolve;});
    if(failChat)return route.abort('failed');
    const result={request_id:b.request_id,session_id:b.session_id,turn_id:1,strategy:b.strategy,status:partial?'partial_success':'success',reply:'已完成测试',recommendations:[{movie_id:8,reason:'测试理由',used_memory_ids:[]}],used_memory_ids:[],recommendation_status:partial?'generated':'saved',usage_feedback_status:partial?'unknown':'confirmed',write_status:{assistant_message:partial?'unknown':'confirmed'},failed_steps:partial?[{step:'assistant_message_save',code:'dependency_error'}]:[]};
    history[b.session_id].push({role:'user',text:b.message});if(!partial)history[b.session_id].push({...result,role:'assistant',text:result.reply});return json(result);
   }
   if(p.includes('/users/'))return json({memories});
   if(p==='/api/v1/memories/3'){if(method==='PATCH')Object.assign(memories[0],b.fields);else memories[0].status='deleted';return json({memory:memories[0]});}
   return json({code:'unexpected_route',message:p},404);
  });
  await page.goto('http://127.0.0.1:8765/');
  await page.evaluate(()=>{localStorage.setItem('yingji:mode','backend4');localStorage.setItem('yingji:backend4:user','15002');});
  await page.reload();await page.locator('[data-b4="new"]:enabled').waitFor();
  await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();
  assert.equal(calls.find(c=>c.p==='/api/v1/sessions'&&c.method==='POST').b.user_id,15002);
  for(const strategy of ['no','all','selective']){await page.selectOption('#backend-strategy',strategy);await page.fill('#backend-message','电影 '+strategy);await page.click('#backend-chat button');await page.locator('#backend-message:enabled').waitFor();}
  assert.deepEqual(calls.filter(c=>c.p==='/api/v1/chat').map(c=>c.b.strategy),['no','all','selective']);
  assert.ok(calls.filter(c=>c.p==='/api/v1/chat').every(c=>c.b.session_id===72));
  assert.ok((await page.locator('#messages').innerText()).includes('电影 ID 8'));assert.ok(!(await page.locator('#messages').innerText()).includes('时长'));
  if(process.env.UI_SCREENSHOT_DIR){fs.mkdirSync(process.env.UI_SCREENSHOT_DIR,{recursive:true});await page.screenshot({path:path.join(process.env.UI_SCREENSHOT_DIR,'backend4.png'),fullPage:true});}
  failChat=true;await page.fill('#backend-message','未知结果');await page.click('#backend-chat button');await page.locator('[data-b4="retry"]:enabled').waitFor();
  const original=calls.filter(c=>c.p==='/api/v1/chat').at(-1).b;
  await page.selectOption('#backend-strategy','no');await page.reload();await page.locator('[data-b4="retry"]:enabled').waitFor();
  assert.ok((await page.locator('.backend-warning').innerText()).includes('selective'));
  const before=calls.filter(c=>c.p==='/api/v1/chat').length;await page.click('[data-b4="check"]');await page.locator('[data-b4="retry"]:enabled').waitFor();assert.equal(calls.filter(c=>c.p==='/api/v1/chat').length,before);
  failChat=false;partial=true;await page.click('[data-b4="retry"]');await page.locator('#backend-message:enabled').waitFor();assert.deepEqual(calls.filter(c=>c.p==='/api/v1/chat').at(-1).b,original);
  assert.equal(await page.locator('.backend-warning').count(),0);assert.ok((await page.locator('#messages').innerText()).includes('partial_success'));
  await page.reload();await page.locator('#backend-message:enabled').waitFor();assert.ok((await page.locator('#messages').innerText()).includes('partial_success'));
  history[72].push({role:'assistant',text:'旧历史',status:null,recommendations:[{movie_id:9}]});await page.reload();await page.locator('#backend-message:enabled').waitFor();assert.ok((await page.locator('#messages').innerText()).includes('执行状态：未知'));
  await page.click('[data-page="memory"]');await page.click('[data-edit4="3"]');await page.selectOption('[name="sentiment"]','like');await page.selectOption('[name="seen"]','yes');await page.fill('[name="confidence"]','0.8');await page.click('#backend-edit button');await page.locator('#modal').waitFor({state:'hidden'});assert.equal(memories[0].seen,'yes');
  await page.click('[data-remove4="3"]');assert.ok((await page.locator('#modal').innerText()).includes('历史消息与推荐不会清空'));await page.click('[data-delete4="3"]');await page.locator('#modal').waitFor({state:'hidden'});assert.equal(memories[0].status,'deleted');
  await page.click('[data-page="chat"]');failEnd=true;const creates=calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').length;await page.click('[data-b4="new"]');await page.locator('[data-b4="new"]:enabled').waitFor();assert.equal(calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').length,creates);
  failEnd=false;failCreate=true;await page.click('[data-b4="new"]');await page.locator('[data-b4="new"]:enabled').waitFor();const createBody=calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').at(-1).b;await page.reload();await page.locator('[data-b4="new"]:enabled').waitFor();await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();assert.deepEqual(calls.filter(c=>c.p==='/api/v1/sessions'&&c.method==='POST').at(-1).b,createBody);assert.equal(sessions.length,2);
  await page.selectOption('#backend-session','72');await page.locator('[data-b4="new"]:enabled').waitFor();assert.equal(await page.locator('#backend-message').isDisabled(),true);
  await page.fill('#backend-user','15003');await page.click('#backend-user-form button');await page.waitForFunction(()=>localStorage.getItem('yingji:backend4:user')==='15003');await page.locator('[data-b4="new"]:enabled').waitFor();assert.equal(await page.locator('#backend-session').inputValue(),'');
  for(const viewport of [{width:1440,height:900},{width:375,height:812},{width:812,height:375}]){await page.setViewportSize(viewport);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'horizontal overflow '+viewport.width);}
  await page.emulateMedia({reducedMotion:'reduce'});await page.waitForFunction(()=>document.body.dataset.motion==='off');
  await page.click('[data-b4="new"]');await page.locator('#backend-message:enabled').waitFor();
  holdChat=true;await page.fill('#backend-message','延迟响应测试');await page.click('#backend-chat button');await page.waitForFunction(()=>Object.keys(localStorage).some(k=>k.startsWith('yingji:backend4:15003:chat:')));
  await page.selectOption('#mode-select','demo');await page.waitForFunction(()=>document.body.dataset.mode==='demo');if(releaseChat)releaseChat();assert.equal(await page.locator('#backend-user').count(),0);assert.equal(await page.locator('[data-page="library"]').isDisabled(),false);
  await page.locator('#message-input').waitFor();await page.click('[data-page="library"]');await page.locator('.feature-card').waitFor();assert.ok((await page.locator('#view').innerText()).includes('星海回声'));
  assert.equal(await page.locator('.poster img').evaluate(img=>img.complete&&img.naturalWidth>0),true);
  await page.click('[data-page="watch"]');assert.ok((await page.locator('#view').innerText()).includes('观影清单'));
  assert.ok(!(await page.locator('#view').innerText()).includes('延迟响应测试'));
  await page.click('.orbit-avatar-trigger');await page.locator('#avatar-picker[open]').waitFor();await page.keyboard.press('Escape');
  for(const viewport of [{width:1440,height:900},{width:375,height:812},{width:812,height:375}]){await page.setViewportSize(viewport);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'demo horizontal overflow '+viewport.width);}
  if(process.env.UI_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.UI_SCREENSHOT_DIR,'demo.png'),fullPage:true});
  assert.deepEqual(errors,[]);console.log('Browser contract-double flows: PASS (strategies, history, partial, pending/reload, session sequence, memory, isolation, responsive, reduced motion). Not real backend4 integration.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
