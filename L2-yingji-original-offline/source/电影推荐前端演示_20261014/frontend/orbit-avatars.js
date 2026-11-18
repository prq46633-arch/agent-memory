'use strict';
// Browser-local appearance preferences; independent of recommendation and memory data.
const orbitAvatars=(()=>{
  const choices=[
    {id:'pioneer',name:'Stella',role:'A curious explorer',x:0,y:0},
    {id:'captain',name:'Atlas',role:'A steady navigator',x:100,y:0},
    {id:'companion',name:'Echo',role:'A gentle robotic companion',x:0,y:100},
    {id:'cat',name:'Astro Cat',role:'A cat roaming the galaxy',x:100,y:100},
    {id:'luna',name:'Luna',role:'A traveler chasing moonlight'},
    {id:'nova',name:'Nova',role:'A navigator collecting stories'},
    {id:'fox',name:'Ember',role:'A pilot full of inspiration'},
    {id:'rabbit',name:'Moon Rabbit',role:'A nimble lunar explorer'},
    {id:'owl',name:'Night Owl',role:'Your late-night movie companion'},
    {id:'sprout',name:'Sprout',role:'Let your curiosity grow'}
  ];
  const selected=new Map();
  const t=text=>globalThis.AppI18n?.t(text)||text;
  let account='demo',openingAccount,trigger,dialog,notify,connectUser;
  const desktop=matchMedia('(min-width: 901px)');
  desktop.addEventListener('change',()=>{if(trigger)paint();});
  const key=id=>'yingji:'+ (id.startsWith('backend4:')?id:'demo:'+id)+':avatar';
  const find=id=>choices.find(a=>a.id===id);
  function current(id){
    if(!selected.has(id)){
      let saved;try{saved=localStorage.getItem(key(id))}catch{}
      selected.set(id,find(saved)?saved:id==='guest'?'captain':'pioneer');
    }
    return find(selected.get(id));
  }
  function portrait(a,extra=''){
    const style=a.x!==undefined?`background-image:url('/static/assets/ui/portraits.png');background-size:200% 200%;background-position:${a.x}% ${a.y}%`:`background-image:url('/static/assets/avatars/${a.id}.png')`;
    return `<span class="orbit-portrait ${extra}" style="${style}" aria-hidden="true"></span>`;
  }
  function paint(){
    const a=current(account);
    const connection=desktop.matches&&connectUser;
    trigger.innerHTML=portrait(a)+`<span>${connection?'User connection':'My avatar'}</span>`;
    trigger.setAttribute('aria-label',connection?t('User connection'):`${t('Choose your chat avatar')} · ${a.name}`);
    trigger.setAttribute('aria-controls',connection?'backend-user-dialog':'avatar-picker');
    document.querySelectorAll('#view .avatar').forEach(el=>{
      el.classList.remove('orbit-user-avatar');
      el.classList.add('orbit-avatar-holder');
      el.innerHTML=portrait(a);
      el.setAttribute('role','img');el.setAttribute('aria-label',`${t('You')}：${a.name}`);
    });
  }
  function preview(a){
    dialog.querySelector('.avatar-preview').innerHTML=portrait(a)+`<div><span class="avatar-kicker">Your cinema companion</span><h3>${a.name}</h3><p>${a.role}</p></div>`;
    dialog.querySelector('.avatar-chat-sample .orbit-portrait').outerHTML=portrait(a);
  }
  function open(){
    openingAccount=account;
    const a=current(account);
    dialog.innerHTML=`<form class="avatar-form"><header class="avatar-picker-head"><div><span class="avatar-kicker">CHOOSE YOUR EXPLORER</span><h2 id="avatar-picker-title">Who will join your next story?</h2><p id="avatar-picker-help">Choose a companion for your next film.</p></div><button type="button" class="avatar-close" aria-label="Close avatar picker">×</button></header><div class="avatar-preview" aria-live="polite"></div><div class="avatar-options"><p id="avatar-options-label">Choose your chat avatar · 10 companions</p><div class="avatar-grid" role="radiogroup" aria-labelledby="avatar-options-label">${choices.map(c=>`<label class="avatar-option"><input type="radio" name="avatar" value="${c.id}" ${c.id===a.id?'checked':''}><span class="avatar-option-body">${portrait(c)}<span class="avatar-option-name">${c.name}</span><span class="avatar-check" aria-hidden="true">✓</span></span></label>`).join('')}</div></div><div class="avatar-chat-sample"><span class="avatar-sample-label">Chat preview</span><span class="avatar-sample-bubble">I feel like an imaginative film tonight.</span>${portrait(a)}</div><footer class="avatar-picker-footer"><p>Saved in this browser, separately for each user and mode.</p><div><button type="button" class="button avatar-cancel">Cancel</button><button type="submit" class="button primary">Use this avatar</button></div></footer></form>`;
    preview(a);
    dialog.querySelector('.avatar-close').onclick=()=>dialog.close();
    dialog.querySelector('.avatar-cancel').onclick=()=>dialog.close();
    dialog.querySelector('form').onchange=e=>{const c=find(e.target.value);if(c){preview(c);e.target.closest('.avatar-option').scrollIntoView({block:'nearest'})}};
    dialog.querySelector('form').onsubmit=e=>{
      e.preventDefault();
      const c=find(new FormData(e.currentTarget).get('avatar'));
      if(!c||openingAccount!==account){dialog.close();return}
      let stored=true;try{localStorage.setItem(key(account),c.id)}catch{stored=false}
      selected.set(account,c.id);paint();dialog.close();
      notify(stored?(globalThis.AppI18n?.language==='zh'?`已选择「${c.name}」，下次将继续使用此头像。`:`Selected ${c.name}. This avatar will be ready next time.`):t('Avatar updated. Browser storage is unavailable, so it may reset on refresh.'));
    };
    dialog.showModal();
    const chosen=dialog.querySelector('input:checked');
    chosen.focus({preventScroll:true});
    chosen.closest('.avatar-option').scrollIntoView({block:'nearest'});
  }
  function decorate(id,onNotify,onConnect){
    account=id;
    connectUser=onConnect;
    notify=onNotify||((message)=>{if(typeof toast==='function')toast(message);});
    if(!trigger){
      trigger=document.createElement('button');trigger.type='button';trigger.className='orbit-avatar-trigger';trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-controls','avatar-picker');
      document.querySelector('.top-actions').prepend(trigger);trigger.onclick=()=>desktop.matches&&connectUser?connectUser():open();
      dialog=document.createElement('dialog');dialog.id='avatar-picker';dialog.setAttribute('aria-labelledby','avatar-picker-title');dialog.setAttribute('aria-describedby','avatar-picker-help');document.body.append(dialog);
      dialog.addEventListener('close',()=>trigger.focus({preventScroll:true}));
    }
    paint();
  }
  return {decorate,open};
})();
