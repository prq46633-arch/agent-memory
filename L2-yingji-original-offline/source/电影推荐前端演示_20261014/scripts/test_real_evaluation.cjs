// Offline evaluator checks. Injected doubles are never evidence of DeepSeek quality.
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {specs,score,runEvaluation}=require('./evaluate_real.cjs'),f=require('./backend4-fixtures.cjs');
const pref=(extra={})=>f.memory({about:'self',type:'genre',value:'sci-fi',layer:'long',status:'active',sentiment:'like',...extra});
const reply=(extra={})=>f.chat({request_id:'r',session_id:72,strategy:'all'},{used_memory_ids:[3],recommendations:[f.card({genres:['Sci-Fi'],used_memory_ids:[3]})],...extra});
test('extraction requires the correct genre, sentiment, subject, layer and active status',()=>{
  for(const change of [{value:'comedy'},{sentiment:'dislike'},{about:'partner'},{layer:'short'},{status:'deleted'},{type:'context'}])assert.equal(score(specs[0],'all',[pref(change)],reply()).preference_extracted,false);
  assert.equal(score(specs[0],'all',[pref()],reply()).preference_extracted,true);
});
test('historical constraints and actual memory use are checked independently',()=>{
  const check=score(specs[0],'all',[pref()],reply({used_memory_ids:[]}));assert.equal(check.historical_preference,true);assert.equal(check.historical_memory_used,false);
  assert.equal(score(specs[0],'selective',[pref()],reply({recommendations:[f.card({genres:['Comedy']})]})).historical_preference,false);
});
test('card memory references, empty results and partial success cannot falsely pass',()=>{
  assert.equal(score(specs[0],'all',[pref()],reply({recommendations:[f.card({used_memory_ids:[999]})]})).reference_integrity,false);
  const empty=score(specs[0],'all',[pref()],reply({recommendations:[]}));assert.equal(empty.historical_preference,false);assert.equal(empty.recommendations_present,false);
  assert.equal(score(specs[0],'all',[pref()],reply({status:'partial_success'})).saved,false);
});
test('negative preference excludes horror; no is scored only as a memory-free baseline',()=>{
  const mem=[pref({value:'horror',sentiment:'dislike'})];assert.equal(score(specs[1],'all',mem,reply({recommendations:[f.card({genres:['Horror']})]})).historical_preference,false);
  const no=score(specs[1],'no',mem,reply({used_memory_ids:[],recommendations:[f.card({genres:['Horror'],used_memory_ids:[]})]}));assert.equal(no.no_memory,true);assert.equal(no.historical_preference,null);assert.equal(no.historical_memory_used,null);
  assert.equal(score(specs[1],'no',mem,reply()).no_memory,false);
});
async function withOutput(fn){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'movie-real-eval-')),output=path.join(dir,'eval.json');try{await fn(output);}finally{if(fs.existsSync(output))fs.unlinkSync(output);fs.rmdirSync(dir);}}
test('mock health blocks live evaluation before any writes',()=>withOutput(async output=>{
  const r=await runEvaluation({output,origin:'unit-test-double',api:{health:async()=>({dependency_mode:'mock'})}});assert.equal(r.reason,'real_dependency_required');assert.equal(r.cases.length,0);
}));
for(const stop of ['create_session','chat','end_session'])test('unknown '+stop+' persists exact intent and stops all subsequent operations',()=>withOutput(async output=>{
  const calls=[];let body;
  const api={health:async()=>({dependency_mode:'real'}),create:async b=>{calls.push('create_session');if(stop==='create_session'){body=b;throw Error('network');}return f.session(b.user_id,72);},chat:async b=>{calls.push('chat');if(stop==='chat'){body=b;throw Error('network');}return f.chat(b);},memories:async()=>({memories:[pref()]}),end:async(uid,sid)=>{calls.push('end_session');body={user_id:uid,session_id:sid};throw Error('network');}};
  const r=await runEvaluation({output,origin:'unit-test-double',api});assert.equal(r.status,'blocked');const disk=JSON.parse(fs.readFileSync(output));assert.equal(disk.cases.length,1);assert.equal(disk.cases[0].pending.operation,stop);assert.deepEqual(disk.cases[0].pending.body,body);assert.equal(calls.at(-1),stop);
  await assert.rejects(runEvaluation({output,origin:'unit-test-double',api}),/output_exists/);
}));
