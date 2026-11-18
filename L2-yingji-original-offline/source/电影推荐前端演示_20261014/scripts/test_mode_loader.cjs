// Startup failures must expose recovery without altering stored requests or sending writes.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../frontend/mode-loader.js'),'utf8');

function boot({mode='backend4',storageBlocked=false,missing,build='test-build'}={}){
  const saved=new Map([['yingji:mode',mode],['pending-request','keep-original-body']]);
  const listeners=new Map(),timers=new Set(),scripts=[];
  let placeholder=true,reloads=0,watcher;
  const element=tag=>({tag,children:[],attributes:{},append(...nodes){this.children.push(...nodes);},setAttribute(k,v){this.attributes[k]=v;}});
  const view=element('main');
  view.querySelector=()=>placeholder?{}:null;
  view.replaceChildren=(...nodes)=>{view.children=nodes;placeholder=false;};
  const select=element('select'),body=element('body');body.dataset={};body.append=script=>scripts.push(script);
  const noop=()=>{};
  class Journal{prune(){}archiveFailedChat(){}}
  class Backend4{visibility(){}saveMemories(){}saveFeedback(){}}
  const presentation=Object.fromEntries(['chat','workspace','memoryPanel','pendingCenter','activity','sessionDetails','memoryDetails','strategyHelp','failedRequestReview'].map(key=>[key,noop]));
  const scope={document:{documentElement:{dataset:{appBuild:build}},body,querySelector:selector=>selector==='#view'?view:select,createElement:element},
    RecommendationFeedback:{create:noop},MemoryInputUI:{create:noop},PersonalViewing:{create:noop},SessionLabels:{label:noop},MovieAPI:{request:noop,Backend4,Journal,canArchiveFailure:noop},MovieHistory:{HistoryWindow:noop},MovieUI:{chatLayout:noop},BackendPresentation:presentation,DemoCopy:{text:noop},
    localStorage:{getItem(key){if(storageBlocked)throw Error('storage denied');return saved.get(key)??null;},setItem:(k,v)=>saved.set(k,v)},
    location:{reload(){reloads++;}},
    window:{addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:name=>listeners.delete(name)},
    setTimeout(fn){timers.add(fn);return fn;},clearTimeout:fn=>timers.delete(fn),
    MutationObserver:class{constructor(fn){watcher=fn;}observe(){}disconnect(){watcher=null;}}};
  if(missing==='Journal.prune')delete Journal.prototype.prune;
  else if(missing==='Backend4.visibility')delete Backend4.prototype.visibility;
  else if(missing==='Journal.archiveFailedChat')delete Journal.prototype.archiveFailedChat;
  else if(missing==='MovieAPI.canArchiveFailure')delete scope.MovieAPI.canArchiveFailure;
  else if(missing==='BackendPresentation.failedRequestReview')delete presentation.failedRequestReview;
  else if(missing)delete scope[missing];
  vm.runInNewContext(source,scope);
  return {saved,scripts,select,view,listeners,timers,get reloads(){return reloads;},
    render(){placeholder=false;watcher?.();},
    failScript(){scripts[0].onerror();},
    error(name,event){listeners.get(name)?.(event);},
    timeout(){for(const fn of [...timers])fn();},
    text(){const read=node=>[node.textContent||'',...node.children.map(read)].join(' ');return read(view);},
    retry(){view.children[0].children.find(node=>node.tag==='button').onclick();}};
}
let count=0;
function test(name,fn){fn();count++;console.log('PASS '+name);}

test('a missing personal-viewing module stops startup and retains pending requests',()=>{
  const b=boot({missing:'PersonalViewing'});
  assert.equal(b.scripts.length,0);
  assert.match(b.text(),/viewing-ui.js/);
  assert.equal(b.saved.get('pending-request'),'keep-original-body');
});
test('fresh and legacy mode preferences always load the real backend application',()=>{
  for(const mode of ['demo','backend4',null,'unexpected']){
    const b=boot({mode});assert.match(b.scripts[0].src,/backend4-ui\.js\?v=test-build$/);
    assert.equal(b.select.onchange,undefined);assert.equal(b.saved.get('yingji:mode'),mode);
    b.render();assert.equal(b.listeners.size,0);assert.equal(b.timers.size,0);assert.equal(b.view.children.length,0);
  }
});
test('a failed script offers an accessible reload without changing pending data',()=>{
  const b=boot(),before=[...b.saved];b.failScript();assert.match(b.text(),/could not be downloaded/);
  assert.equal(b.view.children[0].attributes.role,'alert');assert.deepEqual([...b.saved],before);
  assert.equal(b.reloads,0);b.retry();assert.equal(b.reloads,1);assert.deepEqual([...b.saved],before);
});
test('runtime exceptions and rejected initialization promises replace the loading screen',()=>{
  for(const name of ['error','unhandledrejection']){const b=boot();b.error(name);assert.match(b.text(),/could not initialize/);assert.equal(b.timers.size,0);}
});
test('a stalled startup has a bounded wait and retains the original request',()=>{
  const b=boot();b.scripts[0].onload();b.timeout();assert.match(b.text(),/longer than expected/);
  assert.equal(b.saved.get('pending-request'),'keep-original-body');assert.equal(b.scripts.length,1);assert.equal(b.reloads,0);
});
test('unavailable storage produces recovery instructions instead of an uncaught startup failure',()=>{
  const b=boot({storageBlocked:true});assert.match(b.text(),/Browser storage is unavailable/);assert.equal(b.scripts.length,0);
});
test('a late script error cannot replace an initialized page',()=>{
  const b=boot();b.render();b.failScript();assert.equal(b.view.children.length,0);assert.equal(b.reloads,0);
});
test('a stale or missing shared component stops before loading the mode script and retains pending data',()=>{
  for(const missing of ['SessionLabels','RecommendationFeedback','MovieAPI','MovieUI','MovieHistory','BackendPresentation','Journal.prune','Journal.archiveFailedChat','Backend4.visibility','MovieAPI.canArchiveFailure','BackendPresentation.failedRequestReview']){
    const b=boot({missing});assert.match(b.text(),/missing or out of date/);assert.match(b.text(),/Unavailable components:/);
    assert.equal(b.scripts.length,0);assert.equal(b.saved.get('pending-request'),'keep-original-body');assert.equal(b.listeners.size,0);
  }
  const b=boot({mode:'demo',missing:'DemoCopy'});assert.equal(b.scripts.length,1);assert.match(b.scripts[0].src,/backend4-ui\.js/);
});
test('runtime diagnostics include the build, mode, actual exception and file location as text',()=>{
  const b=boot();b.error('error',{message:'Journal.prune is not a function <script>',filename:'http://127.0.0.1:8765/static/backend4-ui.js',lineno:12,colno:8});
  assert.match(b.text(),/Build: test-build/);assert.match(b.text(),/Mode: backend4/);assert.match(b.text(),/Journal\.prune is not a function <script>/);
  assert.match(b.text(),/backend4-ui\.js:12:8/);assert.match(b.text(),/Technical details/);
  const diagnostic=b.view.children[0].children.find(n=>n.tag==='details').children.find(n=>n.tag==='pre');
  assert.equal(diagnostic.children.length,0);assert.equal(b.reloads,0);
});
test('a rejected startup promise exposes its reason without altering stored requests',()=>{
  const b=boot(),before=[...b.saved];b.error('unhandledrejection',{reason:new Error('Saved request could not be read')});
  assert.match(b.text(),/Saved request could not be read/);assert.deepEqual([...b.saved],before);
});
test('every static script and stylesheet uses the same HTML build as the selected mode',()=>{
  const html=fs.readFileSync(path.join(__dirname,'../frontend/index.html'),'utf8'),build=html.match(/data-app-build="([^"]+)"/)[1];
  const urls=[...html.matchAll(/(?:src|href)="(\/static\/[^"?]+\.(?:js|css)(?:\?[^" ]*)?)"/g)].map(m=>m[1]);
  assert.ok(urls.length>=14);
  for(const url of urls)assert.equal(new URL(url,'http://127.0.0.1:8765').searchParams.get('v'),build,url);
  assert.equal(boot({build}).scripts[0].src,`/static/backend4-ui.js?v=${build}`);
});
console.log(`${count} startup checks passed`);
