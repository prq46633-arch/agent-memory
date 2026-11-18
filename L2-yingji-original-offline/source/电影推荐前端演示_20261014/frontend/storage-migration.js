'use strict';
// One-time copy of legacy demo preferences, never interpreted as backend4 identities.
for(const [oldKey,newKey] of [
  ['yingji-delivery-user','yingji:demo:user'],
  ['yingji-orbit-motion','yingji:demo:motion'],
  ...['demo','guest'].flatMap(id=>[
    ['yingji-delivery-session-'+id,'yingji:demo:session:'+id],
    ['yingji-avatar-v1-'+id,'yingji:demo:'+id+':avatar']
  ])
]){
  if(localStorage.getItem(newKey)===null && localStorage.getItem(oldKey)!==null)
    localStorage.setItem(newKey,localStorage.getItem(oldKey));
}
