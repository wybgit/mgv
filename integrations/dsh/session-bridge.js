/** Host-owned native Session binding. Never trust a browser-supplied Session identity. */
import {mkdir,readFile,writeFile,rename} from 'node:fs/promises';
import {join} from 'node:path';
import {homedir} from 'node:os';
import {createHash} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {nativeDesignPrompt} from './native-template.js';
export function designContent(value){
 if(typeof value==='string'){
  if(value.length>65536)throw Error('设计JSON文本过长');
  try{value=JSON.parse(value);}catch{throw Error('设计content不是完整JSON对象；请修正JSON后使用新请求ID重交，不要提交占位设计。');}
 }
 if(!value||typeof value!=='object'||Array.isArray(value))throw Error('设计content必须为对象或其完整JSON文本');
 return value;
}
export const DESIGN_SCHEMA={
 type:'object',additionalProperties:false,
 required:['objective','scope','constraints','coverage_dimensions','test_points','exclusions','open_questions','recommended_case_count','count_rationale','complete','continuation'],
 properties:{
  objective:{type:'string'},scope:{type:'array',items:{type:'string'}},constraints:{type:'array',items:{type:'string'}},coverage_dimensions:{type:'array',items:{type:'string'}},
  test_points:{type:'array',items:{type:'object',additionalProperties:false,required:['point_id','intent','variation','rationale','expected_evidence'],properties:{point_id:{type:'string'},intent:{type:'string'},variation:{type:'string'},rationale:{type:'string'},expected_evidence:{type:'array',items:{type:'string'}}}}},
  exclusions:{type:'array',items:{type:'string'}},open_questions:{type:'array',items:{type:'string'}},recommended_case_count:{type:'integer',minimum:0},count_rationale:{type:'string'},complete:{type:'boolean'},continuation:{type:['string','null']},no_additional_cases:{type:'boolean'},existing_evidence:{type:'array',items:{type:'string'}}
 }
};
/** DSH's parameter DSL uses per-property required:true, not JSON Schema required arrays. */
export function parameterSpec(schema) {
 if(Array.isArray(schema.type))return {oneOf:schema.type.map(type=>parameterSpec({...schema,type}))};
 const result={type:schema.type};
 if(schema.type==='object'){result.additionalProperties=schema.additionalProperties??false;result.properties=Object.fromEntries(Object.entries(schema.properties??{}).map(([key,value])=>[key,{...parameterSpec(value),...(schema.required?.includes(key)?{required:true}:{})}]));}
 if(schema.type==='array'&&schema.items)result.items=parameterSpec(schema.items);
 return result;
}
export function createSessionBridge(ctx, request, root=join(homedir(),'.local/share/mgv/dsh-workspaces')) {
 const locks=new Map();
 const valid=id=>typeof id==='string'&&/^[a-f0-9]{32}$/.test(id);
 const location=pid=>join(root,pid);
 async function read(pid){try{return JSON.parse(await readFile(join(location(pid),'binding.json'),'utf8'));}catch(e){if(e.code==='ENOENT')return null;throw e;}}
 async function save(pid,value){const file=join(location(pid),'binding.json');await mkdir(location(pid),{recursive:true});await writeFile(file+'.tmp',JSON.stringify(value,null,2),{mode:0o600});await rename(file+'.tmp',file);}
 async function existing(pid){const binding=await read(pid);if(!binding)return null;const workspace=ctx.workspaceRegistry.get(binding.workspace_id);if(!workspace||!workspace.sessionIds.includes(binding.session_id)||ctx.workspaceRegistry.archivedSessionIds.includes(binding.session_id)||!await ctx.sessionPersistence.stat(binding.session_id))throw Error('关联对话不存在或已归档；原领域产物保留，请恢复对话后重试。');return binding;}
 async function serialized(pid,work){if(!valid(pid))throw Error('无效泛化任务ID');const previous=locks.get(pid)??Promise.resolve();const next=previous.catch(()=>{}).then(work);locks.set(pid,next);try{return await next;}finally{if(locks.get(pid)===next)locks.delete(pid);}}
 async function ensure(pid){return serialized(pid,async()=>{const {data:campaign}=await request(`/api/projects/${pid}`,'GET');let binding=await existing(pid);if(!binding){await mkdir(location(pid),{recursive:true});const workspace=await ctx.workspaceRegistry.create(location(pid),campaign.title);const result=await ctx.sessionController.create({workspaceId:workspace.id,agentPreset:'mgv-verification'});binding={workspace_id:workspace.id,session_id:result.sessionId,created_at:new Date().toISOString(),dispatches:{}};await save(pid,binding);}await request(`/api/projects/${pid}/bindings`,'POST',{workspace_id:binding.workspace_id,session_id:binding.session_id});return binding;});}
 async function dispatch(body,signal){
  if(!body||typeof body!=='object'||Array.isArray(body))throw Error('对话请求必须为对象');
  const pid=body.project_id;
  if(!valid(pid))throw Error('无效泛化任务ID');
  if(!['open','design','discuss'].includes(body.action))throw Error('不支持的对话动作');
  if(body.action==='open')return ensure(pid);
  if(typeof body.request_id!=='string'||!/^[a-zA-Z0-9_-]{8,100}$/.test(body.request_id))throw Error('缺少幂等请求ID');
  if(body.requirement_id!==undefined&&(typeof body.requirement_id!=='string'||!body.requirement_id||body.requirement_id.length>100))throw Error('无效需求修订ID');
  if(body.message!==undefined&&(typeof body.message!=='string'||body.message.length>12000))throw Error('对话补充信息必须为不超过12000字符的文本');
  const fingerprint=createHash('sha256').update(JSON.stringify({project_id:pid,action:body.action,requirement_id:body.requirement_id??null,message:body.message??null})).digest('hex');
  await ensure(pid);
  return serialized(pid,async()=>{
   const state=await existing(pid);
   const previous=state.dispatches[body.request_id];
   if(previous){
    // Old dispatches did not retain their payload. Replaying them is ambiguous;
    // never silently treat a different command as the original submission.
    if(!previous.fingerprint)throw Error('旧下发记录缺少正文校验信息；请先查看原对话，确认后使用新的请求ID。');
    if(previous.fingerprint!==fingerprint)throw Error('同一请求ID对应不同正文，请使用新的请求ID。');
    return {...state,dispatch:previous};
   }
   const {data:workflow}=await request(`/api/projects/${pid}/workflow`,'GET');
   const requirement=body.requirement_id===undefined?workflow.requirements.at(-1):workflow.requirements.find(r=>r.id===body.requirement_id);
   if(body.requirement_id!==undefined&&!requirement)throw Error('指定需求修订不存在；未切换到其他需求。');
   if(body.action==='design'&&!requirement)throw Error('请先保存测试需求，再下发原生设计。');
   if(body.action==='design'&&requirement.legacy)throw Error('历史需求请先保存为新的需求修订，再下发原生设计。');
   const nativePrompt=body.action==='design'?nativeDesignPrompt({campaignId:pid,requirement,dispatchRequestId:body.request_id,schema:DESIGN_SCHEMA}):null;
   const text=nativePrompt?.text??`[泛化工作台协作]\n泛化任务ID=${pid}\n请用mgv_get_campaign或领域工具读取真实事实，再协助解释需求、用例和结果。不得把聊天当唯一数据源，不执行shell，不修改既有失败模型。${body.message??''}`;
   const value={requestId:body.request_id,sessionId:state.session_id,mode:'queue',content:[{type:'text',text}],clientTimeZone:'Asia/Shanghai'};
   // Persist the immutable command identity before admission. An uncertain
   // request may be looked up, but must not be automatically submitted again.
   const identity={fingerprint,action:body.action,requirement_id:requirement?.id??null,...(nativePrompt?{template:nativePrompt.template,prompt_sha256:nativePrompt.prompt_sha256}:{})};
   state.dispatches[body.request_id]={...identity,status:'submitting'};
   await save(pid,state);
   try{
    const result=await ctx.sessionController.prompt(value,signal);
    state.dispatches[body.request_id]={...result,...identity,status:'accepted'};
    await save(pid,state);
    return {...state,dispatch:state.dispatches[body.request_id]};
   }catch(error){
    state.dispatches[body.request_id]={...identity,status:'unknown',error:'会话下发未确认；请查看对话，勿重复提交。'};
    await save(pid,state);
    throw error;
   }
  });
 }
 async function submitDesign(args,exec){
  if(!valid(args.project_id))throw Error('无效任务ID');
  const state=await existing(args.project_id);
  if(!state||exec.agent?.id!==state.session_id)throw Error('设计只能由此任务已绑定的原生对话提交');
  // Manual/legacy conversation submissions are permitted, but cannot acquire
  // template provenance by merely sharing a requirement with an old dispatch.
  let provenance={template_tracking:'untracked'};
  if(args.dispatch_request_id!==undefined){
   if(typeof args.dispatch_request_id!=='string'||!/^[a-zA-Z0-9_-]{8,100}$/.test(args.dispatch_request_id))throw Error('无效模板派发请求引用');
   const dispatch=state.dispatches[args.dispatch_request_id];
   if(!dispatch||dispatch.status!=='accepted'||dispatch.action!=='design'||dispatch.requirement_id!==args.requirement_id||!dispatch.template||!dispatch.prompt_sha256)throw Error('模板派发引用不存在、不匹配或缺少溯源；请使用实际设计派发请求。');
   provenance={template_tracking:'dispatch_reference',dispatch_request_id:args.dispatch_request_id,template:dispatch.template,prompt_sha256:dispatch.prompt_sha256};
  }
  const admitted=await request(`/api/projects/${args.project_id}/workflow/actions`,'POST',{action:'import_design',request_id:args.request_id,requirement_id:args.requirement_id,content:designContent(args.content),source:{workspace_id:state.workspace_id,session_id:state.session_id,request_id:args.request_id,...provenance}},exec.signal);
  const id=admitted.data.operation_id??admitted.data.id;
  if(!id)return admitted;
  // Validation is local, not another model invocation. Return the actual
  // durable terminal receipt when ready, otherwise preserve queued admission.
  let current=admitted;
  for(let attempt=0;attempt<20&&['queued','running'].includes(current.data.status);attempt++){
   if(attempt)await delay(100,undefined,{signal:exec.signal});
   current=await request(`/api/projects/${args.project_id}/operations/${id}`,'GET',undefined,exec.signal);
  }
  return current;
 }
 async function workflowAction(args,exec){if(!valid(args.project_id))throw Error('无效任务ID');const state=await existing(args.project_id);if(!state||exec.agent?.id!==state.session_id)throw Error('只能操作当前已绑定的泛化任务');return request(`/api/projects/${args.project_id}/workflow/actions`,'POST',args,exec.signal);}
 return {ensure,dispatch,submitDesign,workflowAction};
}
