'use strict';
// Deterministic viewing actions have their own persisted request journal.
(function(root){
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const words={
    'Personal viewing':'个人观影管理','Your films, your timeline':'你的片单，你的观影足迹',
    'A little universe of cinema':'收藏属于你的电影宇宙','My film collection':'我的电影收藏',
    'Waiting for the opening scene':'等待下一次开场','Stories you have lived through':'记录走过的故事','Your honest impressions':'留下真实的感受',
    'Browse, collect, remember.':'把期待留给下一部，把感动留在这里。',
    'Discover a story':'发现故事','Find your next film in the catalog.':'在片库中寻找下一部心动电影。',
    'Keep it for later':'收藏期待','Save a film to your want-to-watch list.':'加入想看，让好电影不再错过。',
    'Leave a viewing footprint':'留下足迹','Record a date, a rewatch, or your opinion.':'记录观看日期、重看与个人评价。',
    'Start your film collection':'开启你的电影收藏','Every collection begins with a film.':'每一个电影宇宙，都从第一部收藏开始。',
    'Try another title, genre or filter.':'试试其他片名、类型，或重置筛选。','Reset filters':'重置筛选',
    'History stays separate from memory decay.':'观影历史与推荐如何关联','Your collection, always with you':'让每一次观影都有迹可循','Already have movie memories?':'已经聊过喜欢的电影？',
    'Bring matched films from My Memory into your collection.':'将“我的记忆”中已匹配的电影同步到片单。',
    'Latest dated viewing':'最近已记录日期','No viewing recorded':'尚未记录观看','A film to look forward to':'留给下一次电影时光',
    'matching films':'部匹配影片','films in this collection':'部影片','Viewings':'次观看',
    'Keep what you want to see. Remember what you have watched.':'收藏想看的电影，记录已经走过的故事。',
    'Viewing status':'观影状态','All genres':'全部类型','Recently updated':'最近更新','Title':'片名','Viewing count':'观看次数','Genre':'类型','Sort':'排序','All films':'全部影片','Want to watch':'想看','Watched':'已看','Rated':'已评价','Like':'喜欢','Dislike':'不喜欢','Neutral':'未评价',
    'Add films':'添加电影','Search your films':'搜索个人片单','Search the film catalog':'搜索真实片库',
    'Search':'搜索','Refresh':'刷新','Import movie memories':'同步电影记忆','Import':'同步',
    'Previous':'上一页','Next':'下一页','Nothing here yet':'这里还没有电影',
    'Add a film from recommendations or search the catalog.':'从推荐卡片加入，或搜索真实片库添加。',
    'Remove from wanted':'移出想看','Manage film':'管理影片','Mark watched':'标记已看','Record a rewatch':'记录重看',
    'Viewing date (optional)':'观看日期（可选）','Unknown date':'日期未记录','Save viewing':'保存观影记录',
    'Your opinion':'我的评价','Viewing history':'观影记录','Correct date':'修改日期','Undo this viewing':'撤销这次观看',
    'Recorded from a movie memory':'来自电影记忆','Recorded manually':'手动记录',
    'Date of recording is not the viewing date.':'录入时间不代表观看日期。',
    'Saved':'已保存','Undo last change':'撤销上一步','Retry saved action':'重试原操作',
    'A viewing action is awaiting confirmation. Retry the same saved action; do not submit a new one.':'有一项观影操作待确认，请重试原操作，不要重复新增。',
    'The service does not yet support personal viewing. Connect the updated real service at port 8002.':'当前服务尚未支持个人观影管理，请连接更新后的 8002 真实服务。',
    'Connect a user to manage your films.':'请先连接用户，再管理个人片单。',
    'Film status is unavailable. Refresh before making changes.':'暂时无法读取片单，请刷新后再操作。',
    'Saved records survive refresh and new conversations.':'记录保存在服务端，刷新和新建对话后仍保留。',
    'Only resolved movie memories about you are imported once. Manual decisions take priority; original memories stay unchanged.':'仅同步已匹配到片库的本人电影记忆，每条只同步一次；手动记录优先，原记忆保持不变。',
    'Unmatched titles stay in My Memory for review.':'未匹配的片名保留在“我的记忆”中核对。',
    'No viewings yet':'暂无观影记录','No results':'没有匹配影片','Close':'关闭','Cancel':'取消',
    'History stays separate from memory decay. All/Selective exclude watched or disliked films unless you request a rewatch. No Memory does not read this history.':'观影历史独立于记忆衰减。全部／选择性记忆默认避开已看或不喜欢的电影，明确要求重温时允许；无记忆模式不读取这些历史。',
    'Remove this viewing record?':'撤销这次观影记录？','The film stays in your library if it is wanted, rated or has other viewings.':'如果影片仍在想看、已评价或有其他观看记录，会继续保留在片单中。',
    'Confirm removal':'确认撤销','Clear opinion':'清除评价','Date cannot be in the future.':'观看日期不能晚于今天。',
    'The film changed in another tab. Refresh and review before trying again.':'该影片状态已在另一页面变化，请刷新核对后重试。',
    'Could not save. Your existing records are retained.':'保存失败，已有记录仍保留。'
  };
  const t=s=>root.AppI18n?.language==='zh'?(words[s]||s):s;
  const stamp=s=>s?new Date(s).toLocaleString(root.AppI18n?.language==='zh'?'zh-CN':'en',{timeZone:'Asia/Shanghai'}):'';
  const validItem=x=>x&&Number.isSafeInteger(x.movie_id)&&x.movie_id>0&&typeof x.title==='string'&&Array.isArray(x.genres)&&x.genres.every(g=>typeof g==='string')&&typeof x.wanted==='boolean'&&['like','dislike','neutral'].includes(x.sentiment)&&Number.isSafeInteger(x.version)&&x.version>=0&&Number.isSafeInteger(x.watch_count)&&Array.isArray(x.viewings)&&x.watch_count===x.viewings.length&&x.viewings.every(v=>Number.isSafeInteger(v.event_id)&&v.event_id>0&&(v.watched_on===null||/^\d{4}-\d{2}-\d{2}$/.test(v.watched_on)));
  const assert=(ok)=>{if(!ok)throw new root.MovieAPI.ApiError(0,'invalid_viewing_response','Invalid viewing response');};
  function create(host){
    const {api,context,refresh,dialog,task,write,report}=host;
    let supported=false,rows=[],counts={wanted:0,watched:0,rated:0},filter='all',search='',genre='',sort='updated',genres=[],offset=0,total=0,error='',catalog=null,last=null,dialogFilm=null,loadSerial=0;
    const key=()=>`yingji:viewing:${encodeURIComponent(api.origin)}:${context().uid}:pending`;
    function pending(){try{return JSON.parse(localStorage.getItem(key())||'null');}catch{throw new root.MovieAPI.ApiError(0,'viewing_storage_error','The viewing request journal cannot be read.');}}
    const call=(path,method,body,check)=>api.call(path,method,body,x=>{assert(check(x));return x;});
    const base=()=>`/users/${context().uid}/viewing`;
    const detail=mid=>call(base()+`/movies/${mid}`,'GET',undefined,x=>validItem(x)&&x.movie_id===mid);
    async function load(){
      const serial=++loadSerial,uid=context().uid;
      if(!uid){rows=[];supported=false;return;}
      try{
        await call('/viewing/capabilities','GET',undefined,x=>x?.version==='personal-viewing-v1'&&Array.isArray(x.actions));
        const q=new URLSearchParams({filter,q:search,genre,sort,offset:String(offset),limit:'24'});
        const result=await call(`/users/${uid}/viewing?${q}`,'GET',undefined,x=>x&&Array.isArray(x.items)&&x.items.every(validItem)&&x.counts&&['wanted','watched','rated'].every(k=>Number.isSafeInteger(x.counts[k])&&x.counts[k]>=0)&&Number.isSafeInteger(x.total)&&x.offset===offset&&x.limit===24);
        if(serial!==loadSerial||uid!==context().uid)return;
        supported=true;rows=result.items;counts=result.counts;genres=result.genres||[];total=result.total;error='';
        const receipt=JSON.parse(localStorage.getItem(key()+':last')||'null');
        if(receipt&&validItem(receipt.item)&&typeof receipt.request_id==='string')last=receipt;
        if(offset&&offset>=total){offset=Math.max(0,Math.floor((total-1)/24)*24);await load();}
      }catch(e){if(serial!==loadSerial||uid!==context().uid)return;supported=e.status!==404;rows=[];error=e.status===404?'':t('Film status is unavailable. Refresh before making changes.');}
    }
    function button(label,action,mid,extra='',disabled=false){return `<button class="button" data-viewing="${action}" ${mid?`data-film="${mid}"`:''} ${extra} ${disabled||context().busy?'disabled':''} ${!disabled&&context().busy?'data-viewing-busy-disabled="1"':''}>${esc(t(label))}</button>`;}
    function actions(m){
      return `<div class="viewing-actions">${button(m.wanted?'Remove from wanted':'Want to watch',m.wanted?'unwant':'want',m.movie_id)}${button(m.watch_count?'Record a rewatch':'Mark watched','record',m.movie_id)}${button('Manage film','detail',m.movie_id)}</div>`;
    }
    const art=(file,cls='')=>`<img class="${cls}" src="/static/assets/ui/${file}" alt="" loading="lazy" decoding="async">`;
    function filmCard(m){
      const dates=m.viewings.map(e=>e.watched_on).filter(Boolean).sort();
      const footprint=m.watch_count?(dates.length?`${t('Latest dated viewing')} · ${esc(dates.at(-1))}`:t('Unknown date')):t(m.wanted?'A film to look forward to':'No viewing recorded');
      const viewingsLabel=root.AppI18n?.language==='zh'?`${m.watch_count} 次观看`:`${m.watch_count} ${m.watch_count===1?'viewing':'viewings'}`;
      return `<article class="viewing-card" data-viewing-card="${m.movie_id}"><div class="viewing-card-top"><div class="viewing-art" aria-hidden="true"><span>${esc(m.title.slice(0,1))}</span><small>${esc(m.year||'CINEMA')}</small></div><div class="viewing-film"><span class="viewing-film-year">${esc(m.year||'')} ${m.watch_count?`· ${viewingsLabel}`:''}</span><h3 data-i18n-skip>${esc(m.title)}</h3><p class="movie-meta" data-i18n-skip>${esc(m.genres.map(g=>root.AppI18n?.t(g)||g).join(' · '))}</p><div class="viewing-badges">${m.wanted?`<span class="is-wanted">${t('Want to watch')}</span>`:''}${m.watch_count?`<span class="is-watched">${t('Watched')}</span>`:''}${m.sentiment!=='neutral'?`<span class="is-${m.sentiment}">${t(m.sentiment==='like'?'Like':'Dislike')}</span>`:''}</div></div></div><p class="viewing-footprint">${footprint}</p>${actions(m)}</article>`;
    }
    function emptyState(){
      const filtered=search||genre||filter!=='all';
      return `<div class="viewing-empty">${art(filtered?'05-search-empty.png':'03-watchlist-tickets.png','viewing-empty-art')}<div><span class="viewing-eyebrow">${t('Your films, your timeline')}</span><h3>${t(filtered?'No results':'Start your film collection')}</h3><p>${t(filtered?'Try another title, genre or filter.':'Every collection begins with a film.')}</p>${button(filtered?'Reset filters':'Add films',filtered?'reset-filters':'catalog')}</div></div>`;
    }
    function render(){
      const uid=context().uid,p=uid?pending():null;
      const resultLabel=root.AppI18n?.language==='zh'?`${total} ${t(search||genre||filter!=='all'?'matching films':'films in this collection')}`:`${total} ${total===1?'film':'films'}${search||genre||filter!=='all'?' matching your filters':' in this collection'}`;
      const stats=[['wanted','Want to watch','Waiting for the opening scene','03-watchlist-tickets.png'],['watched','Watched','Stories you have lived through','04-ai-companion.png'],['rated','Rated','Your honest impressions','08-mission-badge.png']];
      return `<section class="viewing-page" data-i18n-skip>
        <div class="page-head viewing-heading"><div class="viewing-hero-copy"><h1>${t('Personal viewing')}</h1><div class="orbit-chapter">${t('Your films, your timeline')}</div><p>${t('Keep what you want to see. Remember what you have watched.')}</p></div><div class="page-actions viewing-hero-actions">${button('Add films','catalog',null,'',!supported||!uid)}${button('Refresh','refresh',null)}</div><div class="orbit-porthole viewing-hero-visual" aria-hidden="true">${art('03-watchlist-tickets.png','orbit-art viewing-hero-art')}<span class="orbit-orbit"></span></div></div>
        ${!uid?`<p role="status">${t('Connect a user to manage your films.')}</p>`:!supported?`<p class="backend-warning" role="status">${t('The service does not yet support personal viewing. Connect the updated real service at port 8002.')}</p>`:`
        ${error?`<p role="alert" class="backend-warning">${esc(error)}</p>`:''}
        ${p?`<div class="backend-warning" role="status">${t('A viewing action is awaiting confirmation. Retry the same saved action; do not submit a new one.')}${button('Retry saved action','retry')}</div>`:''}
        ${last?`<div class="viewing-saved" role="status">${t('Saved')} · <span data-i18n-skip>${esc(last.item.title)}</span>${last.action!=='undo'?button('Undo last change','undo',last.item.movie_id):''}</div>`:''}
        <div class="statistics viewing-statistics">${stats.map(([k,label,caption,file])=>`<button class="stat viewing-stat" data-viewing="filter" data-filter="${k}" aria-pressed="${filter===k}">${art(file,'orbit-stat-art')}<span>${t(label)}</span><strong>${String(counts[k]).padStart(2,'0')}</strong><small>${t(caption)}</small></button>`).join('')}</div>
        <section class="viewing-collection" aria-labelledby="viewing-collection-title">
        <div class="viewing-toolbar"><div class="viewing-filter-field"><span>${t('Viewing status')}</span><div class="filters" aria-label="${t('Personal viewing')}">${[['all','All films'],['wanted','Want to watch'],['watched','Watched'],['rated','Rated']].map(([k,label])=>`<button class="filter ${filter===k?'active':''}" data-viewing="filter" data-filter="${k}" aria-pressed="${filter===k}">${t(label)}</button>`).join('')}</div></div><label class="viewing-select viewing-genre-field">${t('Genre')}<select id="viewing-genre">${[['',t('All genres')],...genres.map(g=>[g,root.AppI18n?.t(g)||g])].map(([v,label])=>`<option value="${esc(v)}" ${genre===v?'selected':''}>${esc(label)}</option>`).join('')}</select></label><form id="viewing-search"><label for="viewing-q">${t('Search your films')}</label><div class="viewing-search-line"><input id="viewing-q" name="q" maxlength="100" type="search" value="${esc(search)}" placeholder="${t('Search your films')}">${button('Search','search-submit')}</div></form><label class="viewing-select viewing-sort-field">${t('Sort')}<select id="viewing-sort">${[['updated','Recently updated'],['title','Title'],['watched','Viewing count']].map(([v,label])=>`<option value="${v}" ${sort===v?'selected':''}>${t(label)}</option>`).join('')}</select></label><div class="viewing-reset">${button('Reset filters','reset-filters')}</div></div>
        <div class="viewing-collection-heading"><h2 id="viewing-collection-title">${t('My film collection')}</h2><span class="viewing-result-count" role="status">${resultLabel}</span></div>
        <div class="viewing-grid" aria-busy="${context().busy}">${rows.map(filmCard).join('')||emptyState()}</div>
        ${total>24?`<div class="viewing-pagination">${button('Previous','previous',null,'',!offset)}<span>${offset+1}–${Math.min(offset+24,total)} / ${total}</span>${button('Next','next',null,'',offset+24>=total)}</div>`:''}</section>
        <div class="viewing-footer"><div class="viewing-keep">${art('10-data-vault-pod.png')}<div><h3>${t('Your collection, always with you')}</h3><p>${t('Saved records survive refresh and new conversations.')}</p><details><summary>${t('History stays separate from memory decay.').split('.')[0]}</summary><p>${t('History stays separate from memory decay. All/Selective exclude watched or disliked films unless you request a rewatch. No Memory does not read this history.')}</p></details></div></div><div class="viewing-import"><h3>${t('Already have movie memories?')}</h3><p>${t('Bring matched films from My Memory into your collection.')}</p>${button('Import movie memories','import-dialog')}</div></div>`}
      </section>`;
    }
    function decorateCards(){
      document.querySelectorAll('.viewing-page button,.viewing-page select,.viewing-page input,.viewing-dialog button,.viewing-dialog input,.backend-movie-card .viewing-actions button').forEach(b=>{
        if(context().busy&&!b.disabled){b.disabled=true;b.dataset.viewingBusyDisabled='1';}
        else if(!context().busy&&b.dataset.viewingBusyDisabled){b.disabled=false;delete b.dataset.viewingBusyDisabled;}
      });
      const nav=document.querySelector('[data-page="watch"]');
      if(nav){nav.setAttribute('data-i18n-skip','');nav.innerHTML=art('08-mission-badge.png','orbit-nav-art')+`<span>${t('Personal viewing')}</span>`;}
      const catalogButton=document.querySelector('[data-page="library"]');
      if(catalogButton){catalogButton.setAttribute('data-i18n-skip','');catalogButton.dataset.viewing='catalog';catalogButton.innerHTML=art('02-discovery-scan.png','orbit-nav-art')+`<span>${t('Add films')}</span>`;catalogButton.title=t('Search the film catalog');catalogButton.disabled=!supported||!context().uid||context().busy;}
      if(!supported||!context().uid)return;
      document.querySelectorAll('[data-movie-card]').forEach(card=>{
        const mid=Number(card.dataset.movieCard);if(!Number.isSafeInteger(mid)||mid<=0||card.querySelector('.viewing-actions'))return;
        const m=rows.find(x=>x.movie_id===mid);
        card.querySelector('.movie-body')?.insertAdjacentHTML('beforeend',`<div class="viewing-actions" data-i18n-skip>${button(m?.wanted?'Remove from wanted':'Want to watch',m?.wanted?'unwant':'want',mid)}${button(m?.watch_count?'Manage film':'Mark watched',m?.watch_count?'detail':'record',mid)}</div>`);
      });
    }
    function show(html){dialog(`<div data-i18n-skip class="viewing-dialog">${html}</div>`);}
    async function openFilm(mid,record=false){
      dialogFilm=await detail(mid);const m=dialogFilm;
      const dateForm=(e)=>`<form id="viewing-date" data-event="${e?.event_id||''}" data-film="${mid}"><label>${t('Viewing date (optional)')}<input name="watched_on" type="date" value="${e?.watched_on||''}" max="${new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai'}).format(new Date())}"></label><p>${t('Date of recording is not the viewing date.')}</p><button class="button primary" type="submit">${t('Save viewing')}</button></form>`;
      if(record){show(`<h2>${t(m.watch_count?'Record a rewatch':'Mark watched')}</h2><h3>${esc(m.title)}</h3>${dateForm()}`);return;}
      show(`<h2>${esc(m.title)}</h2><p>${esc(m.year||'')} · ${esc(m.genres.map(g=>root.AppI18n?.t(g)||g).join(' · '))}</p>${actions(m)}<h3>${t('Your opinion')}</h3><div class="viewing-actions">${[['like','Like'],['dislike','Dislike'],['neutral','Clear opinion']].map(([v,label])=>button(label,'rate',mid,`data-sentiment="${v}" aria-pressed="${m.sentiment===v}"`)).join('')}</div><h3>${t('Viewing history')}</h3>${m.viewings.map(e=>`<article class="viewing-event"><strong>${esc(e.watched_on||t('Unknown date'))}</strong><small>${t(e.source==='memory'?'Recorded from a movie memory':'Recorded manually')} · ${esc(stamp(e.created_at))}</small><div class="viewing-actions">${button('Correct date','edit-date',mid,`data-event="${e.event_id}"`)}${button('Undo this viewing','void-dialog',mid,`data-event="${e.event_id}"`)}</div></article>`).join('')||`<p>${t('No viewings yet')}</p>`}`);
      openFilm.dateForm=dateForm;
    }
    async function openCatalog(q='',start=0){
      const uid=context().uid,result=await call('/viewing/catalog?'+new URLSearchParams({q,offset:String(start),limit:'24'}),'GET',undefined,x=>Array.isArray(x?.movies)&&x.movies.every(m=>Number.isSafeInteger(m?.movie_id)&&typeof m.title==='string'&&Array.isArray(m.genres))&&Number.isSafeInteger(x.total)&&x.offset===start);
      if(uid!==context().uid)return;
      catalog={...result,q};show(`<h2>${t('Add films')}</h2><form id="viewing-catalog-search"><label for="viewing-catalog-q">${t('Search the film catalog')}</label><div class="viewing-search-line"><input id="viewing-catalog-q" name="q" type="search" maxlength="100" value="${esc(q)}"><button class="button primary">${t('Search')}</button></div></form><div class="viewing-catalog-results">${result.movies.map(m=>`<article><div><strong>${esc(m.title)}</strong><small>${esc(m.year||'')} · ${esc(m.genres.join(' · '))}</small></div>${button('Want to watch','want',m.movie_id)}${button('Mark watched','record',m.movie_id)}</article>`).join('')||`<p>${t('No results')}</p>`}</div><div class="viewing-pagination">${button('Previous','catalog-prev',null,'',!start)}<span>${result.total?start+1:0}–${Math.min(start+24,result.total)} / ${result.total}</span>${button('Next','catalog-next',null,'',start+24>=result.total)}</div>`);
    }
    async function perform(mid,action,extra={}){
      if(pending())throw new root.MovieAPI.ApiError(409,'viewing_pending',t('A viewing action is awaiting confirmation. Retry the same saved action; do not submit a new one.'));
      const m=await detail(mid);
      const body={request_id:crypto.randomUUID(),movie_id:mid,action,version:m.version,...extra};
      localStorage.setItem(key(),JSON.stringify({body,user_id:context().uid,origin:api.origin}));
      await submitPending();
    }
    async function submitPending(){
      const p=pending();if(!p||p.user_id!==context().uid||p.origin!==api.origin)return;
      try{
        const result=await call(base()+'/actions','POST',p.body,x=>x?.request_id===p.body.request_id&&validItem(x.item)&&x.item.movie_id===p.body.movie_id);
        last={...result,action:p.body.action};localStorage.setItem(key()+':last',JSON.stringify(last));localStorage.removeItem(key());
        document.querySelector('#modal').close();await load();report(t('Saved'));refresh();
      }catch(e){
        if([400,404,409].includes(e.status)&&e.code!=='user_busy'){localStorage.removeItem(key());await load();}
        if(e.code==='viewing_version_conflict'||e.code==='viewing_undo_conflict')throw new root.MovieAPI.ApiError(e.status,e.code,t('The film changed in another tab. Refresh and review before trying again.'));
        throw e;
      }
    }
    function click(b){
      const action=b.dataset.viewing;if(!action)return false;
      if(['search-submit'].includes(action))return true;
      const mid=Number(b.dataset.film);
      const run=fn=>task(()=>write(fn));
      if(action==='filter'){filter=b.dataset.filter;offset=0;task(async()=>{await load();refresh();});}
      else if(action==='reset-filters'){filter='all';search='';genre='';offset=0;task(async()=>{await load();refresh();});}
      else if(action==='refresh')task(async()=>{await load();refresh();});
      else if(action==='catalog')task(()=>openCatalog());
      else if(action==='catalog-prev'||action==='catalog-next')task(()=>openCatalog(catalog.q,catalog.offset+(action==='catalog-next'?24:-24)));
      else if(action==='next'||action==='previous'){offset+=action==='next'?24:-24;task(async()=>{await load();refresh();});}
      else if(action==='detail'||action==='record')task(()=>openFilm(mid,action==='record'));
      else if(['want','unwant','rate'].includes(action))run(()=>perform(mid,action,action==='rate'?{sentiment:b.dataset.sentiment}:{}));
      else if(action==='undo'&&last)run(()=>perform(mid,'undo',{target_request_id:last.request_id}));
      else if(action==='retry')run(submitPending);
      else if(action==='edit-date'){const e=dialogFilm?.viewings.find(x=>x.event_id===Number(b.dataset.event));if(e)show(`<h2>${t('Correct date')}</h2>${openFilm.dateForm(e)}`);}
      else if(action==='void-dialog')show(`<h2>${t('Remove this viewing record?')}</h2><p>${t('The film stays in your library if it is wanted, rated or has other viewings.')}</p>${button('Cancel','detail',mid)}${button('Confirm removal','void',mid,`data-event="${Number(b.dataset.event)}"`)}`);
      else if(action==='void')run(()=>perform(mid,'void',{event_id:Number(b.dataset.event)}));
      else if(action==='import-dialog')show(`<h2>${t('Import movie memories')}</h2><p>${t('Only resolved movie memories about you are imported once. Manual decisions take priority; original memories stay unchanged.')}</p><p>${t('Unmatched titles stay in My Memory for review.')}</p>${button('Import','import')}`);
      else if(action==='import')run(async()=>{const result=await call(base()+'/import','POST',{confirm:true},x=>Number.isSafeInteger(x?.imported)&&Number.isSafeInteger(x.unresolved));document.querySelector('#modal').close();await load();refresh();report(root.AppI18n?.language==='zh'?`已同步 ${result.imported} 部电影，${result.unresolved} 个片名需在记忆中核对。`:`Imported ${result.imported} films; ${result.unresolved} unresolved titles remain in My Memory.`);});
      return true;
    }
    function submit(e){
      const form=e.target;if(!['viewing-search','viewing-catalog-search','viewing-date'].includes(form.id))return false;
      e.preventDefault();if(context().busy)return true;const values=Object.fromEntries(new FormData(form));
      if(form.id==='viewing-search'){search=values.q;offset=0;task(async()=>{await load();refresh();});}
      else if(form.id==='viewing-catalog-search')task(()=>openCatalog(values.q));
      else{const mid=Number(form.dataset.film),eventId=Number(form.dataset.event);task(()=>write(()=>perform(mid,eventId?'date':dialogFilm?.watch_count?'rewatch':'watched',{...(eventId?{event_id:eventId}:{}),watched_on:values.watched_on||null})));}
      return true;
    }
    root.addEventListener('ui-language-change',()=>{refresh();if(document.querySelector('#modal').open&&document.querySelector('.viewing-dialog'))document.querySelector('#modal').close();});
    function change(e){if(!['viewing-genre','viewing-sort'].includes(e.target.id))return false;if(context().busy)return true;if(e.target.id==='viewing-genre')genre=e.target.value;else sort=e.target.value;offset=0;task(async()=>{await load();refresh();});return true;}
    return {render,load,decorateCards,click,submit,change};
  }
  root.PersonalViewing={create};
})(globalThis);
