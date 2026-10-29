'use strict';
// Shared presentation only. Each mode retains its own protocol and state.
(function(root){
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function icon(name){
    const paths={plus:'<path d="M12 5v14M5 12h14"/>',check:'<path d="m5 12 4 4L19 6"/>',refresh:'<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 7a7 7 0 0 1 11.6-1L20 9M4 15l2.3 3A7 7 0 0 0 17.9 17"/>',arrow:'<path d="M5 12h14m-6-6 6 6-6 6"/>',spark:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z"/>',heart:'<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0l-1 1-1-1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8Z"/>',down:'<path d="m6 9 6 6 6-6"/>'};
    return `<svg class="ui-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name]||paths.spark}</svg>`;
  }
  function head(title,subtitle,buttons=''){return `<div class="page-head"><div><h1>${esc(title)}</h1><p>${esc(subtitle)}</p></div><div class="page-actions">${buttons}</div></div>`;}
  function welcome({backend=false,real=false}={}){
    const prompts=backend?[
      ['我喜欢科幻片，推荐几部电影','我喜欢有想象力的科幻片',real?'试试表达长期偏好':'Mock仅验证消息与接口'],
      ['今晚想看一部轻松的喜剧','今晚想看一部轻松的喜剧','描述本轮观影需求'],
      ['推荐几部电影，并说明推荐理由','想听听推荐的理由','查看影片与记忆依据'],
      ['按我的长期偏好推荐几部电影','按你记住的口味推荐','比较三种记忆策略']
    ]:[
      ['我喜欢科幻片，推荐几部电影','✧ 我喜欢有想象力的科幻片','记住一个长期偏好'],
      ['今晚只看喜剧，90分钟以内','◷ 今晚想看一部短一点的喜剧','设置本次选片条件'],
      ['我想看《星海回声》，但还没看过','＋ 把《星海回声》加入想看','想看与看过分别记录'],
      ['按我的长期偏好推荐几部电影','↺ 按你记住的口味推荐','试试跨对话记忆']
    ];
    return `<div class="welcome"><div class="welcome-symbol">✳</div><div class="eyebrow">A LITTLE MEMORY. A BETTER MOVIE.</div><h2>今晚，想看点什么？<br><em>从你的喜好开始。</em></h2><p>${backend?(real?'聊聊你的电影口味，真实模型会尝试抽取并推荐。<br>请在我的记忆中核对结果，模型也可能理解有误。':'当前使用Mock模拟后端。<br>可体验对话与记忆管理，暂不执行真实偏好抽取。'):'聊聊你的电影口味，我会记住明确的偏好。<br>临时要求只用于本次选片，每一条记忆都由你掌控。'}</p><div class="suggestions">${prompts.map(([text,label,hint])=>`<button class="suggestion" data-prompt="${esc(text)}">${esc(label)}<span>${esc(hint)}</span></button>`).join('')}</div></div>`;
  }
  function chatLayout({top,messages,form,panel,mobileTab='chat',count=0}){
    return `<div class="mobile-tabs"><button data-mobile="chat" class="${mobileTab==='chat'?'active':''}">对话</button><button data-mobile="recommend" class="${mobileTab==='recommend'?'active':''}">推荐 · ${count}</button></div><div class="chat-layout mobile-${mobileTab}"><section class="conversation"><div class="conversation-top">${top}</div><div id="messages" class="messages" aria-live="polite">${messages}</div>${form}</section>${panel}</div>`;
  }
  root.MovieUI={esc,icon,head,welcome,chatLayout};
})(globalThis);
