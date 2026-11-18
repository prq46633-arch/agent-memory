// Live HTTP evaluation. No interception, synthetic success, or automatic POST retry.
const fs=require('node:fs'),path=require('node:path');
const {Backend4}=require('../frontend/api-client.js');
const specs=[
  {name:'positive_preference',message:'我一直喜欢科幻电影。请推荐科幻电影。',genre:'Sci-Fi',value:'sci-fi',sentiment:'like'},
  {name:'negative_preference',message:'我一直不喜欢恐怖电影，请不要推荐恐怖电影。',exclude:'Horror',value:'horror',sentiment:'dislike'}
];
function matchingMemories(memories,spec){return memories.filter(m=>m.about==='self'&&m.layer==='long'&&m.type==='genre'&&m.status==='active'&&m.sentiment===spec.sentiment&&String(m.value).toLowerCase().split('|').includes(spec.value));}
function score(spec,strategy,memories,reply){
  const known=new Set(memories.map(m=>m.memory_id)),relevant=new Set(matchingMemories(memories,spec).map(m=>m.memory_id));
  const cards=reply.recommendations;
  return {
    preference_extracted:relevant.size>0,
    saved:reply.status==='success'&&reply.recommendation_status==='saved',
    recommendations_present:cards.length>0,
    reference_integrity:[...reply.used_memory_ids,...cards.flatMap(m=>m.used_memory_ids)].every(id=>known.has(id)),
    no_memory:strategy==='no'?reply.used_memory_ids.length===0&&cards.every(m=>m.used_memory_ids.length===0):null,
    historical_memory_used:strategy==='no'?null:reply.used_memory_ids.some(id=>relevant.has(id)),
    // No is a baseline: historical preference is deliberately not its constraint.
    historical_preference:strategy==='no'?null:cards.length>0&&cards.every(m=>spec.exclude?!m.genres.includes(spec.exclude):m.genres.includes(spec.genre))
  };
}
async function runEvaluation({api,output,origin,caseSpecs=specs}){
  // A second run must not overwrite unresolved bodies or previously measured results.
  if(fs.existsSync(output))throw new Error('evaluation_output_exists_choose_a_new_path_or_resolve_original_requests');
  const result={date:new Date().toISOString(),origin,transport:'real HTTP',mode:null,status:'not_started',cases:[],limits:['Two fixed preferences, six independent user/strategy cases; not a statistical quality ranking','No-memory is a baseline, not scored against historical preferences','Genres checked against returned metadata; no duration, external search, or human reason-quality score']};
  function save(){fs.mkdirSync(path.dirname(output),{recursive:true});fs.writeFileSync(output+'.tmp',JSON.stringify(result,null,2));fs.renameSync(output+'.tmp',output);}
  function failure(error){return {status:error.status??null,code:error.code||'evaluation_error',message:error.message};}
  async function operation(c,kind,body,call){
    c.pending={operation:kind,body,started_at:new Date().toISOString()};save();
    const response=await call();c.acknowledged.push({operation:kind,body,response});delete c.pending;save();return response;
  }
  try{
    const h=await api.health();result.mode=h.dependency_mode;
    if(h.dependency_mode!=='real'){result.status='blocked';result.reason='real_dependency_required';save();return result;}
    result.status='running';save();const run=Date.now()*10;
    for(const [i,spec] of caseSpecs.entries())for(const [j,strategy] of ['no','all','selective'].entries()){
      const uid=run+i*3+j,c={name:spec.name,strategy,user_id:uid,status:'running',checks:{},acknowledged:[]};result.cases.push(c);save();
      try{
        const create=()=>{const body={user_id:uid,request_id:crypto.randomUUID()};return operation(c,'create_session',body,()=>api.create(body));};
        const end=sid=>operation(c,'end_session',{user_id:uid,session_id:sid},()=>api.end(uid,sid));
        const chat=body=>operation(c,'chat',body,()=>api.chat(body));
        const seed=await create(),seedBody={user_id:uid,session_id:seed.session_id,request_id:crypto.randomUUID(),strategy:'no',message:spec.message};
        const seeded=await chat(seedBody);c.seed_response=seeded;
        const memories=(await api.memories(uid,{status:'active'})).memories;c.extracted_memories=memories;
        await end(seed.session_id);const current=await create();
        const body={user_id:uid,session_id:current.session_id,request_id:crypto.randomUUID(),strategy,message:'请按适用的电影口味推荐三部电影，并解释理由。'};
        const start=performance.now(),reply=await chat(body);c.elapsed_ms=Math.round(performance.now()-start);c.response=reply;
        c.checks={seed_completed:seeded.status==='success',...score(spec,strategy,memories,reply)};
        // Explicit completed replay once, with identical ID/body. No retry on error or partial success.
        if(reply.status==='success'){
          const replayStart=performance.now(),replay=await operation(c,'completed_replay',body,()=>api.chat(body));
          c.replay_elapsed_ms=Math.round(performance.now()-replayStart);c.checks.completed_replay=JSON.stringify(replay)===JSON.stringify(reply);
        }else c.checks.completed_replay=null;
        c.status=Object.values(c.checks).every(v=>v===null||v===true)?'passed':'needs_review';await end(current.session_id);
      }catch(error){c.status='blocked';c.error=failure(error);result.status='blocked';save();return result;}
      save();
    }
    result.status=result.cases.every(c=>c.status==='passed')?'passed':'needs_review';save();return result;
  }catch(error){result.status='blocked';result.error=failure(error);save();return result;}
}
module.exports={specs,matchingMemories,score,runEvaluation};
if(require.main===module){
  const origin=process.env.EVAL_ORIGIN||'http://127.0.0.1:8002',output=process.env.EVAL_OUTPUT||path.resolve('local-real/evaluation.json');
  runEvaluation({api:new Backend4({origin,chatTimeout:900000}),output,origin}).then(r=>{
    console.log(JSON.stringify({status:r.status,mode:r.mode,cases:r.cases.length,output}));if(r.status!=='passed')process.exitCode=2;
  }).catch(error=>{console.error(error.message);process.exitCode=2;});
}
