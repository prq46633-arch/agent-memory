// Pure client contract tests: no browser, HTTP server, model or business data.
const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/viewing-ui.js'),'utf8');
class ApiError extends Error{constructor(status,code,message){super(message);this.status=status;this.code=code;}}
function harness(){
  const storage=new Map(),calls=[],receipts=new Map();let job,loseAck=false,invalid=false,uid=7;
  const m={movie_id:1,title:'Film <1>',year:2001,genres:['Comedy'],wanted:false,sentiment:'neutral',version:0,updated_at:null,watch_count:0,viewings:[]};
  const scope={MovieAPI:{ApiError},AppI18n:{language:'en',t:x=>x},localStorage:{getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    crypto:{randomUUID:()=>`request-${calls.length}`},URLSearchParams,Intl,Date,FormData:class{},addEventListener(){},
    document:{querySelectorAll:()=>[],querySelector:s=>s==='#modal'?{close(){}}:null}};
  vm.createContext(scope);vm.runInContext(source,scope);
  const api={origin:'http://127.0.0.1:8002',async call(p,method,body,check){
    calls.push({p,method,body:body&&JSON.parse(JSON.stringify(body))});let result;
    if(p==='/viewing/capabilities')result={version:'personal-viewing-v1',actions:['want']};
    else if(p.includes('/movies/'))result={...m};
    else if(method==='POST'){
      if(receipts.has(body.request_id))result=receipts.get(body.request_id);
      else{m.wanted=true;m.version++;result={request_id:body.request_id,item:{...m}};receipts.set(body.request_id,result);}
      if(loseAck){loseAck=false;throw new ApiError(0,'network_error','Lost acknowledgement');}
      if(invalid)result={...result,item:{...m,movie_id:999}};
    }else result={items:m.version?[{...m}]:[],counts:{wanted:+m.wanted,watched:0,rated:0},genres:['Comedy'],total:+!!m.version,offset:0,limit:24};
    return check(JSON.parse(JSON.stringify(result)));
  }};
  const controller=scope.PersonalViewing.create({api,context:()=>({uid,busy:false}),refresh(){},dialog(){},report(){},write:fn=>fn(),task:fn=>{job=fn();}});
  return {controller,storage,calls,m,set loseAck(v){loseAck=v},set invalid(v){invalid=v},set uid(v){uid=v},run:()=>job,
    click(action,extra={}){controller.click({dataset:{viewing:action,film:'1',...extra}});return job;}};
}
test('a lost acknowledgement keeps the exact body and retry does not repeat a change',async()=>{
  const h=harness();await h.controller.load();h.loseAck=true;
  await assert.rejects(h.click('want'),/Lost acknowledgement/);
  const first=h.calls.find(x=>x.method==='POST').body;
  assert.equal(h.m.version,1);assert.equal(h.storage.size,1);
  await h.click('retry');const posts=h.calls.filter(x=>x.method==='POST');
  assert.deepEqual(posts[1].body,first);assert.equal(h.m.version,1);
  assert.equal([...h.storage.keys()].filter(k=>k.endsWith(':pending')).length,0);
});
test('a second operation is stopped while the original request is unconfirmed',async()=>{
  const h=harness();await h.controller.load();h.loseAck=true;await assert.rejects(h.click('want'));
  const count=h.calls.length;await assert.rejects(h.click('unwant'),/awaiting confirmation/);
  assert.equal(h.calls.length,count);
});
test('a malformed or wrong-film response cannot clear the saved request',async()=>{
  const h=harness();await h.controller.load();h.invalid=true;await assert.rejects(h.click('want'),/Invalid viewing response/);
  assert.equal([...h.storage.keys()].filter(k=>k.endsWith(':pending')).length,1);
});
test('saved operations stay scoped to the original user and HTML is escaped',async()=>{
  const h=harness();await h.controller.load();await h.click('want');
  assert.match(h.controller.render(),/Film &lt;1&gt;/);assert.doesNotMatch(h.controller.render(),/<1>/);
  h.uid=8;const before=h.calls.length;await h.click('retry');assert.equal(h.calls.length,before);
});
