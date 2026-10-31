'use strict';
// A new document is a hard context boundary: no old response can update a new mode/user.
(function(){
  const view=document.querySelector('#view');
  const build=document.documentElement.dataset.appBuild||'boot-20261030-session-visibility-1';
  let finished=false,timer,observer;
  function cleanup(){
    clearTimeout(timer);observer?.disconnect();
    window.removeEventListener('error',onError);
    window.removeEventListener('unhandledrejection',onError);
  }
  function complete(){
    if(!view.querySelector('[data-startup]')){finished=true;cleanup();}
  }
  function fail(message,technical=''){
    if(finished)return;
    finished=true;cleanup();view.setAttribute('aria-busy','false');
    const box=document.createElement('div');box.className='empty-state';box.setAttribute('role','alert');
    const title=document.createElement('h2');title.textContent='The page could not finish loading';
    const detail=document.createElement('p');detail.textContent=message;
    const note=document.createElement('p');note.textContent='Your saved conversations, drafts and pending requests are retained. Reloading does not resend messages.';
    const retry=document.createElement('button');retry.className='button primary';retry.textContent='Reload page';retry.onclick=()=>location.reload();
    box.append(title,detail,note,retry);
    const details=document.createElement('details'),summary=document.createElement('summary'),diagnostic=document.createElement('pre');
    summary.textContent='Technical details';
    diagnostic.textContent=`Build: ${build}\nMode: ${document.body.dataset.mode||'not selected'}${technical?'\n'+technical:''}`;
    diagnostic.setAttribute('style','white-space:pre-wrap;overflow-wrap:anywhere;text-align:left');
    details.append(summary,diagnostic);box.append(details);view.replaceChildren(box);
  }
  function onError(event){
    // Ignore later application errors once the initial screen has rendered.
    complete();
    if(finished)return;
    const reason=event?.error||event?.reason;
    const message=String(reason?.message||event?.message||reason||'No error details were provided by the browser.').slice(0,1500);
    const file=event?.filename?`\nSource: ${event.filename}:${event.lineno||0}:${event.colno||0}`:'';
    fail('A page script could not initialize. Reload to fetch the current files.',message+file);
  }
  window.addEventListener('error',onError);
  window.addEventListener('unhandledrejection',onError);
  observer=new MutationObserver(complete);observer.observe(view,{childList:true,subtree:true});
  timer=setTimeout(()=>fail('Loading is taking longer than expected. Check the local service, then reload the page.'),30000);
  let runMode;
  try{runMode=localStorage.getItem('yingji:mode')==='backend4'?'backend4':'demo';}
  catch{fail('Browser storage is unavailable. Allow site storage, then reload.');return;}
  document.body.dataset.mode=runMode;
  const modeSelect=document.querySelector('#mode-select');
  modeSelect.value=runMode;
  modeSelect.onchange=()=>{localStorage.setItem('yingji:mode',modeSelect.value);location.reload();};
  // Check shared files before starting a mode. A browser may still hold an older file.
  const shared=[
    ['api-client.js',()=>typeof globalThis.MovieAPI?.request==='function'],
    ['ui-shell.js',()=>typeof globalThis.MovieUI?.chatLayout==='function'],
    ['history-window.js',()=>typeof globalThis.MovieHistory?.HistoryWindow==='function']
  ];
  if(runMode==='backend4')shared.push(
    ['viewing-ui.js',()=>typeof globalThis.PersonalViewing?.create==='function'],
    ['api-client.js (backend4)',()=>typeof globalThis.MovieAPI?.Backend4?.prototype?.visibility==='function'&&typeof globalThis.MovieAPI?.Journal?.prototype?.prune==='function'&&typeof globalThis.MovieAPI?.Journal?.prototype?.archiveFailedChat==='function'&&typeof globalThis.MovieAPI?.canArchiveFailure==='function'],
    ['backend4-presentation.js',()=>['chat','workspace','memoryPanel','pendingCenter','activity','sessionDetails','memoryDetails','strategyHelp','failedRequestReview'].every(key=>typeof globalThis.BackendPresentation?.[key]==='function')]
  );
  else shared.push(['demo-copy.js',()=>typeof globalThis.DemoCopy?.text==='function']);
  const missing=shared.filter(([,ready])=>!ready()).map(([name])=>name);
  if(missing.length){
    fail('Some page files are missing or out of date. Reload to fetch a consistent version.',`Unavailable components: ${missing.join(', ')}`);return;
  }
  const modeScript=document.createElement('script');
  modeScript.src=`/static/${runMode==='backend4'?'backend4-ui':'app'}.js?v=${encodeURIComponent(build)}`;
  modeScript.onerror=()=>fail('The selected mode script could not be downloaded. Check the local service and reload.',`Script: ${modeScript.src}`);
  modeScript.onload=complete;
  document.body.append(modeScript);
})();
