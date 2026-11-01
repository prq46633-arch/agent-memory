'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
function render(reason,language='zh'){
  const scope={URL,AppI18n:{language},MovieUI:{esc:x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),icon:()=>'',head:()=>'',welcome:()=>'',chatLayout:()=>''}};
  vm.createContext(scope);vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/backend4-presentation.js'),'utf8'),scope);
  return scope.BackendPresentation.cards([{movie_id:4000000000001,title:'Web film',year:2025,genres:['Comedy'],reason,used_memory_ids:[]}],1);
}
test('saved web source becomes a labelled external link',()=>{
  const html=render('网页资料显示，这是一部喜剧。\nWeb source: https://en.wikipedia.org/wiki/Test_(film)');
  assert.match(html,/查看网页来源/);assert.match(html,/href="https:\/\/en.wikipedia.org\/wiki\/Test_\(film\)"/);
  assert.match(html,/rel="noopener noreferrer"/);assert.match(html,/target="_blank"/);
  assert.match(render('Evidence\nWeb source: https://example.com/film','en'),/View web source/);
});
test('unsafe sources and page HTML cannot create links or markup',()=>{
  const html=render('<img src=x onerror=alert(1)>\nWeb source: javascript:alert(1)');
  assert.doesNotMatch(html,/<a /);assert.doesNotMatch(html,/<img/);assert.match(html,/&lt;img/);
});
