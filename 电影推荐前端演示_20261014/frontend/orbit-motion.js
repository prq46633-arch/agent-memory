'use strict';
// Motion stays independent of recommendation, memory and conversation state.
const orbitMotion=(()=>{
  const preference=matchMedia('(prefers-reduced-motion: reduce)');
  let enabled=true,lastPage=null;
  try{enabled=localStorage.getItem('yingji:'+(localStorage.getItem('yingji:mode')==='backend4'?'backend4':'demo')+':motion')!=='off'}catch{}
  const toggle=document.createElement('button');
  toggle.type='button';toggle.className='orbit-motion-toggle';
  const subbar=document.querySelector('.subbar');
  const tools=document.createElement('div');tools.className='orbit-subbar-tools';
  const history=subbar.querySelector('[data-action="history"]');
  if(history)tools.append(history);
  tools.append(toggle);subbar.append(tools);
  function sync(){
    const active=enabled&&!preference.matches;
    document.body.dataset.motion=active?'on':'off';
    toggle.setAttribute('aria-pressed',String(active));
    toggle.textContent=active?'Motion: On':'Motion: Off';
    toggle.disabled=preference.matches;
    toggle.title=preference.matches?'Following your system preference for reduced motion':'Enable or pause page animations';
  }
  toggle.addEventListener('click',()=>{enabled=!enabled;try{localStorage.setItem('yingji:'+(localStorage.getItem('yingji:mode')==='backend4'?'backend4':'demo')+':motion',enabled?'on':'off')}catch{}sync()});
  preference.addEventListener('change',sync);
  const visibility=()=>document.body.classList.toggle('orbit-tab-hidden',document.hidden);
  document.addEventListener('visibilitychange',visibility);
  visibility();sync();
  return {decorate(view,route){
    // Existing search/filter renders must not replay the page entrance.
    if(route!==lastPage){view.querySelector('.page')?.classList.add('orbit-page-enter');lastPage=route}
    // Keep the decorative orbit in phase across DOM re-renders.
    view.style.setProperty('--orbit-phase',`${-(performance.now()%7200)}ms`);
  }};
})();
