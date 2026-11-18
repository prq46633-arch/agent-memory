'use strict';
(function(root){
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const words={
    'Add memory':'手动录入记忆','Preview text':'文字抽取预览','Extract memories':'文字抽取','Subject':'记忆主体','Type':'记忆类型','Layer':'记忆层级',
    'Value or film title':'内容或电影片名','Attitude':'态度','Strength':'偏好强度','Viewing status':'观看状态','Film year (optional)':'电影年份（可选）',
    'Source or note (optional)':'来源或备注（可选）','Session scope':'关联会话','No session':'不关联会话',
    'Choose a session':'请选择会话','No open sessions':'暂无可关联的会话',
    'No open sessions. Create one to save this short-term memory.':'当前没有可关联的会话。新建并关联后，就可以保存这条短期记忆。',
    'Could not load sessions. Refresh the list to try again.':'会话列表加载失败，请刷新列表后重试。',
    'Create and link session':'新建并关联会话','Confirm session creation':'重试新建会话','Creating session…':'正在新建会话…',
    'Refresh session list':'刷新会话列表','Refreshing sessions…':'正在刷新会话列表…',
    'Session creation could not be confirmed. Your draft is kept. Try the same action again.':'未能确认会话已创建。填写的内容已保留，请再次点击按钮重试。',
    'Save memory':'保存记忆','Cancel':'取消','Text to extract':'待抽取文字','Generate preview':'生成预览',
    'Review extracted memories':'核对抽取的记忆','Extracted memory preview':'抽取记忆预览','Save selected memories':'保存勾选的记忆','Back to text':'返回编辑原文',
    'No memories were extracted. Nothing was saved.':'没有抽取出记忆，未保存任何内容。',
    'Nothing is saved until you select memories and confirm.':'勾选并确认保存前，不会写入记忆。',
    'Short-term memories require an open session. Film records use the event layer.':'短期记忆需要关联未结束的会话；具体电影记录使用事件层。',
    'Manual entry uses your chosen fields. Text preview sends only the supplied text to the configured real model.':'手动录入按你填写的字段保存。文字预览只把输入的文字发送到已配置的真实模型。',
    'Use a genre such as sci-fi, comedy, romance or horror.':'类型偏好请填写 sci-fi（科幻）、comedy（喜剧）、romance（爱情）或 horror（恐怖）等标准值。',
    'Weak / medium / strong start at confidence 0.4 / 0.6 / 0.8. Repeated facts can reinforce existing memories.':'弱／中／强的初始置信度分别为 0.4／0.6／0.8；重复内容可能强化已有记忆。',
    'Pending memory save':'记忆保存待确认','Retry original save':'核对并重试原保存请求',
    'The save outcome is unconfirmed. The original content and request ID are retained. Review before retrying; no new request will be created.':'保存结果尚未确认，原内容和请求编号已保留。核对后可使用同一编号重试，不会创建新请求。',
    'Select at least one memory.':'请至少勾选一条记忆。','Choose an open session for short-term memories.':'请为短期记忆选择未结束的会话。',
    'Connect a user first.':'请先连接用户。','Memory entry is unavailable on this backend.':'当前后端尚未提供记忆录入接口。',
    'Preview is unavailable in Mock mode. Use manual entry or connect the real service.':'模拟模式不进行真实抽取，请手动录入或连接真实服务。',
    'Preview failed. Nothing was saved.':'预览失败，未保存任何记忆。','Memory save confirmed.':'记忆保存已确认。',
    'Manual entry: ':'手动录入：','Long-term':'长期','Current session':'当前会话短期','Film event':'电影事件',
    'You':'本人','Partner':'伴侣','Child':'孩子','Friend':'朋友','Family':'家人','Other':'其他人',
    'Genre':'类型偏好','Style':'风格','Actor':'演员','Director':'导演','Film':'具体电影','Context':'情境','Constraint':'约束','Trait':'特征',
    'Like':'喜欢','Dislike':'不喜欢','Want':'想看','Neutral':'中性','Unknown':'未知','Watched':'已看','Not watched':'未看',
    'Weak':'弱','Medium':'中','Strong':'强','Original text':'输入原文','Selected memories':'待保存的记忆',
    'Saved memories':'本次保存涉及的记忆','Session':'会话','Preferred genre':'电影类型偏好','Action':'动作','Adventure':'冒险','Animation':'动画','Children':'儿童','Comedy':'喜剧','Crime':'犯罪','Documentary':'纪录片','Drama':'剧情','Fantasy':'奇幻','Film noir':'黑色电影','Horror':'恐怖','Musical':'歌舞','Mystery':'悬疑','Romance':'爱情','Science fiction':'科幻','Thriller':'惊悚','War':'战争','Western':'西部','Your saved memory may be outside the current filters.':'保存的记忆可能不在当前筛选范围内。'
  };
  const t=s=>root.AppI18n?.language==='zh'?(words[s]||s):s;
  const enums={about:{self:'You',partner:'Partner',child:'Child',friend:'Friend',family:'Family',other:'Other'},
    type:{genre:'Genre',style:'Style',actor:'Actor',director:'Director',movie:'Film',context:'Context',constraint:'Constraint',trait:'Trait'},
    layer:{long:'Long-term',short:'Current session',event:'Film event'},sentiment:{like:'Like',dislike:'Dislike',want:'Want',neutral:'Neutral'},
    seen:{unknown:'Unknown',yes:'Watched',no:'Not watched'},strength:{weak:'Weak',medium:'Medium',strong:'Strong'}};
  const genres={action:'Action',adventure:'Adventure',animation:'Animation',children:'Children',comedy:'Comedy',crime:'Crime',documentary:'Documentary',drama:'Drama',fantasy:'Fantasy','film-noir':'Film noir',horror:'Horror',musical:'Musical',mystery:'Mystery',romance:'Romance','sci-fi':'Science fiction',thriller:'Thriller',war:'War',western:'Western'};
  const shownValue=c=>c.type==='genre'?c.value.split('|').map(v=>t(genres[v]||v)).join(' / '):(c.movie_title||c.value);
  function create(host){
    const {api,context,sessionName,listSessions,createSession,dialog,task,write,report,onSaved}=host;
    let preview=null,lastMode='manual',openSessions=[],sessionListFailed=false;
    const ctx=()=>{const c=context();if(!c.uid||!c.journal)throw Error(t('Connect a user first.'));return c;};
    const select=(name,label,values,current)=>`<label for="mi-${name}">${t(label)}<select id="mi-${name}" name="${name}">${Object.entries(values).map(([v,title])=>`<option value="${v}" ${v===current?'selected':''}>${t(title)}</option>`).join('')}</select></label>`;
    async function loadSessions(){
      try{openSessions=(await listSessions()).filter(s=>!s.ended_at);sessionListFailed=false;}
      catch(e){openSessions=[];sessionListFailed=!(e.status===404&&e.code==='user_not_found');}
    }
    function scope(){return `<div class="memory-input-scope"><label for="mi-session_id">${t('Session scope')}<select id="mi-session_id" name="session_id" aria-describedby="mi-session-help"></select></label><small id="mi-session-help" role="status" hidden></small><button type="button" class="button" data-memory-input="scope" hidden></button></div>`;}
    function syncScope(form,selected){
      const field=form.querySelector('#mi-session_id'),help=form.querySelector('#mi-session-help'),action=form.querySelector('[data-memory-input="scope"]');
      const short=form.id==='memory-input-manual'?form.querySelector('#mi-layer').value==='short':form.id==='memory-input-confirm'&&Array.from(form.querySelectorAll('[name="candidate"]:checked')).some(box=>preview.candidates[Number(box.value)].layer==='short');
      const c=ctx(),noSessions=openSessions.length===0,retry=!!c.journal.get('create');
      const placeholder=short?(noSessions&&!sessionListFailed?'No open sessions':'Choose a session'):'No session';
      const options=`<option value=""${short?' disabled=""':''}>${t(placeholder)}</option>`+openSessions.map(s=>`<option value="${s.session_id}">${esc(sessionName(s))}</option>`).join('');
      const previous=String(selected??field.value),has=id=>openSessions.some(s=>String(s.session_id)===id);
      if(field.innerHTML!==options)field.innerHTML=options;
      const current=String(c.sid||'');
      field.value=has(previous)?previous:(short?(has(current)?current:openSessions.length===1?String(openSessions[0].session_id):''):'');
      field.required=short;field.disabled=noSessions;
      help.hidden=!(sessionListFailed||(short&&noSessions));
      help.textContent=help.hidden?'':t(sessionListFailed?'Could not load sessions. Refresh the list to try again.':'No open sessions. Create one to save this short-term memory.');
      action.hidden=!(sessionListFailed||(short&&(noSessions||retry)));
      action.textContent=t(sessionListFailed?'Refresh session list':retry?'Confirm session creation':'Create and link session');
      form.querySelector('.dialog-actions .primary').disabled=short&&(noSessions||retry);
    }
    function shell(title,html,desktopTitle=title){
      const heading=desktopTitle===title?t(title):`<span class="memory-mobile-only">${t(title)}</span><span class="memory-desktop-only">${t(desktopTitle)}</span>`;
      dialog(`<section class="memory-input-dialog" data-i18n-skip><h2>${heading}</h2><div id="memory-input-error" role="alert" tabindex="-1" hidden></div>${html}</section>`);
    }
    function error(e){const box=document.querySelector('#memory-input-error');if(box){box.hidden=false;box.textContent=e.message||String(e);box.focus();}else report(e);}
    function values(form){return Object.fromEntries(new FormData(form));}
    function persist(form){ctx().journal.set('memory-input-draft',{mode:lastMode,values:values(form)});}
    function pending(){return ctx().journal.get('memory-input');}
    function pendingDialog(){const body=pending();shell('Pending memory save',`<p>${t('The save outcome is unconfirmed. The original content and request ID are retained. Review before retrying; no new request will be created.')}</p><details><summary>${t('Selected memories')}</summary><pre>${esc(JSON.stringify(body,null,2))}</pre></details><div class="dialog-actions"><button class="button" data-action="close">${t('Cancel')}</button><button class="button primary" data-memory-input="retry">${t('Retry original save')}</button></div>`);}
    async function open(mode){
      ctx();if(pending()){pendingDialog();return;}
      let caps;try{[caps]=await Promise.all([api.memoryInputCapabilities(),loadSessions()]);}catch{throw Error(t('Memory entry is unavailable on this backend.'));}
      if(mode==='preview'&&!caps.preview)throw Error(t('Preview is unavailable in Mock mode. Use manual entry or connect the real service.'));
      render(mode);
    }
    function render(mode){
      lastMode=mode;const c=ctx(),saved=c.journal.get('memory-input-draft',{}),v=saved.mode===mode?saved.values:{};
      const sid=v?.session_id??c.sid??'';
      if(mode==='preview'){
        shell('Preview text',`<p class="memory-mobile-only">${t('Manual entry uses your chosen fields. Text preview sends only the supplied text to the configured real model.')}</p><form id="memory-input-preview"><label for="mi-text">${t('Text to extract')}<textarea id="mi-text" name="text" required maxlength="10000" rows="6">${esc(v?.text||'')}</textarea></label>${scope()}<p class="memory-mobile-only">${t('Nothing is saved until you select memories and confirm.')}</p><div class="dialog-actions"><button type="button" class="button" data-action="close">${t('Cancel')}</button><button class="button primary">${t('Generate preview')}</button></div></form>`,'Extract memories');
        syncScope(document.querySelector('#memory-input-preview'),sid);
        document.querySelector('#mi-text').focus();return;
      }
      shell('Add memory',`<form id="memory-input-manual"><div class="memory-input-grid">${select('about','Subject',enums.about,v?.about||'self')}${select('type','Type',enums.type,v?.type||'genre')}${select('layer','Layer',enums.layer,v?.layer||'long')}${select('sentiment','Attitude',enums.sentiment,v?.sentiment||'like')}${select('strength','Strength',enums.strength,v?.strength||'medium')}${scope()}</div>${select('genre','Preferred genre',genres,v?.genre||v?.value||'sci-fi')}<label id="mi-value-label" for="mi-value">${t('Value or film title')}<input id="mi-value" name="value" required maxlength="500" value="${esc(v?.value||'')}"></label><small id="mi-genre-hint">${t('Use a genre such as sci-fi, comedy, romance or horror.')}</small><div id="mi-film-fields" class="memory-input-grid">${select('seen','Viewing status',enums.seen,v?.seen||'unknown')}<label for="mi-year">${t('Film year (optional)')}<input id="mi-year" name="movie_year" type="number" min="1870" max="2100" value="${esc(v?.movie_year||'')}"></label></div><label for="mi-source">${t('Source or note (optional)')}<textarea id="mi-source" name="source_text" rows="3" maxlength="10000">${esc(v?.source_text||'')}</textarea></label><p class="memory-mobile-only">${t('Short-term memories require an open session. Film records use the event layer.')}</p><small class="memory-mobile-only">${t('Weak / medium / strong start at confidence 0.4 / 0.6 / 0.8. Repeated facts can reinforce existing memories.')}</small><div class="dialog-actions"><button type="button" class="button" data-action="close">${t('Cancel')}</button><button class="button primary">${t('Save memory')}</button></div></form>`);
      syncManual(sid);document.querySelector(document.querySelector('#mi-type').value==='genre'?'#mi-genre':'#mi-value').focus();
    }
    function syncManual(selected){const type=document.querySelector('#mi-type'),layer=document.querySelector('#mi-layer');const film=type.value==='movie';if(film)layer.value='event';document.querySelector('#mi-film-fields').hidden=!film;document.querySelector('#mi-genre-hint').hidden=true;document.querySelector('#mi-genre').closest('label').hidden=type.value!=='genre';document.querySelector('#mi-value-label').hidden=type.value==='genre';document.querySelector('#mi-value').required=type.value!=='genre';syncScope(layer.form,selected);}
    function showPreview(){
      const previous=document.querySelector('#memory-input-confirm'),selected=previous?new FormData(previous).getAll('candidate').map(Number):preview.candidates.map((_,i)=>i),sid=previous?previous.elements.session_id.value:preview.session_id;
      shell('Review extracted memories',`<p class="memory-mobile-only">${t('Nothing is saved until you select memories and confirm.')}</p>${preview.candidates.length?`<form id="memory-input-confirm">${scope()}<div class="memory-input-candidates">${preview.candidates.map((c,i)=>`<label class="memory-input-candidate"><input type="checkbox" name="candidate" value="${i}" ${selected.includes(i)?'checked':''}><span><strong>${esc(shownValue(c))}</strong><small>${t(enums.about[c.about])} · ${t(enums.layer[c.layer])} · ${t(enums.type[c.type])} · ${t(enums.sentiment[c.sentiment])}</small><q>${esc(c.evidence)}</q></span></label>`).join('')}</div><div class="dialog-actions"><button type="button" class="button" data-memory-input="back">${t('Back to text')}</button><button class="button primary">${t('Save selected memories')}</button></div></form>`:`<p>${t('No memories were extracted. Nothing was saved.')}</p><button class="button" data-memory-input="back">${t('Back to text')}</button>`}${preview.warnings.map(w=>`<p class="backend-warning">${esc(w)}</p>`).join('')}<details><summary>${t('Original text')}</summary><p>${esc(preview.source_text)}</p></details>`,'Extracted memory preview');
      const form=document.querySelector('#memory-input-confirm');if(form)syncScope(form,sid);
    }
    async function resolveScope(button){
      const form=button.form,field=form.elements.session_id,refresh=sessionListFailed;
      if(form.id==='memory-input-manual')persist(form);
      button.disabled=true;button.textContent=t(refresh?'Refreshing sessions…':'Creating session…');
      const showing=()=>form.isConnected&&document.querySelector('#modal').open;
      let selected,failed=false;
      try{
        if(refresh)await loadSessions();
        else await write(async()=>{
          const retry=!!ctx().journal.get('create');
          if(!retry){await loadSessions();if(sessionListFailed||openSessions.length)return;}
          const created=await createSession();selected=created.session_id;
          await loadSessions();if(sessionListFailed){openSessions=[created];sessionListFailed=false;}
        });
      }catch{failed=true;}
      finally{button.disabled=false;if(showing()){
        syncScope(form,selected);
        if(form.id==='memory-input-manual')persist(form);
        if(failed)error(Error(t('Session creation could not be confirmed. Your draft is kept. Try the same action again.')));
        else {document.querySelector('#memory-input-error').hidden=true;(field.disabled?button:field).focus();}
      }}
    }
    async function save(body){
      const c=ctx(),owner=c.uid,token=c.epoch,journal=c.journal;
      const existing=journal.get('memory-input');if(existing&&JSON.stringify(existing)!==JSON.stringify(body))throw Error(t('Pending memory save'));
      journal.set('memory-input',body); // Storage must succeed before the HTTP write.
      try{
        const result=await api.saveMemories(owner,body);
        journal.set('memory-input-result',result);
        if(JSON.stringify(journal.get('memory-input'))===JSON.stringify(body))journal.clear('memory-input');
        journal.clear('memory-input-draft');
        if(context().uid!==owner||context().epoch!==token)return;
        document.querySelector('#modal').close();await onSaved(result);
        report(t('Memory save confirmed.')+' '+result.memories.length);
      }catch(e){
        if([400,404].includes(e.status)&&e.code!=='invalid_response')journal.clear('memory-input');
        if(context().uid===owner&&context().epoch===token){if(journal.get('memory-input'))pendingDialog();error(e);}
      }
    }
    function click(b){const action=b.dataset.memoryInput;if(!action)return false;
      if(action==='manual'||action==='preview')task(()=>open(action));
      if(action==='back')render('preview');
      if(action==='scope')task(()=>resolveScope(b));
      if(action==='retry')task(()=>write(()=>save(pending())));
      return true;
    }
    function submit(e){
      const form=e.target;if(!['memory-input-manual','memory-input-preview','memory-input-confirm'].includes(form.id))return false;e.preventDefault();if(context().busy)return true;
      let v=values(form);try{
        if(form.id==='memory-input-manual'){
          persist(form);const c={about:v.about,type:v.type,layer:v.type==='movie'?'event':v.layer,value:v.type==='genre'?v.genre:v.value,sentiment:v.sentiment,strength:v.strength,seen:v.type==='movie'?v.seen:'unknown'};
          if(v.type==='movie'){c.movie_title=v.value;if(v.movie_year)c.movie_year=Number(v.movie_year);}
          if(c.layer==='short'&&!v.session_id)throw Error(t('Choose an open session for short-term memories.'));
          const source=v.source_text||t('Manual entry: ')+shownValue(c);
          const body={request_id:crypto.randomUUID(),session_id:v.session_id?Number(v.session_id):null,source_text:source,candidates:[c]};
          task(()=>write(()=>save(body)));
        }else if(form.id==='memory-input-preview'){
          persist(form);const c=ctx(),token=c.epoch,owner=c.uid,body={text:v.text,session_id:v.session_id?Number(v.session_id):null};
          form.querySelectorAll('input,textarea,select,button').forEach(el=>el.disabled=true);
          task(async()=>{try{const result=await api.previewMemories(owner,body);if(context().epoch!==token||context().uid!==owner)return;preview={...result,session_id:body.session_id};showPreview();}catch(e){if(context().epoch===token&&context().uid===owner){render('preview');error(Error(t('Preview failed. Nothing was saved.')));}}});
        }else{
          const selected=new FormData(form).getAll('candidate').map(Number),candidates=selected.map(i=>preview.candidates[i]);
          if(!candidates.length)throw Error(t('Select at least one memory.'));
          if(candidates.some(c=>c.layer==='short')&&!v.session_id)throw Error(t('Choose an open session for short-term memories.'));
          const body={request_id:crypto.randomUUID(),session_id:v.session_id?Number(v.session_id):null,source_text:preview.source_text,candidates};
          task(()=>write(()=>save(body)));
        }
      }catch(e){error(e);}return true;
    }
    document.addEventListener('input',e=>{const form=e.target.closest('#memory-input-manual,#memory-input-preview');if(form)try{persist(form);}catch(err){error(err);}});
    document.addEventListener('change',e=>{
      const form=e.target.form;
      if(form?.id==='memory-input-manual'){syncManual();try{persist(form);}catch(err){error(err);}}
      if(form?.id==='memory-input-confirm'&&e.target.name==='candidate')syncScope(form);
    });
    root.addEventListener('ui-language-change',()=>{if(document.querySelector('.memory-input-dialog')&&document.querySelector('#modal').open&&!context().busy){if(pending())pendingDialog();else if(document.querySelector('#memory-input-confirm'))showPreview();else render(lastMode);}});
    return {click,submit,open};
  }
  root.MemoryInputUI={create,t};
})(globalThis);
