// Pure form-prompt contracts; no browser, requests, model calls or saved data.
const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
function load(language){
  const scope={AppI18n:{language},MovieUI:{esc:x=>x,icon:()=>'',head:()=>'',welcome:()=>'',chatLayout:()=>''}};
  vm.createContext(scope);vm.runInContext(fs.readFileSync(path.join(__dirname,'../frontend/backend4-presentation.js'),'utf8'),scope);
  return scope;
}
test('Chinese interface generates Chinese request without altering free text',()=>{
  const s=load('zh'),notes='  原始需求 😀  ';
  const text=s.BackendPresentation.recommendationPrompt({genre:'Sci-Fi',avoid:'Horror',notes});
  assert.match(text,/用中文说明/);assert.match(text,/想看科幻/);assert.match(text,/避开恐怖/);assert.ok(text.endsWith(notes));assert.doesNotMatch(text,/Recommend up/);
});
test('English interface retains the English form request and exact notes',()=>{
  const s=load('en'),notes='  Keep this exact text.  ';
  const text=s.BackendPresentation.recommendationPrompt({genre:'Comedy',notes});
  assert.match(text,/Recommend up to three/);assert.match(text,/reply in English/);assert.match(text,/comedy films/);assert.ok(text.endsWith(notes));assert.doesNotMatch(text,/[\u4e00-\u9fff]/);
});
test('language changes affect new generated requests without rewriting prior ones',()=>{
  const s=load('zh'),old=s.BackendPresentation.recommendationPrompt();s.AppI18n.language='en';
  assert.match(old,/所选记忆策略/);assert.match(s.BackendPresentation.recommendationPrompt(),/Use my saved preferences/);
});
