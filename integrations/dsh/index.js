/** DSH host integration. Domain state and validation remain in the Python service. */
import { defineTool } from '@deepseek-ai/dsh-tools';
import z from '@deepseek-ai/schemastery';
import {mountWorkbench} from './proxy.js';
import {createSessionBridge, DESIGN_SCHEMA, parameterSpec} from './session-bridge.js';

export function campaignSummary(campaign){return {id:campaign.id,title:campaign.title,created_at:campaign.created_at,task_count:campaign.tasks?.length??0};}
export function campaignContext(campaign){return {
 id:campaign.id,title:campaign.title,reference:campaign.reference,
 requirements:(campaign.requirements??[]).map(({id,version,request})=>({id,version,request})),
 designs:(campaign.designs??[]).map(({id,version,requirement_id,objective,test_points,recommended_case_count})=>({id,version,requirement_id,objective,test_points,recommended_case_count})),
 tasks:(campaign.tasks??[]).map(task=>({id:task.id,title:task.title,intent:task.intent,spec:task.spec,status:task.status,design_id:task.design_id,point_ids:task.point_ids,model:task.model,results:(task.results??[]).map(({tool,status,simulation,accuracy})=>({tool,status,simulation,accuracy})),analysis:task.analysis?{source:task.analysis.source,bug_assessment:task.analysis.bug_assessment,summary:task.analysis.summary}:null})),
};}

export const name = 'mgv-model-harness';
export const inject = ['tools', 'webServer', 'connection', 'sessionController', 'workspaceRegistry', 'sessionPersistence'];
export const Config = z.object({ endpoint: z.string().default('http://127.0.0.1:8600'), workspaceRoot:z.string() });

export function apply(ctx, config) {
  const definitions=[];
  async function request(path, method, body, signal) {
    const response = await fetch(new URL(path, config.endpoint), {
      method, signal,
      headers: {'Content-Type': 'application/json'},
      ...(body === undefined ? {} : {body: JSON.stringify(body)}),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(`MGV ${response.status}: ${data.error ?? 'request failed'}`);
    return {data};
  }
  function register(name, description, parameters, execute) {
    const definition=defineTool({name, description, parameters,
      output: {schema: {type: 'object', additionalProperties: true},
        render: (_args, value) => [{type: 'text', text: JSON.stringify(value)}],
        presentationMeta:(args,value)=>({project_id:args.project_id??null,task_id:args.task_id??value.data?.result?.task_id??null,action:args.action??value.data?.action??null,result:value.data??value})},
      execute,
    });definitions.push(definition);ctx.tools.register(definition);
  }
  const bridge=createSessionBridge(ctx,request,config.workspaceRoot);
  mountWorkbench(ctx, config.endpoint, bridge);
  const project = {type: 'string', required: true, description: 'Persistent campaign ID; not the DSH chat ID'};
  const path = id => {
    if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('Invalid campaign ID');
    return `/api/projects/${id}`;
  };
  register('mgv_list_campaigns', '列出模型泛化任务。继续测试时先查找已有主题，避免重复创建。', {},
    async (_args, exec) => {const result=await request('/api/projects', 'GET', undefined, exec.signal);return {data:result.data.map(campaignSummary)};});
  register('mgv_create_campaign', '创建一个可多次补充测试点的泛化验证主题；不会立即生成模型。',
    {title: {type: 'string', required: true}},
    (args, exec) => request('/api/projects', 'POST', {title: args.title}, exec.signal));
  register('mgv_generate_tasks', '结合新需求和已有测试点追加task。一个task一个模型一轮验证；默认自动执行，plan_only=true时仅规划。返回批次句柄后用mgv_get_campaign查询，不表示验证已完成。',
    {project_id: project, request: {type: 'string', required: true, description: '原样保留用户测试目标与约束'},
      rules: {type: 'array', items: {type: 'string', enum: ['baseline', 'shape', 'cascade']}},
      plan_only: {type: 'boolean'}, unchanged: {type: 'boolean'}},
    (args, exec) => request(`${path(args.project_id)}/generate`, 'POST', {request: args.request, rules: args.rules ?? ['baseline'], plan_only: args.plan_only ?? false, unchanged: args.unchanged ?? false}, exec.signal));
  register('mgv_get_campaign', '读取本任务需求、设计点、用例与独立结果的精简事实，不省略用例。需要完整配置/历史证据时显式detail=true。completed仅表示执行收尾；ATC-only精度未验证。',
    {project_id: project,detail:{type:'boolean'}}, async (args, exec) => {const result=await request(path(args.project_id), 'GET', undefined, exec.signal);return {data:args.detail?result.data:campaignContext(result.data)};});
  register('mgv_execute_plan', '执行该泛化任务中尚未执行的计划，不重跑已完成task。',
    {project_id: project}, (args, exec) => request(`${path(args.project_id)}/execute`, 'POST', {}, exec.signal));
  register('mgv_list_artifacts', '列出模型、DSL、输入、逐工具日志与分析证据。文件引用相对于泛化任务根目录。',
    {project_id: project}, (args, exec) => request(`${path(args.project_id)}/files`, 'GET', undefined, exec.signal));
  register('mgv_submit_design','提交完整测试设计并短暂等待本地校验落盘；content为对象或完整JSON文本，禁止占位设计。completed回执含实际design_id/version；queued须继续查看，不能重复提交。仅绑定对话可写入。',
    {project_id:project,requirement_id:{type:'string',required:true},request_id:{type:'string',required:true},dispatch_request_id:{type:'string',description:'原生设计派发prompt中的请求ID；手工会话无此引用时不宣称用了模板'},content:{oneOf:[parameterSpec(DESIGN_SCHEMA),{type:'string',description:'完整设计对象的JSON文本，服务端严格解析并按同一设计契约校验'}],required:true}},
    (args,exec)=>bridge.submitDesign(args,exec));
  register('mgv_workflow_action','对已绑定任务下发明确领域动作；用例一模型一验证，禁止用模型失败掩盖有效图的ATC错误。操作返回后必须查询operation。',
    {project_id:project,action:{type:'string',required:true,enum:['requirement','design','cases','model','execute','analyze']},request_id:{type:'string',required:true},request:{type:'string'},design_id:{type:'string'},task_id:{type:'string'},mode:{type:'string',enum:['auto','design','cases']}},
    (args,exec)=>bridge.workflowAction(args,exec));
  register('mgv_get_operation','读取真实领域操作状态；queued/running不表示完成。',
    {project_id:project,operation_id:{type:'string',required:true}},
    (args,exec)=>{if(!/^[a-f0-9]{32}$/.test(args.operation_id))throw Error('无效操作ID');return request(`${path(args.project_id)}/operations/${args.operation_id}`,'GET',undefined,exec.signal);});
  ctx.provide('mgvDomain',{definitions});
}
