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
      ['I like sci-fi films. Recommend a few movies.','I love imaginative sci-fi',real?'Try sharing a lasting preference':'Mock checks messages and API flow only'],
      ['A light comedy for tonight','A light comedy for tonight','Describe what you feel like watching'],
      ['Recommend a few films and explain why.','Tell me why these films fit','Review films and memory references'],
      ['Recommend films using my long-term preferences.','Use my remembered preferences','Compare three memory strategies']
    ]:[
      ['我喜欢科幻片，推荐几部电影','✧ I love imaginative sci-fi','Remember a lasting preference'],
      ['今晚只看喜剧，90分钟以内','◷ A short comedy for tonight','Set conditions for this session'],
      ['我想看《星海回声》，但还没看过','＋ Add Echoes of the Stars to my watchlist','Keep planned and watched films separate'],
      ['按我的长期偏好推荐几部电影','↺ Use my remembered preferences','Try memory across conversations']
    ];
    return `<div class="welcome"><div class="welcome-symbol">✳</div><div class="eyebrow">A LITTLE MEMORY. A BETTER MOVIE.</div><h2>What would you like to watch?<br><em>Start with what you love.</em></h2><p>${backend?(real?'Share your movie taste. A real model will try to extract preferences and recommend films.<br>Review the results in My Memory; the model can misunderstand.':'You are using a simulated Mock backend.<br>Try chat and memory management without real preference extraction.'):'Explore the demo with quick prompts or add preferences in My Memory.<br>Session conditions apply only to this search. You control every memory.'}</p><div class="suggestions">${prompts.map(([text,label,hint])=>`<button class="suggestion" data-prompt="${esc(text)}">${esc(label)}<span>${esc(hint)}</span></button>`).join('')}</div></div>`;
  }
  function chatLayout({top,messages,form,panel,mobileTab='chat',count=0}){
    return `<div class="mobile-tabs"><button data-mobile="chat" class="${mobileTab==='chat'?'active':''}">Chat</button><button data-mobile="recommend" class="${mobileTab==='recommend'?'active':''}">Picks · ${count}</button></div><div class="chat-layout mobile-${mobileTab}"><section class="conversation"><div class="conversation-top">${top}</div><div id="messages" class="messages" aria-live="polite">${messages}</div>${form}</section>${panel}</div>`;
  }
  root.MovieUI={esc,icon,head,welcome,chatLayout};
})(globalThis);
