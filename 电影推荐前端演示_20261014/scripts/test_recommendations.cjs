// Form logic and browser contract doubles. Real-model verification is performed separately.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {chromium}=require('playwright');
const {harness,idle}=require('./test_backend4_ui.cjs');
const frontend=path.resolve(__dirname,'../frontend'),scope={};
vm.createContext(scope);
for(const name of ['ui-shell.js','backend4-presentation.js'])vm.runInContext(fs.readFileSync(path.join(frontend,name),'utf8'),scope);
const {recommendationPrompt:prompt,recommendationForm:form}=scope.BackendPresentation;
let passed=0;
function check(name,fn){fn();passed++;console.log('PASS '+name);}
check('genre and exclusion are explicit session requests and free text is retained',()=>{
  const text=prompt({genre:'Sci-Fi',avoid:'Horror',notes:'  原始需求 😀  '});
  assert.match(text,/science fiction films/);assert.match(text,/avoid horror films/);assert.ok(text.endsWith('  原始需求 😀  '));
});
check('empty choices respect the selected strategy rather than inventing a preference',()=>{
  assert.match(prompt(),/when the selected memory strategy allows/);
});
check('contradictory, unsupported and oversized choices are rejected',()=>{
  assert.throws(()=>prompt({genre:'Comedy',avoid:'Comedy'}),/different genres/);
  assert.throws(()=>prompt({genre:'<script>'}),/listed genre/);
  assert.throws(()=>prompt({notes:'x'.repeat(10000)}),/10,000/);
});
check('form escapes saved input and clearly distinguishes simulated picks',()=>{
  const html=form({real:false,notes:'</textarea><script>alert(1)</script>',newSession:true});
  assert.ok(html.includes('&lt;/textarea&gt;'));assert.ok(!html.includes('<script>'));
  assert.match(html,/Mock simulation/);assert.match(html,/A new session will be created/);
});
const chatCalls=x=>x.calls.filter(c=>c.p==='/api/v1/chat');
const posts=x=>x.calls.filter(c=>c.method==='POST');
const prefix='yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8000')+':15002:';
(async()=>{
  const browser=await chromium.launch({headless:true,channel:process.env.BROWSER_CHANNEL||'msedge'});
  async function scenario(name,options,fn){
    const x=await harness(browser,options);
    try{await fn(x);passed++;console.log('PASS '+name);}finally{await x.close();}
  }
  try{
    await scenario('opening and cancelling the form preserves the chat draft without writes',{existing:true,healthMode:'real'},async x=>{
      await x.page.fill('#backend-message','Keep this draft');const before=posts(x).length;
      await x.page.click('[data-b4="recommend"]');await x.page.locator('#backend-recommend').waitFor();
      assert.equal(await x.page.inputValue('#recommend-notes'),'Keep this draft');
      await x.page.click('#backend-recommend [data-action="close"]');assert.equal(posts(x).length,before);
      assert.equal(await x.page.inputValue('#backend-message'),'Keep this draft');
    });
    await scenario('the form sends one request in the current session and selected strategy',{existing:true,healthMode:'real'},async x=>{
      await x.page.selectOption('#backend-strategy','all');await x.page.click('[data-b4="recommend"]');
      await x.page.selectOption('#recommend-genre','Sci-Fi');await x.page.selectOption('#recommend-avoid','Horror');
      await x.page.fill('#recommend-notes','Please explain the choices.');await x.page.click('#backend-recommend [type="submit"]');await idle(x.page);
      assert.equal(chatCalls(x).length,1);const body=chatCalls(x)[0].b;
      assert.equal(body.session_id,72);assert.equal(body.strategy,'all');assert.match(body.message,/science fiction/);assert.match(body.message,/avoid horror/);
      assert.equal(posts(x).length,1);assert.equal(await x.page.locator('.recommend-list [data-movie-card]').count(),1);
      assert.ok(await x.page.locator('#modal').isHidden());await x.page.reload();await idle(x.page);
      const pending=await x.page.evaluate(prefix=>Object.keys(localStorage).filter(k=>k.startsWith(prefix+'chat:')),prefix);
      assert.deepEqual(pending,[]);assert.equal(chatCalls(x).length,1);
    });
    await scenario('an unknown user can explicitly create a session and receive first picks',{existing:false,healthMode:'real'},async x=>{
      await x.page.click('[data-b4="recommend"]');await x.page.selectOption('#recommend-genre','Comedy');
      await x.page.click('#backend-recommend [type="submit"]');await idle(x.page);
      assert.equal(posts(x).filter(c=>c.p==='/api/v1/sessions').length,1);assert.equal(chatCalls(x).length,1);
      assert.equal(chatCalls(x)[0].b.session_id,x.s.sessions[0].session_id);assert.equal(posts(x).length,2);
    });
    await scenario('contradictory choices keep the form editable and issue no request',{existing:true,healthMode:'real'},async x=>{
      await x.page.click('[data-b4="recommend"]');await x.page.selectOption('#recommend-genre','Drama');await x.page.selectOption('#recommend-avoid','Drama');
      await x.page.click('#backend-recommend [type="submit"]');await x.page.locator('#backend-modal-error').waitFor();
      assert.match(await x.page.locator('#backend-modal-error').innerText(),/different genres/);assert.equal(posts(x).length,0);
      assert.equal(await x.page.inputValue('#recommend-genre'),'Drama');
    });
    await scenario('a lost response retains the exact request and blocks another recommendation',{existing:true,healthMode:'real'},async x=>{
      x.s.chatMode='network-after';await x.page.click('[data-b4="recommend"]');await x.page.selectOption('#recommend-genre','Sci-Fi');
      await x.page.click('#backend-recommend [type="submit"]');await idle(x.page);const original=chatCalls(x)[0].b;
      assert.equal(await x.page.locator('[data-b4="recommend"]').isDisabled(),true);
      await x.page.reload();await idle(x.page);assert.equal(chatCalls(x).length,1);
      const pending=await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'chat:72')),prefix);
      assert.deepEqual(pending,original);assert.equal(await x.page.locator('[data-b4="recommend"]').isDisabled(),true);
    });
    await scenario('real-model connection probes health and preserves each origin account and draft',{existing:true},async x=>{
      const realAccount='yingji:backend4:'+encodeURIComponent('http://127.0.0.1:8002')+':user',calls=[];
      await x.page.evaluate(key=>localStorage.setItem(key,'42'),realAccount);await x.page.fill('#backend-message','Mock-only draft');
      await x.context.route('http://127.0.0.1:8002/**',async route=>{
        const r=route.request();calls.push(r.method());assert.equal(r.method(),'GET');
        const data=r.url().endsWith('/health')?{status:'ok',dependency_mode:'real'}:r.url().includes('/sessions?')?{sessions:[]}:{memories:[]};
        await route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
      });
      await x.page.click('[data-b4="connect-real"]');await x.page.locator('[data-b4="recommend"]:enabled').waitFor();
      assert.equal(await x.page.inputValue('#backend-user'),'42');assert.ok(calls.length>=1);assert.equal(posts(x).length,0);
      assert.equal(await x.page.evaluate(prefix=>JSON.parse(localStorage.getItem(prefix+'draft:72')),prefix),'Mock-only draft');
      assert.equal(await x.page.inputValue('#backend-message'),'');
    });
    await scenario('an unavailable real service leaves the current connection unchanged',{existing:true},async x=>{
      await x.context.route('http://127.0.0.1:8002/**',route=>route.abort('failed'));
      await x.page.click('[data-b4="connect-real"]');await idle(x.page);
      assert.match(await x.page.locator('#backend-notice').innerText(),/network|connect|Network/i);
      assert.equal(await x.page.locator('[data-b4="connect-real"]').count(),1);assert.equal(posts(x).length,0);
    });
    console.log(`${passed} recommendation checks passed. Browser cases use contract doubles, not real model calls.`);
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
