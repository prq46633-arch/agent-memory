'use strict';
// Presentation-only enhancement. All actions continue using app.js handlers.
const orbitAsset=(file,cls='orbit-art')=>`<img class="${cls}" src="/static/assets/ui/${file}" alt="" loading="lazy" decoding="async">`;
const orbitSprite=(sheet,col,row,cols=5)=>`<span class="orbit-sprite" aria-hidden="true" style="--sheet:url('/static/assets/ui/${sheet}.png');--columns:${cols};--x:${col*100/(cols-1)}%;--y:${row*100}%"></span>`;
function decorateOrbitUI(context={page,user,hasRecommendation:!!latestRecommendation(),watchSearch,watchFilter}){
  const {page:activePage,user:avatarUser,hasRecommendation,watchSearch:watchQuery,watchFilter:watchKind,notify,connectUser}=context;
  document.body.dataset.orbitPage=activePage;
  const view=document.querySelector('#view');
  const heads={chat:['01-chat-welcome.png','A favorite is where your next story begins'],memory:['02-memory-archive.png','Keep your taste. Keep your choices.'],watch:['03-watchlist-tickets.png','The next film to watch. Every film you have seen.'],library:['07-stellar-map.png','Follow your curiosity to a new film']};
  const head=view.querySelector('.page-head');
  if(head&&!head.querySelector('.orbit-porthole')){head.insertAdjacentHTML('beforeend',`<div class="orbit-porthole" aria-hidden="true">${orbitAsset(heads[activePage][0])}<span class="orbit-orbit"></span></div>`);head.querySelector('h1').insertAdjacentHTML('afterend',`<div class="orbit-chapter">${heads[activePage][1]}</div>`)}
  document.querySelectorAll('nav [data-page],.library-entry').forEach(b=>{if(b.querySelector('.orbit-nav-art'))return;const map={chat:'04-ai-companion.png',memory:'01-data-crystal.png',watch:'08-mission-badge.png',library:'02-discovery-scan.png'};b.insertAdjacentHTML('afterbegin',orbitAsset(map[b.dataset.page],'orbit-nav-art'))});
  const welcome=view.querySelector('.welcome-symbol');if(welcome)welcome.outerHTML=orbitAsset('cinema-guide.png','orbit-welcome-guide');
  view.querySelectorAll('.suggestion').forEach((b,i)=>b.insertAdjacentHTML('afterbegin',orbitAsset(['02-discovery-scan.png','07-stellar-map.png','08-mission-badge.png','01-data-crystal.png'][i],'orbit-suggestion-art')));
  const empty=view.querySelector('.recommend-empty .empty-icon');if(empty)empty.outerHTML=orbitAsset(hasRecommendation?'05-search-empty.png':'01-chat-welcome.png','orbit-empty-art');
  const summary=view.querySelector('.preference-summary>.ui-icon');if(summary)summary.outerHTML=orbitAsset('01-data-crystal.png','orbit-summary-art');
  view.querySelectorAll('.stat').forEach((s,i)=>{if(!s.querySelector('.orbit-stat-art'))s.insertAdjacentHTML('afterbegin',orbitAsset(['01-data-crystal.png','09-relay-satellite.png','08-mission-badge.png','10-data-vault-pod.png'][i],'orbit-stat-art'))});
  view.querySelectorAll('.memory-card').forEach(card=>card.classList.add('orbit-memory-card'));
  view.querySelectorAll('.empty-state').forEach(box=>{const art=activePage==='memory'?'02-memory-archive.png':activePage==='watch'?(watchQuery?'05-search-empty.png':watchKind==='wants'?'03-watchlist-tickets.png':'08-mission-badge.png'):'05-search-empty.png';const old=box.querySelector('[style]');if(old)old.remove();box.insertAdjacentHTML('afterbegin',orbitAsset(art,'orbit-empty-art'))});
  view.querySelectorAll('.busy-label').forEach(b=>b.insertAdjacentHTML('afterbegin',orbitAsset('06-curating-movies.png','orbit-busy-art')));
  view.querySelectorAll('.assistant-label>span').forEach(s=>s.innerHTML=orbitAsset('04-ai-companion.png','orbit-assistant-art'));
  orbitAvatars.decorate(avatarUser,notify,connectUser);
  view.querySelectorAll('.movie-action').forEach(b=>{const glyph=b.querySelector('svg');if(!glyph)return;const d=b.dataset.feedback;const positions={wants:[2,0],likes:[2,1]};if(!positions[d])return;const [x,y]=positions[d];glyph.outerHTML=orbitSprite('icons-core',x,y,4)});
  view.querySelectorAll('.refresh-recommendations svg').forEach(s=>s.outerHTML=orbitSprite('icons-actions',3,1));
  view.querySelectorAll('.search').forEach(s=>s.classList.add('orbit-search'));
  if((activePage==='watch'||activePage==='library')&&!view.querySelector('.viewing-page')){const board=document.createElement('div');board.className='orbit-world-strip';board.innerHTML=`${orbitAsset(activePage==='watch'?'12-signal-connection.png':'11-alien-landing.png','orbit-strip-scene')}<div><span class="orbit-label">${activePage==='watch'?'YOUR CINEMA JOURNEY':'EXPLORE THE COLLECTION'}</span><h2>${activePage==='watch'?'Stories end. Memories stay.':'Let your next film take you somewhere new.'}</h2><p>${activePage==='watch'?'Build your movie journey, from your watchlist to your viewing history.':'Start with a genre or title and find a world for tonight.'}</p></div>`;head?.after(board)}
  orbitMotion.decorate(view,activePage);
}
function decorateOrbitDialog(){
  const box=document.querySelector('#modal-content'),title=box.querySelector('h2')?.textContent||'';
  const label=title.toLowerCase();
  const art=label.startsWith('why this pick')?'04-recommendation-evidence.png':label.includes('memory source')?'07-stellar-map.png':label.includes('memory')?(label.includes('delete')?'03-guardian-shield.png':'02-memory-archive.png'):label.includes('records')?'08-mission-badge.png':label.includes('picks')?'02-discovery-scan.png':null;
  if(art)box.insertAdjacentHTML('afterbegin',orbitAsset(art,'orbit-dialog-art'));
  if(title==='How it works'){
    box.insertAdjacentHTML('afterbegin',`<div class="orbit-guide-cover">${orbitAsset('05-astral-navigator.png','orbit-guide-portrait')}<div><span class="orbit-label">WELCOME ABOARD</span><p>Discover your next great film with Yingji.</p></div>${orbitAsset('06-orbital-guardian.png','orbit-guide-portrait')}</div>`);
    const boards=[['icons-core.png','Films and memory'],['icons-tools.png','Edit and manage'],['icons-navigation.png','Films and navigation'],['icons-actions.png','Interface controls'],['portraits.png','Your companions']];
    box.insertAdjacentHTML('beforeend',`<details class="orbit-atlas"><summary>Explore the world of Yingji</summary><p>Crystals, spacecraft and explorers: the Yingji space atlas.</p><div class="orbit-atlas-characters">${['01-data-crystal.png','02-discovery-scan.png','03-guardian-shield.png','04-ai-companion.png','07-stellar-map.png','08-mission-badge.png','09-relay-satellite.png','10-data-vault-pod.png','cinema-guide.png','01-chat-welcome.png','02-memory-archive.png','03-watchlist-tickets.png','04-recommendation-evidence.png','05-search-empty.png','06-curating-movies.png'].map(f=>orbitAsset(f)).join('')}</div>${boards.map(([f,t])=>`<figure><figcaption>${t}</figcaption>${orbitAsset(f,'orbit-atlas-board')}</figure>`).join('')}</details>`);
  }
}
