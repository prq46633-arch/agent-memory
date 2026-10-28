'use strict';
// Browser-local appearance preferences; independent of recommendation and memory data.
const orbitAvatars=(()=>{
  const choices=[
    {id:'pioneer',name:'星河',role:'好奇的探索者',x:0,y:0},
    {id:'captain',name:'远山',role:'沉稳的领航员',x:100,y:0},
    {id:'companion',name:'小映',role:'温柔的机械伙伴',x:0,y:100},
    {id:'cat',name:'星喵',role:'漫游银河的猫',x:100,y:100},
    {id:'luna',name:'月白',role:'追逐月光的旅人'},
    {id:'nova',name:'星野',role:'收藏故事的导航员'},
    {id:'fox',name:'赤尾',role:'灵感满满的飞行员'},
    {id:'rabbit',name:'月兔',role:'轻盈的月球探险家'},
    {id:'owl',name:'夜航',role:'陪你看晚场的伙伴'},
    {id:'sprout',name:'芽芽',role:'让好奇心慢慢发芽'}
  ];
  const selected=new Map();
  let account='demo',openingAccount,trigger,dialog,notify;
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
    trigger.innerHTML=portrait(a)+'<span>我的形象</span>';
    trigger.setAttribute('aria-label',`选择对话头像，当前：${a.name}`);
    document.querySelectorAll('#view .avatar').forEach(el=>{
      el.classList.remove('orbit-user-avatar');
      el.classList.add('orbit-avatar-holder');
      el.innerHTML=portrait(a);
      el.setAttribute('role','img');el.setAttribute('aria-label',`我：${a.name}`);
    });
  }
  function preview(a){
    dialog.querySelector('.avatar-preview').innerHTML=portrait(a)+`<div><span class="avatar-kicker">你的银幕同行者</span><h3>${a.name}</h3><p>${a.role}</p></div>`;
    dialog.querySelector('.avatar-chat-sample .orbit-portrait').outerHTML=portrait(a);
  }
  function open(){
    openingAccount=account;
    const a=current(account);
    dialog.innerHTML=`<form class="avatar-form"><header class="avatar-picker-head"><div><span class="avatar-kicker">CHOOSE YOUR EXPLORER</span><h2 id="avatar-picker-title">今天，以什么形象出发？</h2><p id="avatar-picker-help">选一位喜欢的伙伴，陪你走进下一部电影。</p></div><button type="button" class="avatar-close" aria-label="关闭头像选择">×</button></header><div class="avatar-preview" aria-live="polite"></div><div class="avatar-options"><p id="avatar-options-label">选择你的对话头像 · 10 位伙伴</p><div class="avatar-grid" role="radiogroup" aria-labelledby="avatar-options-label">${choices.map(c=>`<label class="avatar-option"><input type="radio" name="avatar" value="${c.id}" ${c.id===a.id?'checked':''}><span class="avatar-option-body">${portrait(c)}<span class="avatar-option-name">${c.name}</span><span class="avatar-check" aria-hidden="true">✓</span></span></label>`).join('')}</div></div><div class="avatar-chat-sample"><span class="avatar-sample-label">对话预览</span><span class="avatar-sample-bubble">今晚，想看一部有想象力的电影。</span>${portrait(a)}</div><footer class="avatar-picker-footer"><p>仅保存在此浏览器，按演示用户分别记住。</p><div><button type="button" class="button avatar-cancel">取消</button><button type="submit" class="button primary">使用这个形象</button></div></footer></form>`;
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
      notify(stored?`已换上「${c.name}」，下次见面还是这个形象。`:'头像已更新；浏览器未允许保存，刷新后可能恢复。');
    };
    dialog.showModal();
    const chosen=dialog.querySelector('input:checked');
    chosen.focus({preventScroll:true});
    chosen.closest('.avatar-option').scrollIntoView({block:'nearest'});
  }
  function decorate(id,onNotify){
    account=id;
    notify=onNotify||((message)=>{if(typeof toast==='function')toast(message);});
    if(!trigger){
      trigger=document.createElement('button');trigger.type='button';trigger.className='orbit-avatar-trigger';trigger.setAttribute('aria-haspopup','dialog');trigger.setAttribute('aria-controls','avatar-picker');
      document.querySelector('.top-actions').prepend(trigger);trigger.onclick=open;
      dialog=document.createElement('dialog');dialog.id='avatar-picker';dialog.setAttribute('aria-labelledby','avatar-picker-title');dialog.setAttribute('aria-describedby','avatar-picker-help');document.body.append(dialog);
      dialog.addEventListener('close',()=>trigger.focus({preventScroll:true}));
    }
    paint();
  }
  return {decorate};
})();
