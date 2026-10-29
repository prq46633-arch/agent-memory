'use strict';
// English presentation for the owned demo catalog. Stored values and wire commands stay canonical.
(function(root){
  const labels={
    '新的选片对话':'New movie conversation',
    '科幻':'Sci-Fi','喜剧':'Comedy','动画':'Animation','悬疑':'Mystery','恐怖':'Horror','剧情':'Drama',
    '星海回声':'Echoes of the Stars','第七颗行星':'The Seventh Planet','周末奇遇':'A Weekend Surprise',
    '小镇放映室':'The Small-Town Cinema','时间之外':'Beyond Time','午夜来信':'Letters at Midnight',
    '云端邮局':'The Cloud Post Office','消失的车站':'The Missing Station','夏日留声':'Echoes of Summer',
    '月亮便利店':'The Moonlight Store','好运交换所':'The Luck Exchange','最后一束光':'The Last Light',
    '在宇宙尽头，收到一封来自昨天的信。':'At the edge of the universe, a letter arrives from yesterday.',
    '一段穿越星际的寻找，也是一场自我重逢。':'A search across the stars becomes a journey back to yourself.',
    '一次走错站的旅行，一群恰好遇见的人。':'One wrong stop. A group of people in just the right place.',
    '小镇最后一家电影院，迎来最热闹的夏天。':'The last cinema in town welcomes its liveliest summer.',
    '当每个人的时间开始以不同速度流动。':'What if time moved at a different speed for everyone?',
    '每天午夜，门下都会出现一封没有署名的信。':'Every midnight, an unsigned letter slips under the door.',
    '一位小小邮差，替云朵送出未说完的话。':'A little courier delivers the words the clouds never said.',
    '列车停靠的地方，地图上却从未存在。':'The train stops at a station that has never appeared on a map.',
    '循着一盘旧磁带，重新听见故乡的夏天。':'An old cassette brings the sounds of a hometown summer back to life.',
    '夜幕降临，奇妙的客人们推开同一扇门。':'At nightfall, extraordinary visitors step through the same door.',
    '当好运也能交换，你会留下什么？':'If good luck could be traded, what would you keep?',
    '漫长的极夜里，一支小队守护着最后的光。':'Through a long polar night, a small team protects the last light.',
    '从演示片库中探索不同选择':'Explore different choices in the demo collection'
  };
  const predicates={likes:'Likes',dislikes:'Dislikes',seen:'Has watched',not_seen:'Has not watched',wants:'Wants to watch',requires:'This session: only',excludes:'This session: exclude'};
  function text(value){
    if(Object.hasOwn(labels,value))return labels[value];
    const duration=String(value??'').match(/^本次时长不超过 (\d+) 分钟$/);
    if(duration)return `Session runtime: at most ${duration[1]} minutes`;
    for(const [prefix,predicate] of Object.entries({'不喜欢':'dislikes','没看过':'not_seen','本次只看':'requires','本次不看':'excludes','喜欢':'likes','看过':'seen','想看':'wants'})){
      if(String(value).startsWith(prefix)&&Object.hasOwn(labels,String(value).slice(prefix.length)))return `${predicates[predicate]} ${labels[String(value).slice(prefix.length)]}`;
    }
    return value;
  }
  function fact(m){return m.target==='duration'?`Session runtime: at most ${m.predicate} minutes`:`${predicates[m.predicate]||m.predicate} ${text(m.target)}`;}
  function matches(value,query){return String(value??'').toLowerCase().includes(query.toLowerCase())||String(text(value)??'').toLowerCase().includes(query.toLowerCase());}
  root.DemoCopy={text,fact,matches};
})(globalThis);
