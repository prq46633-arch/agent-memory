'use strict';
(function(root){
  const genres=[
    ['科幻','Science fiction',/科幻|\bsci[ -]?fi\b|\bscience fiction\b/ig],
    ['喜剧','Comedy',/喜剧|\bcomed(?:y|ies)\b/ig],
    ['动画','Animation',/动画|\banimat(?:ion|ed)\b/ig],
    ['悬疑','Mystery',/悬疑|\bmyster(?:y|ies)\b/ig],
    ['惊悚','Thriller',/惊悚|\bthrillers?\b/ig],
    ['恐怖','Horror',/恐怖|\bhorror\b/ig],
    ['动作','Action',/动作|\baction\b/ig],
    ['冒险','Adventure',/冒险|\badventure\b/ig],
    ['爱情','Romance',/爱情|\broman(?:ce|tic)\b/ig],
    ['剧情','Drama',/剧情|\bdrama\b/ig],
    ['纪录','Documentary',/纪录|\bdocumentar(?:y|ies)\b/ig],
    ['奇幻','Fantasy',/奇幻|\bfantasy\b/ig],
    ['犯罪','Crime',/犯罪|\bcrime\b/ig],
    ['战争','War',/战争|\bwar\b/ig]
  ];
  const short=(text,n=24)=>{const chars=Array.from(text);return chars.length>n?chars.slice(0,n).join('')+'…':text;};
  function topic(preview,{language=root.AppI18n?.language||'zh',turns=0}={}){
    const zh=language==='zh',text=typeof preview==='string'?preview.replace(/\s+/g,' ').trim():'';
    if(!text||greeting(text))return turns?(zh?'电影交流':'Movie conversation'):(zh?'新对话':'New conversation');
    const quoted=text.match(/《([^》]{1,40})》|[“"]([^”"]{1,40})[”"]/);
    if(quoted){const title=short(quoted[1]||quoted[2],18);return zh?`《${title}》相关电影`:`Films related to “${title}”`;}
    const positive=[];
    for(const clause of text.split(/[，,。.!?！？;；\n]|但是|不过|\bbut\b/i)){
      for(const [cn,en,pattern] of genres){
        pattern.lastIndex=0;
        for(const match of clause.matchAll(pattern)){
          const prefix=clause.slice(Math.max(0,match.index-32),match.index);
          if(/(?:不要|不喜欢|不想看|避免|避开|排除|别看|不看|\b(?:no|not|avoid|without|exclude|dislike))[^、,，。;；]{0,20}$/i.test(prefix))continue;
          if(!positive.some(x=>x[0]===cn))positive.push([cn,en]);
        }
      }
    }
    if(positive.length){const names=positive.slice(0,2).map(x=>x[zh?0:1]).join(zh?'、':' & ');return zh?names+'电影推荐':names+' picks';}
    if(/推荐|选片|挑.*电影|\b(?:recommend|suggest|movie picks?)\b/i.test(text))return zh?'电影推荐':'Movie recommendations';
    return short(text,zh?24:42);
  }
  function when(value,{language=root.AppI18n?.language||'zh',now=new Date()}={}){
    const date=new Date(value),zh=language==='zh';
    if(!Number.isFinite(date.getTime()))return zh?'时间未知':'Date unavailable';
    const parts=d=>Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(d).map(p=>[p.type,p.value]));
    const d=parts(date),today=parts(now),days=(Date.UTC(+today.year,+today.month-1,+today.day)-Date.UTC(+d.year,+d.month-1,+d.day))/86400000;
    const time=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(date);
    if(days===0)return (zh?'今天 ':'Today ')+time;
    if(days===1)return (zh?'昨天 ':'Yesterday ')+time;
    const day=zh?`${d.year!==today.year?d.year+'年':''}${+d.month}月${+d.day}日`:`${d.year!==today.year?d.year+'/':''}${d.month}/${d.day}`;
    return day+' '+time;
  }
  function name(session,preview='',options={}){
    if(!session)return options.language==='en'?'New conversation':'新对话';
    return when(session.started_at,options)+' · '+topic(preview,{...options,turns:session.turn_count});
  }
  function label(session,preview='',options={}){
    const zh=(options.language||root.AppI18n?.language||'zh')==='zh';
    return name(session,preview,options)+` · ${session.turn_count}${zh?'轮':' turns'}`+(session.ended_at?(zh?' · 已结束':' · Ended'):'');
  }
  const greeting=text=>/^(?:你好|您好|嗨|谢谢|好的|hello|hi|hey|thanks|thank you|ok|okay)[\s，。！？,.!?]*$/i.test(text.trim());
  function preview(messages){return messages.find(m=>m.role==='user'&&typeof m.text==='string'&&m.text.trim()&&!greeting(m.text))?.text||'';}
  root.SessionLabels={topic,when,name,label,preview};
  if(typeof module!=='undefined'&&module.exports)module.exports=root.SessionLabels;
})(globalThis);
