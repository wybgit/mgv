/** Stage projections and commands are separate from transport and artifact viewers. */
export const STAGES=[['requirements','测试需求'],['design','测试设计'],['cases','测试用例'],['execution','模型与执行'],['analysis','用例分析'],['reports','测试报告']];
export const requestId=()=>crypto.randomUUID().replaceAll('-','');
export function navigationTarget(search){
 const query=new URLSearchParams(search);const project=query.get('project_id');
 if(project===null)return null;
 if(!/^[a-f0-9]{32}$/.test(project))throw Error('回执中的泛化任务标识无效');
 const task=query.get('task_id');if(task!==null&&!/^[a-f0-9]{32}$/.test(task))throw Error('回执中的用例标识无效');
 const stage=query.get('stage')??(task?'execution':'cases');
 if(!STAGES.some(([key])=>key===stage))throw Error('回执中的流程阶段无效');
 return {project_id:project,...(task?{task_id:task}:{}),stage};
}
const EDIT_FIELDS={
 revise_design:['objective','scope','constraints','coverage_dimensions','test_points','exclusions','open_questions','recommended_case_count','count_rationale','complete','continuation','no_additional_cases','existing_evidence'],
 revise_case:['title','intent','spec','rule','point_ids','operators','model_spec','preconditions','input_strategy','expected_checks','bug_signals','limitations'],
};
/** Editors contain business data only; identity and provenance stay read-only. */
export function editableContent(action,item){
 const fields=EDIT_FIELDS[action];if(!fields)throw Error('不支持的修订类型');
 return JSON.parse(JSON.stringify(Object.fromEntries(fields.filter(key=>Object.hasOwn(item,key)).map(key=>[key,item[key]]))));
}
export function editPatch(action,value){
 const fields=EDIT_FIELDS[action];
 if(!fields||!value||typeof value!=='object'||Array.isArray(value))throw Error('修订内容必须为业务字段对象');
 const forbidden=Object.keys(value).filter(key=>!fields.includes(key));
 if(forbidden.length)throw Error('以下字段只读或不支持修改：'+forbidden.join('、'));
 return editableContent(action,value);
}
/** A revision is saved only after its durable operation completes, not at 202. */
export async function awaitRevision(admission,{readOperation,wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))}){
 const id=admission.operation_id??admission.id;if(!id)throw Error('保存未返回操作标识，请查看后台操作状态');
 let operation=admission;
 for(let reads=0;['queued','running'].includes(operation.status);reads++){
  if(reads>=120)throw Error('保存仍在后台处理中，请查看操作状态后再继续；输入已保留');
  if(reads)await wait(250);
  operation=await readOperation(id);
 }
 if(operation.status!=='completed')throw Error(operation.error??'保存未完成，请检查修订内容；输入已保留');
 return operation;
}
export const ACTION_LABELS={requirement:'保存需求',design:'生成测试设计',import_design:'接收原生测试设计',cases:'生成测试用例',model:'生成模型',execute:'执行用例',analyze:'分析用例',revise_design:'保存设计修订',revise_case:'保存用例修订'};
export function executableCases(tasks){return (tasks??[]).filter(task=>task.model&&!(task.results??[]).length&&!(task.runs??[]).length&&!['running','queued'].includes(task.status));}
/** A 202 admission is not completion. Keep one operation active at a time. */
export async function executeCasesSequentially(tasks,{submit,readOperation,wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))}){
 const results=[];
 for(const task of tasks){
  let operation=await submit(task);
  const id=operation.operation_id??operation.id;
  if(!id)throw Error('执行请求缺少操作标识，请先核对后台状态。');
  while(['queued','running'].includes(operation.status)){
   await wait(750);
   operation=await readOperation(id);
  }
  results.push({task_id:task.id,operation_id:id,status:operation.status,error:operation.error});
 }
 return results;
}
export function activeOperations(workflow){return (workflow?.operations??[]).filter(o=>['queued','running'].includes(o.status));}
export function operationStage(workflow){const active=activeOperations(workflow).at(-1);if(!active)return null;const running=workflow.tasks?.find(t=>['running','queued'].includes(t.status));if(running)return running.stage==='analysis'?'analysis':'execution';return {requirement:'requirements',design:'design',import_design:'design',cases:'cases',model:'execution',execute:'execution',analyze:'analysis',revise_design:'design',revise_case:'cases'}[active.action]??null;}
export function stageState(workflow,stage){const w=workflow??{};const active=activeOperations(w).at(-1);if(operationStage(w)===stage)return active.status==='queued'?'已排队':'进行中';if(stage==='requirements')return w.requirements?.length?'已保存':'待描述';if(stage==='design')return w.designs?.length?'已生成':'未生成';if(stage==='cases')return w.tasks?.length?`${w.tasks.length}条`:'未生成';if(stage==='execution')return w.tasks?.some(t=>t.model)?'已有模型':'待生成';if(stage==='analysis')return w.tasks?.some(t=>t.analysis)?'已有分析':'未分析';return '快照报告';}
export function nextStep(workflow,project){const w=workflow??{};const active=activeOperations(w).at(-1);if(active)return `${ACTION_LABELS[active.action]??'领域操作'}${active.status==='queued'?'已排队':'进行中'}。${active.action==='analyze'?'本次只读取已有证据，不重新执行 ATC。':'可在生成过程中查看真实输出。'}`;if(project?.report_busy)return '正在生成当前证据快照的测试报告。';const tasks=w.tasks??project?.tasks??[];if(tasks.some(t=>t.model&&!(t.runs??[]).length&&!(t.results??[]).length))return '下一步：在模型与执行中执行已生成模型的用例。';if(tasks.some(t=>!t.model&&!t.error&&!(t.attempts??[]).length))return '下一步：选择待运行用例，先生成并校验模型。';if(tasks.some(t=>(t.results??[]).length&&!t.analysis))return '下一步：在用例分析中分析已有工具结果。';if(tasks.some(t=>t.analysis?.analysis_error||t.analysis?.source==='fallback'))return '下一步：查看分析失败原因，可对同一结果重新分析；不会重跑 ATC。';if(tasks.length)return '下一步：查看测试报告，或追加需求补充覆盖。';if(w.designs?.length)return '下一步：审阅测试设计，再由指定设计生成用例。';if(w.requirements?.length)return '下一步：由已保存需求生成测试设计，或在关联 DSH 对话中设计。';return '下一步：描述并保存验证需求。';}
export function operationView(workflow,esc,json,busy=false){return (workflow?.operations??[]).filter(o=>['queued','running','failed','needs_continuation'].includes(o.status)).slice(-3).map(o=>`<article class="notice"><strong>${esc(ACTION_LABELS[o.action]??o.action)} · ${esc({queued:'已排队',running:'进行中',failed:'失败',needs_continuation:'规划未完成'}[o.status])}</strong>${o.error?`<p>${esc(o.error)}</p>`:''}${o.status==='needs_continuation'?`${o.continued_by?`<p>已由后续操作继续处理，原始未完成片段保留。后续操作：<code>${esc(o.continued_by)}</code></p>`:`<p>当前片段没有作为完整设计或用例执行。${o.error_code==='resource_budget_exceeded'?'当前资源预算不足。请管理员调足预算后继续，系统将复用已保存的完整计划，不重新生成；也可另建需求缩小范围。':'可继续规划剩余测试点，已接收片段保留。'}</p><button data-continue-operation="${esc(o.id)}" ${busy?'disabled':''}>继续规划</button>`}${json(o.continuation??o.partial_output??{},'continuation-'+o.id,'已接收片段与续规划信息')}`:''}</article>`).join('');}
export function designView(design,esc,json,busy=false){if(!design)return '<div class="empty"><h3>尚未形成测试设计</h3><p>先在测试需求中保存目标并生成设计。</p><button data-stage-target="requirements">填写测试需求</button></div>';const d=design.content??design;return `<article class="panel design-sheet"><div class="section-heading"><div><small>设计 v${esc(design.version??'历史')}</small><h3>${esc(d.objective??'历史规划')}</h3></div><button data-edit-design="${esc(design.id)}" ${design.legacy?'disabled':''}>编辑设计</button></div>${design.legacy?'<p class="notice">历史规划，缺结构化设计字段；原记录保持不变；如需继续设计，请在测试需求中保存新修订。</p>':''}<div class="design-columns"><section><h4>验证范围</h4><ul>${(d.scope??[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul><h4>约束条件</h4><ul>${(d.constraints??[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></section><section><h4>覆盖维度</h4><p>${esc((d.coverage_dimensions??[]).join(' / '))}</p><h4>建议用例规模</h4><p>${esc(d.recommended_case_count??'未记录')} 条 · ${esc(d.count_rationale??'历史规划未说明数量依据')}</p></section></div><h4>测试点</h4><div class="point-list">${(d.test_points??[]).map(p=>`<section><strong>${esc(p.intent)}</strong><p>${esc(p.variation)}</p><small>${esc(p.rationale)}</small><p>期望证据：${esc((p.expected_evidence??[]).join('；'))}</p></section>`).join('')||'<p class="muted">历史设计没有结构化测试点。</p>'}</div><details><summary>排除范围与待澄清问题</summary><p>${esc((d.exclusions??[]).join('；')||'未记录排除范围')}</p><p>${esc((d.open_questions??[]).join('；')||'未记录待澄清问题')}</p></details><div class="row"><button class="primary" data-workflow="cases" data-design="${esc(design.id)}" ${busy||design.legacy?'disabled':''}>由此设计生成用例</button><button data-stage-target="cases">查看测试用例</button></div>${json(design,'design-'+design.id,'来源、版本及结构化设计')}</article>`;}
export function caseActions(task,esc,busy=false){if(!task)return '';const hasModel=!!task.model;const executing=['running','queued'].includes(task.status);const done=(task.results??[]).length>0||(task.runs??[]).length>0;const tried=(task.attempts??[]).length>0;const disabled=busy||executing;return `<div class="case-actions"><button data-workflow="model" data-task-id="${esc(task.id)}" ${disabled||hasModel||tried?'disabled':''}>生成本用例模型</button><button class="primary" data-workflow="execute" data-task-id="${esc(task.id)}" ${disabled||!hasModel||done?'disabled':''}>执行本用例</button><button data-workflow="analyze" data-task-id="${esc(task.id)}" ${disabled||(!done&&!tried&&!task.error)?'disabled':''}>${task.analysis?'重新分析结果':'分析本次结果'}</button><button data-edit-case="${esc(task.id)}" ${executing?'disabled':''}>编辑为新版本</button></div><p class="muted">${!hasModel?(tried?'本版本已有生成尝试；请查看错误或编辑为新版本，原始尝试保留。':'先生成并校验模型，再执行工具。'):done?'工具已执行；普通执行不会重复运行。':'已具备模型，可以独立执行。'} 分析只读取既有证据。</p>`;}
export function caseSheet(task,esc,json,busy){
 if(!task)return '<div class="empty">在测试用例步骤选择一条用例。</div>';
 const spec=task.model_spec??{};
 const inputs=Array.isArray(spec.inputs)?spec.inputs:[];
 const format=value=>typeof value==='object'?JSON.stringify(value):String(value??'未记录');
 const inputView=input=>{
  if(!input||typeof input!=='object')return `<p>${esc(input??'未记录')}</p>`;
  const shape=input.shape??input.Shape;
  const range=input.range??input.data_range??input.Data_Range;
  return `<dl class="input-spec"><dt>名称</dt><dd>${esc(input.name??input.Name??'未记录')}</dd><dt>形状</dt><dd>${esc(Array.isArray(shape)?shape.length?shape.join(' × '):'标量':shape??'未记录')}</dd><dt>类型</dt><dd>${esc(input.dtype??input.data_type??input.Data_Type??'未记录')}</dd><dt>数据范围</dt><dd>${esc(Array.isArray(range)?range.join(' 至 '):typeof range==='string'?range:'未指定')}</dd></dl>`;
 };
 return `<article class="panel"><small>用例 v${esc(task.version??1)} · 来源设计 v${esc(task.design_version??'历史')}</small><h3>${esc(task.title)}</h3>${task.superseded?'<p class="notice">此用例已派生新版本。以下模型与结果仅属于当前历史版本。</p>':''}${task.based_on_old_design?'<p class="notice">此用例基于旧设计，历史结果仍有效；新设计需另行生成对应版本。</p>':''}<p>${esc(task.intent??task.purpose)}</p><div class="design-columns"><section><h4>模型结构</h4><p>${esc((task.operators??[]).join(' → ')||'见独立模型规格')}</p><p>${esc(task.spec)}</p><p>标准域 opset ${esc(spec.opset??'历史未记录')}</p></section><section><h4>输入配置</h4>${inputs.length?inputs.map(inputView).join(''):'<p class="muted">历史用例的输入规格见下方记录。</p>'}<h4>输入策略</h4><p>${esc(task.input_strategy??'历史未记录')}</p></section></div><h4>预期检查</h4><ul>${(task.expected_checks??[]).map(check=>`<li>${esc(format(check))}</li>`).join('')||'<li>按当前工具能力检查转换结果，不推断精度。</li>'}</ul>${caseActions(task,esc,busy)}<div class="row"><button data-stage-target="execution">查看模型与执行</button><button data-stage-target="analysis">查看用例分析</button></div>${json(task,'case-spec-'+task.id,'完整规格、来源与历史关联')}</article>`;
}
export function mergeDeltas(state,events){const next={cursor:state.cursor??0,calls:{...(state.calls??{})}};for(const event of events??[]){if(!Number.isInteger(event.seq)||event.seq<=next.cursor)continue;next.cursor=event.seq;if(!event.call_id)continue;const old=next.calls[event.call_id]??{text:'',reasoning:'',role:event.role??'LLM',status:'running'};next.calls[event.call_id]={...old,role:event.role??old.role,status:event.status??(event.type==='call_end'?'completed':old.status),text:old.text+(typeof event.delta==='string'&&!/reasoning/.test(event.type)?event.delta:''),reasoning:old.reasoning+(typeof event.delta==='string'&&/reasoning/.test(event.type)?event.delta:'')};}return next;}
