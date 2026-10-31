'use strict';
(function(root){
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const words={
    'Accept recommendation':'接受推荐','Not interested':'不感兴趣','Undo feedback':'撤销反馈',
    'Recommendation feedback':'推荐反馈','No feedback yet':'尚未反馈','Saved · Accepted':'已保存 · 接受推荐',
    'Saved · Not interested':'已保存 · 不感兴趣','Feedback applies to':'反馈适用于',
    'Me':'本人','Partner':'伴侣','Child':'孩子','Friend':'朋友','Family':'家人','Other':'其他人','Me + partner':'本人和伴侣',
    'Accepted does not mean watched or liked. Not interested avoids this film for these recipients. Genre weights change only after feedback on at least 3 different films. No Memory ignores feedback.':'接受推荐不会标记已看或喜欢；不感兴趣会为这些选片对象避开本片。同类型至少积累 3 部不同影片反馈后才微调权重；无记忆模式不读取反馈。',
    'Saving feedback…':'正在保存反馈…','Feedback saved. Future picks will use it when memory is enabled.':'反馈已保存，后续启用记忆时会用于推荐排序。',
    'Feedback is awaiting confirmation. Retry the original feedback before making another change.':'反馈尚待确认，请先重试原反馈，再进行其他修改。',
    'Retry original feedback':'重试原反馈','Refresh feedback':'刷新反馈',
    'Could not read feedback. Refresh before making changes.':'暂时无法读取反馈，请刷新后再操作。',
    'Feedback changed in another page. The latest state has been loaded. Review it before trying again.':'反馈已在其他页面变化，已重新读取最新状态，请核对后再操作。',
    'Feedback was not saved. Existing decisions are retained.':'本次反馈未保存，已有反馈仍保留。',
    'This older recommendation has no saved recipients. Choose who this feedback applies to.':'这条历史推荐未保存选片对象，请选择这次反馈适用于谁。',
    'Saved feedback updates future requests; this recommendation is kept as originally generated.':'反馈会影响后续请求，本轮推荐仍保留生成时的原始结果。'
  };
  const t=s=>root.AppI18n?.language==='zh'?(words[s]||s):s;
  const labels={self:'Me',partner:'Partner',child:'Child',friend:'Friend',family:'Family',other:'Other','self,partner':'Me + partner'};
  const same=(a,b)=>[...a].sort().join(',')===[...b].sort().join(',');
  function create(host){
    const {api,context,refresh,task,write,report}=host;
    let supported=false,capability=null,rows=[],loaded=null,error='',serial=0,legacy=['self'],saving=false;
    const journal=()=>context().journal;
    const pending=()=>journal()?.get('feedback-input');
    async function load(){
      const c=context(),token=++serial;
      if(!c.uid||!c.sid){rows=[];loaded=null;return;}
      loaded=null;error='';
      if(capability===false)return;
      try{
        if(capability!==true){await api.feedbackCapabilities();capability=true;}
        const result=await api.feedback(c.uid,c.sid,legacy,c.limit||200);
        if(token!==serial||c.uid!==context().uid||c.sid!==context().sid)return;
        supported=true;rows=result.items;loaded={uid:c.uid,sid:c.sid};
      }catch(e){
        if(token!==serial||c.uid!==context().uid||c.sid!==context().sid)return;
        rows=[];loaded=null;
        if(e.status===404&&capability!==true){capability=false;return;}
        supported=true;error=t('Could not read feedback. Refresh before making changes.');
      }
    }
    function decorate(){
      document.querySelectorAll('.recommend-feedback,.feedback-overview').forEach(e=>e.remove());
      const c=context();if(!c.uid)return;
      const box=document.querySelector('.recommend-list')||(pending()?document.querySelector('.backend-pending-center'):null);
      if(box&&(supported||pending())){
        const note=document.createElement('div');note.className='feedback-overview';
        note.innerHTML=`<p>${esc(t('Accepted does not mean watched or liked. Not interested avoids this film for these recipients. Genre weights change only after feedback on at least 3 different films. No Memory ignores feedback.'))}</p>${pending()?`<p role="status">${esc(t('Feedback is awaiting confirmation. Retry the original feedback before making another change.'))}</p><button class="button" data-feedback-retry ${c.busy?'disabled':''}>${t('Retry original feedback')}</button>`:''}${error?`<p role="alert">${esc(error)}</p><button class="button" data-feedback-refresh ${c.busy?'disabled':''}>${t('Refresh feedback')}</button>`:''}`;
        box.prepend(note);
      }
      if(!supported||!loaded||loaded.uid!==c.uid||loaded.sid!==c.sid||error)return;
      document.querySelectorAll('[data-feedback-turn][data-movie-card]').forEach(card=>{
        const row=rows.find(r=>r.turn_id===Number(card.dataset.feedbackTurn)&&r.movie_id===Number(card.dataset.movieCard));if(!row)return;
        const node=document.createElement('div');node.className='recommend-feedback';node.setAttribute('role','group');node.setAttribute('aria-label',t('Recommendation feedback'));
        const disabled=c.busy||saving||!!pending()||!c.writable;
        const button=(action,label,pressed)=>`<button class="button" data-feedback-action="${action}" data-feedback-turn="${row.turn_id}" data-feedback-movie="${row.movie_id}" aria-pressed="${pressed}" ${disabled?'disabled':''}>${esc(t(label))}</button>`;
        node.innerHTML=`${row.legacy?`<label>${t('Feedback applies to')}<select data-feedback-scope ${disabled?'disabled':''}>${Object.entries(labels).map(([value,label])=>`<option value="${value}" ${same(value.split(','),legacy)?'selected':''}>${esc(t(label))}</option>`).join('')}</select></label><small>${t('This older recommendation has no saved recipients. Choose who this feedback applies to.')}</small>`:`<small>${t('Feedback applies to')}: ${row.subjects.map(s=>esc(t(labels[s]))).join(' + ')}</small>`}<div class="feedback-actions">${button('accepted','Accept recommendation',row.value==='accepted')}${button('not_interested','Not interested',row.value==='not_interested')}${row.value!=='none'?button('clear','Undo feedback',false):''}</div><small role="status">${esc(t(saving?'Saving feedback…':row.value==='accepted'?'Saved · Accepted':row.value==='not_interested'?'Saved · Not interested':'No feedback yet'))}</small>`;
        card.querySelector('.movie-body').append(node);
      });
    }
    async function save(body){
      const c=context(),j=c.journal;
      saving=true;refresh();
      try{
        const result=await api.saveFeedback(c.uid,body);
        j.complete('feedback-input',body,result);
        if(c.uid!==context().uid||c.sid!==context().sid)return;
        await load();report(t('Feedback saved. Future picks will use it when memory is enabled.'));
      }catch(e){
        // Network/5xx/invalid acknowledgements remain pending with the original ID.
        // These deterministic validation errors guarantee that this write did not apply.
        const known=['feedback_version_conflict','feedback_scope_conflict','feedback_exposure_not_found','invalid_feedback'];
        if(known.includes(e.code)){
          if(j.get('feedback-input')?.request_id===body.request_id)j.clear('feedback-input');
          await load();report(t(e.code==='feedback_version_conflict'?'Feedback changed in another page. The latest state has been loaded. Review it before trying again.':'Feedback was not saved. Existing decisions are retained.'));
        }else report(t('Feedback is awaiting confirmation. Retry the original feedback before making another change.'));
      }finally{saving=false;refresh();}
    }
    function click(button){
      if(button.hasAttribute('data-feedback-refresh')){task(async()=>{await load();refresh();});return true;}
      if(button.hasAttribute('data-feedback-retry')){const body=pending();if(body)task(()=>write(()=>save(body)));return true;}
      if(!button.dataset.feedbackAction)return false;
      const c=context(),row=rows.find(r=>r.turn_id===Number(button.dataset.feedbackTurn)&&r.movie_id===Number(button.dataset.feedbackMovie));
      if(!row||!loaded||loaded.uid!==c.uid||loaded.sid!==c.sid||pending()||error)return true;
      if(row.value===button.dataset.feedbackAction)return true;
      task(()=>write(async()=>{
        if(pending())return;
        const body=journal().prepare('feedback-input',{session_id:c.sid,turn_id:row.turn_id,movie_id:row.movie_id,subjects:row.subjects,action:button.dataset.feedbackAction,version:row.version});
        await save(body);
      }));return true;
    }
    function change(event){
      if(!event.target.hasAttribute('data-feedback-scope'))return;
      legacy=event.target.value.split(',');task(async()=>{await load();refresh();});
    }
    return {load,decorate,click,change};
  }
  root.RecommendationFeedback={create};
})(globalThis);
