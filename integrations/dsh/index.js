/** DSH host integration. Domain state and validation remain in the Python service. */
import { defineTool } from '@deepseek-ai/dsh-tools';
import z from '@deepseek-ai/schemastery';
import {mountWorkbench} from './proxy.js';

export const name = 'mgv-model-harness';
export const inject = ['tools', 'webServer', 'connection'];
export const Config = z.object({ endpoint: z.string().default('http://127.0.0.1:8600') });

export function apply(ctx, config) {
  mountWorkbench(ctx, config.endpoint);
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
    ctx.tools.register(defineTool({name, description, parameters,
      output: {schema: {type: 'object', additionalProperties: true},
        render: (_args, value) => [{type: 'text', text: JSON.stringify(value, null, 2)}]},
      execute,
    }));
  }
  const project = {type: 'string', required: true, description: 'Persistent campaign ID; not the DSH chat ID'};
  const path = id => {
    if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('Invalid campaign ID');
    return `/api/projects/${id}`;
  };
  register('mgv_list_campaigns', '列出模型泛化任务。继续测试时先查找已有主题，避免重复创建。', {},
    (_args, exec) => request('/api/projects', 'GET', undefined, exec.signal));
  register('mgv_create_campaign', '创建一个可多次补充测试点的泛化验证主题；不会立即生成模型。',
    {title: {type: 'string', required: true}},
    (args, exec) => request('/api/projects', 'POST', {title: args.title}, exec.signal));
  register('mgv_generate_tasks', '结合新需求和已有测试点追加task。一个task一个模型一轮验证；默认自动执行，plan_only=true时仅规划。返回批次句柄后用mgv_get_campaign查询，不表示验证已完成。',
    {project_id: project, request: {type: 'string', required: true, description: '原样保留用户测试目标与约束'},
      limit: {type: 'integer', description: '本批task数量上限，1..50，默认3'},
      rules: {type: 'array', items: {type: 'string', enum: ['baseline', 'shape', 'cascade']}},
      plan_only: {type: 'boolean'}, unchanged: {type: 'boolean'}},
    (args, exec) => request(`${path(args.project_id)}/generate`, 'POST', {request: args.request, limit: args.limit ?? 3, rules: args.rules ?? ['baseline'], plan_only: args.plan_only ?? false, unchanged: args.unchanged ?? false}, exec.signal));
  register('mgv_get_campaign', '读取task计划、独立工具结果与末尾bug分析。completed仅表示执行收尾；ATC-only精度未验证。',
    {project_id: project}, (args, exec) => request(path(args.project_id), 'GET', undefined, exec.signal));
  register('mgv_execute_plan', '执行该泛化任务中尚未执行的计划，不重跑已完成task。',
    {project_id: project}, (args, exec) => request(`${path(args.project_id)}/execute`, 'POST', {}, exec.signal));
  register('mgv_list_artifacts', '列出模型、DSL、输入、逐工具日志与分析证据。文件引用相对于泛化任务根目录。',
    {project_id: project}, (args, exec) => request(`${path(args.project_id)}/files`, 'GET', undefined, exec.signal));
}
