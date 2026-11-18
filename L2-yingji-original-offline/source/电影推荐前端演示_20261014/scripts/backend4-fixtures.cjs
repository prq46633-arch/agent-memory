// Synthetic fixtures from HTTP_API_v1.0_FRONTEND_HANDOFF.md, never live responses.
const stamp='2026-10-28T08:00:00Z';
const session=(user_id=15002,session_id=72,extra={})=>({session_id,user_id,started_at:stamp,last_active_at:stamp,ended_at:null,turn_count:0,...extra});
const memory=(extra={})=>({memory_id:3,user_id:15002,about:'self',layer:'event',type:'movie',value:'fixture movie',movie_id:8,movie_title:'测试影片',movie_year:1995,seen:'no',sentiment:'want',confidence:.7,status:'active',source_text:'批准的合成 fixture',session_id:72,created_at:stamp,updated_at:stamp,last_used_at:null,...extra});
const card=(extra={})=>({movie_id:8,title:'测试影片',year:null,genres:['Comedy'],reason:'Mock 演示推荐理由',used_memory_ids:[],...extra});
const chat=(body,extra={})=>({request_id:body.request_id,session_id:body.session_id,turn_id:1,strategy:body.strategy,status:'success',reply:'Mock 演示回复',recommendations:[card()],used_memory_ids:[],recommendation_status:'saved',usage_feedback_status:body.strategy==='no'?'skipped':'confirmed',write_status:{user_message:'confirmed',candidates:'confirmed',assistant_message:'confirmed',memory_usage:body.strategy==='no'?'not_attempted':'confirmed'},failed_steps:[],...extra});
const history=(extra={})=>({message_id:1,session_id:72,turn_id:1,role:'assistant',text:'Mock 演示回复',created_at:stamp,strategy:'no',snapshot_status:'complete',recommendations:[card()],status:null,recommendation_status:null,usage_feedback_status:null,write_status:null,failed_steps:null,...extra});
const change=(extra={})=>({memory_id:3,op:'expire',reason:'会话结束，短期记忆过期',before:{status:'active'},after:{status:'expired'},...extra});
const log=(extra={})=>({log_id:9,memory_id:3,session_id:null,op:'update',before:{seen:'no'},after:{seen:'yes'},reason:'用户手动修改',created_at:stamp,...extra});
const errorMessage=(status,code)=>code==='not_found'?'接口不存在。':({400:'请求参数不合法。',404:'记录不存在。',405:'请求方法不支持。',409:'当前状态不允许执行此请求。',413:'响应超过持久化上限。',500:'服务暂时无法完成请求。',503:'状态尚未确认，请勿自动重新生成。'})[status];
module.exports={stamp,session,memory,card,chat,history,change,log,errorMessage};
