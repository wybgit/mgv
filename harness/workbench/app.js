import {campaignStats, filterTasks, selectedTask, taskFiles, fileInfo, timeline} from './state.mjs';
import {STAGES,requestId,stageState,designView,caseSheet,caseActions,mergeDeltas,ACTION_LABELS,activeOperations,operationStage,nextStep,operationView,executableCases,executeCasesSequentially,editableContent,editPatch,awaitRevision,navigationTarget} from './workflow-ui.mjs';
/* Real domain workbench. Rendering never interprets artifacts as executable markup. */
const $ = id => document.getElementById(id);
const tabs = ['batches', 'cases', 'resources', 'results'];
const labels = {model_ready:'模型已就绪',needs_continuation:'规划未完成，需继续',planned:'待执行',planning:'任务分析中',queued:'已排队',running:'执行中',completed:'已收尾',valid:'模型有效',invalid:'模型无效',recorded:'已记录',passed:'通过',conversion_passed:'转换通过',conversion_rejected:'转换被拒绝',tool_crash:'工具异常退出',timeout:'执行超时',environment_error:'环境错误',adapter_unsupported:'适配器不支持',invalid_model:'模型无效',execution_error:'执行异常',failed:'失败',not_run:'未执行',not_configured:'未配置',skipped:'已跳过',interrupted:'已中断',cancelled:'已取消',suspected:'疑似软件缺陷',unlikely:'现有证据不支持缺陷',inconclusive:'证据不足'};
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const badge = value => `<span class="badge ${value==='conversion_passed'?'passed':['failed','conversion_rejected','tool_crash'].includes(value)?'failed':value==='passed'?'passed':''}">${esc(labels[value] ?? value ?? '未知')}</span>`;
function readableCall(call) {
  const output=call.output;
  if(!output)return call.status==='running'?'等待模型响应。':'无有效模型输出。';
  if(typeof output==='string')return output.slice(0,1600);
  return output.summary||output.coverage||output.intent||output.conclusion||
    (Array.isArray(output.tasks)?output.tasks.map(t=>t.title||t.intent).join('；'):'已返回结构化输出，可展开查看。');
}
function reportHtml(report) {
  const names={covered:'已有验证证据',unexecuted:'未执行',failed:'存在执行失败',unknown:'证据未知'};
  const taskIds=new Set(report.task_ids??(report.coverage??[]).map(row=>row.task_id));
  const batchIds=new Set(report.batch_ids??(report.requirements??report.coverage??[]).map(row=>row.revision_id??row.batch_id));
  const addedTasks=(project?.tasks??[]).filter(t=>!taskIds.has(t.id)).length;
  const addedBatches=(project?.batches??[]).filter(b=>!batchIds.has(b.id)).length;
  const outdated=addedTasks||addedBatches;
  return `<article><h4>报告 v${esc(report.version)} · ${report.partial?'部分报告':'收尾报告'}</h4><p>${esc(report.created_at)} · ${badge(report.status)}</p>${outdated?`<p class="notice">历史快照：不含后来新增的 ${addedTasks} 个用例 / ${addedBatches} 个批次。需要全量时，点击“生成当前快照报告”。</p>`:''}<p>${esc(report.analysis?.summary??'尚无分析摘要')}</p>${report.analysis?.error?`<p class="error">覆盖分析降级：${esc(report.analysis.error)}</p>`:''}<h5>快照内用例覆盖</h5><ul>${(report.coverage??[]).map(row=>`<li>${esc(row.intent||row.task_id)}：${esc(names[row.status]??row.status)}；证据 ${(row.evidence??[]).length} 项</li>`).join('')}</ul><h5>需求缺口与建议</h5><p>${esc((report.gaps??[]).join('、')||'本快照未记录额外缺口；不代表模型空间完备。')}</p><ul>${(report.recommendations??[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul><p><code>manifest SHA256 ${esc(report.manifest_sha256)}</code></p>${json(report,report.report_id,'报告范围、证据快照与覆盖明细')}</article>`;
}
const stageLabels={generation:'模型生成与意图检查',onnx_check:'ONNX 严格检查',inputs:'输入数据准备',reference:'参考推理',analysis:'末尾日志分析',finished:'执行收尾'};
function stageText(value){return stageLabels[value]??(value?.startsWith('tool:')?'工具执行：'+value.slice(5):value??'尚未开始');}
function renderFlow(p){
  const phase=operationStage(workflow);
  $('flow').innerHTML=STAGES.map(([key,label])=>key===phase?`<strong aria-current="step">${label}（进行中）</strong>`:esc(label)).join(' → ');
  $('requestHeading').textContent=p.batches.length?'追加本批需求':'描述首批需求';
  $('nextStep').textContent=nextStep(workflow,p);
}
function batchState(batch,tasks){
  const own=tasks.filter(t=>t.batch_id===batch.id);
  if(['queued','planning','failed'].includes(batch.status)||!own.length)return badge(batch.status);
  if(own.some(t=>['queued','running'].includes(t.status)))return badge('running');
  if(own.every(t=>t.status!=='planned'))return '<span class="badge">计划已执行收尾</span>';
  return badge('planned');
}
const saved = JSON.parse(localStorage.getItem('mgv-workbench-preferences') || '{}');
let selected = /^[a-f0-9]{32}$/.test(saved.selected) ? saved.selected : null;
let activeTab = tabs.includes(saved.tab) ? saved.tab : 'batches';
let campaigns=[], calls=[], reports=[], allFiles=[];
let view={query:'',filter:'all',batch:'',sort:'failures',taskId:null,detailTab:'overview'};
let focusReturn=null;
let focusCampaign=null;
let loadedCampaign=null;
let project, settings, groups = [], pending = false, refreshing = false;
let workflow=null,currentStage='requirements',streamState={cursor:0,calls:{}},editing=null,editSaving=false;
let connectionLost=false;
let messageKind='notice';
function message(text, error=false, kind='notice') {$('connection').textContent=text;$('connection').classList.toggle('error',error);messageKind=kind;}
function connectionState(connected) {
  if(!connected){connectionLost=true;message('领域服务连接失败。草稿已保留，正在等待恢复。',true,'connection');}
  else if(connectionLost){connectionLost=false;if(messageKind==='connection')message('连接已恢复。后台状态已重新同步。');}
}
function showError(error){if(error.connectionFailure)connectionState(false);else message(error.message,true,'action');}
function transportError(){const error=Error('领域服务连接失败');error.connectionFailure=true;return error;}
function saveDraft() {
  if(!selected)return;
  const draft={version:2,request:$('request').value,mode:$('runMode').value,planOnly:$('planOnly').checked,
    rules:[...$('rules').querySelectorAll('input:checked')].map(input=>input.value),purpose:document.querySelector('[name=purpose]:checked')?.value??'reference',templateOverrides:templateOverrides()};
  localStorage.setItem('mgv-form-'+selected,JSON.stringify(draft));
}
function restoreDraft() {
  let draft={};try{draft=JSON.parse(localStorage.getItem('mgv-form-'+selected)||'{}');}catch{}
  $('request').value=draft.request??localStorage.getItem('mgv-draft-'+selected)??'';
  $('runMode').value=['auto','design','cases'].includes(draft.mode)?draft.mode:draft.planOnly?'cases':'auto';
  $('planOnly').checked=draft.planOnly===true;
  for(const name of ['design','cases','model','analysis'])if($(name+'Prompt'))$(name+'Prompt').value=draft.templateOverrides?.[name]??'';
  $('rules').querySelectorAll('input').forEach(input=>input.checked=Array.isArray(draft.rules)?draft.rules.includes(input.value):true);
  document.querySelectorAll('[name=purpose]').forEach(input=>input.checked=input.value===(draft.purpose==='unchanged'?'unchanged':'reference'));
  $('rules').querySelectorAll('details[data-key]').forEach(details=>{details.open=sessionStorage.getItem(`mgv-open-${selected}-${details.dataset.key}`)==='true';});
  $('upload').value='';buttons();
}
async function api(path, body, method='POST') {
  let response;
  try {response=await fetch(`/mgv/api/${path}`, body === undefined ? {} : {method, headers: body instanceof FormData ? {} : {'Content-Type':'application/json'}, body: body instanceof FormData ? body : JSON.stringify(body)});}
  catch {connectionState(false);throw transportError();}
  if(response.status===502||response.status===503||response.status===504){connectionState(false);throw transportError();}
  connectionState(true);
  let data;try {data=await response.json();}catch {throw Error(`服务返回无效内容（${response.status}）`);}
  if(!response.ok) throw Error(data.error || `请求失败（${response.status}）`);return data;
}
function remember() {localStorage.setItem('mgv-workbench-preferences',JSON.stringify({selected,tab:activeTab}));}
function showTab(tab) {activeTab=tab;for(const name of tabs) $(name).hidden=name!==tab;document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));remember();}
function busy() {return pending || workflow?.operations?.some(o=>['queued','running'].includes(o.status)) || project?.report_busy || project?.batches?.some(b=>['queued','planning','running'].includes(b.status)) || project?.tasks?.some(t=>['queued','running'].includes(t.status));}
function buttons() {$('generate').disabled=!!busy();$('nativeDesign').disabled=!!busy()||!workflow?.requirements?.length;$('execute').disabled=!!busy() || !executableCases(project?.tasks).length;$('generate').textContent=$('runMode').value==='auto'?'生成设计并自动贯通':$('runMode').value==='design'?'生成测试设计':'生成设计与用例';}
async function action(fn) {if(pending)return;pending=true;buttons();try {const result=await fn();await refresh();message(result?.message??'操作已提交，后台执行状态将自动更新。');}catch(e){showError(e);}finally{pending=false;buttons();}}
async function workflowAction(command){return api(`projects/${selected}/workflow/actions`,{request_id:requestId(),...command});}
function templateOverrides(){return Object.fromEntries(['design','cases','model','analysis'].map(name=>[name,$(name+'Prompt')?.value?.trim()??'']).filter(([,value])=>value));}
function showStage(stage){currentStage=STAGES.some(([key])=>key===stage)?stage:'requirements';document.querySelectorAll('[data-stage]').forEach(el=>el.hidden=el.dataset.stage!==currentStage);sessionStorage.setItem('mgv-stage-'+selected,currentStage);renderWorkflow();}
function renderWorkflow(){if(!workflow||!project)return;$('workflowNav').innerHTML=STAGES.map(([key,label],i)=>`<button data-stage-target="${key}" aria-current="${key===currentStage?'step':'false'}"><small>0${i+1}</small><span>${label}</span><em>${esc(stageState(workflow,key))}</em></button>`).join('');const design=workflow.designs?.at(-1);renderPreserved('designContent',designView(design,esc,json,busy()));renderPreserved('requirementsHistory',(workflow.requirements??[]).slice().reverse().map(r=>`<article class="panel"><small>需求修订 v${esc(r.version)}</small><p>${esc(r.request)}</p>${json(r,'requirement-'+r.id,'修订来源')}</article>`).join(''));const task=selectedTask(project.tasks,view.taskId);renderPreserved('caseInspector',caseSheet(task,esc,json,busy()));renderPreserved('executionContent',task?`<div class="panel"><h3>${esc(task.title)}</h3>${caseActions(task,esc,busy())}</div>`:caseSheet(null,esc,json));renderPreserved('analysisContent',task?`<article class="panel"><h3>${esc(task.title)}</h3>${caseActions(task,esc,busy())}${analysisHtml(task)}${json(task.analyses??[],'analyses-'+task.id,'分析版本历史')}</article>`:caseSheet(null,esc,json));$('operationStatus').innerHTML=operationView(workflow,esc,json,busy());}
async function pollStream(){if(!selected)return;const pid=selected;const result=await api(`projects/${pid}/stream?after=${streamState.cursor}`);if(pid!==selected)return;streamState=mergeDeltas(streamState,result.events);$('liveOutput').innerHTML=Object.entries(streamState.calls).map(([id,row])=>`<article><h4>${esc(row.role)} · ${esc(row.status)}</h4><small>worker provider · ${esc(id.slice(0,8))}</small><pre>${esc(row.text)}</pre>${row.reasoning?`<details><summary>API公开摘要</summary><pre>${esc(row.reasoning)}</pre></details>`:''}</article>`).join('');}
async function nativeSession(actionName){const response=await fetch('/mgv/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:selected,action:actionName,request_id:requestId(),requirement_id:workflow?.requirements?.at(-1)?.id})});const value=await response.json();if(!response.ok)throw Error(value.error??'关联对话失败');window.parent.postMessage({type:'mgv:open-session',project_id:selected},location.origin);}
window.addEventListener('message',event=>{if(event.origin===location.origin&&event.source===window.parent&&event.data?.type==='mgv:session-error')showError(Error(event.data.message));});
function renderPreserved(id, html) {
  const root=$(id);const focusKey=document.activeElement?.dataset?.focusKey;const hadFocus=root.contains(document.activeElement);
  const open=new Set([...root.querySelectorAll('details[open]')].map(d=>d.dataset.key));root.innerHTML=html;
  root.querySelectorAll('details').forEach(d=>{if(open.has(d.dataset.key)||sessionStorage.getItem(`mgv-open-${selected}-${d.dataset.key}`)==='true')d.open=true;});
  if(hadFocus&&focusKey)[...root.querySelectorAll('[data-focus-key]')].find(el=>el.dataset.focusKey===focusKey)?.focus({preventScroll:true});
}
function json(value,key,title='原始 JSON') {return `<details data-key="${esc(key)}"><summary data-focus-key="json-${esc(key)}">${title}</summary><pre>${esc(JSON.stringify(value,null,2))}</pre></details>`;}
function download(file) {return `/mgv/api/projects/${selected}/files/${file.split('/').map(encodeURIComponent).join('/')}`;}
function filesHtml(files=[]) {return files.length?`<div class="files">${files.map(file=>{const info=fileInfo(file);const owner=project?.tasks?.find(t=>t.id===info.taskId);return `<div class="file"><div><span class="file-name">${esc(info.basename)}</span><small>${esc(info.type||'文件')} · ${esc(owner?.title??(info.taskId?'用例 '+info.taskId.slice(0,8):'任务级产物'))}</small></div>${/\.(json|log|txt|md|dot|onnx)$/i.test(file)?`<button data-preview="${esc(file)}" data-focus-key="file-${esc(file)}">查看</button>`:''}<a href="${download(file)}" download>下载</a><details data-key="path-${esc(file)}"><summary data-focus-key="path-${esc(file)}">完整路径</summary><code>${esc(file)}</code></details></div>`;}).join('')}</div>`:'<p class="muted">尚未生成产物。</p>';}
function analysisHtml(task) {
  const a=task.analysis;if(!a)return '<p>末尾 LLM 分析尚未执行。</p>';
  const degraded=!!a.analysis_error||a.source==='fallback'||a.source==='deterministic';
  const heading=degraded?'LLM 分析未完成 · 已保留工具事实':'LLM 证据判断';
  const diagnostic=a.analysis_error??a.error;
  return `<h4>${heading} ${badge(a.bug_assessment)}</h4>${degraded?`<p class="notice">当前为程序保底记录，不能视为大模型已经完成分析。可对相同证据重新分析。</p>`:''}${diagnostic?`<p class="error">分析失败原因：${esc(diagnostic)}</p>`:''}<p>${esc(a.summary)}</p>${degraded?'':`<p class="muted">置信度 ${esc(a.confidence??'未知')}（模型自评，非缺陷概率）</p>`}${(a.evidence??[]).map(e=>`<p><button data-preview="${esc(`tasks/${task.id}/${e.file}`)}" data-line="${Number(e.line)||1}" data-focus-key="evidence-${esc(task.id)}-${esc(e.file)}-${Number(e.line)||1}">${esc(e.file)} · 第 ${esc(e.line)} 行</button></p><pre>${esc(e.excerpt)}</pre>`).join('')}<ul>${(a.next_actions??[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul>${json(a,task.id+'analysis','原始分析 JSON')}`;
}
function rememberView(){if(selected)sessionStorage.setItem('mgv-view-'+selected,JSON.stringify(view));}
function restoreView(){let value={};try{value=JSON.parse(sessionStorage.getItem('mgv-view-'+selected)||'{}');}catch{}view={query:'',filter:'all',batch:'',sort:'failures',taskId:null,detailTab:'overview',...value};$('caseSearch').value=view.query;$('caseFilter').value=view.filter;$('caseSort').value=view.sort;}
function renderCampaigns(){const q=$('campaignSearch').value.toLocaleLowerCase();const rows=campaigns.filter(p=>p.title.toLocaleLowerCase().includes(q));$('campaignCount').textContent=campaigns.length;renderPreserved('campaigns',rows.map(p=>`<button data-project="${p.id}" data-focus-key="campaign-${p.id}" class="${p.id===selected?'active':''}">${esc(p.title)}<small>${p.tasks.length} 个用例</small></button>`).join('')||'<p class="muted">没有匹配主题。</p>');}
function renderStats(){const stats=campaignStats(project.tasks);$('metrics').innerHTML=[['总用例',stats.total],['待执行',stats.planned],['运行中',stats.running],['工具失败',stats.toolFailed],['疑似 bug',stats.suspected],['进行中操作',activeOperations(workflow).length]].map(([label,count])=>`<div class="metric" title="工具失败按用例去重，不含未配置/跳过；疑似bug仅来自LLM判断，两者独立"><strong>${count}</strong><span>${label}</span></div>`).join('');}
function renderCases(){
 const tasks=filterTasks(project.tasks,view);if(!view.taskId&&tasks.length){view.taskId=tasks[0].id;rememberView();}
 $('caseCount').textContent=`${tasks.length} / ${project.tasks.length}`;
 const batchNames=new Map(project.batches.map((b,i)=>[b.id,`第 ${i+1} 批`]));
 const html=tasks.length?`<table><thead><tr><th>用例 / 批次</th><th>阶段</th><th>执行状态</th><th>逐工具结果</th><th>LLM 判断</th></tr></thead><tbody>${tasks.map(t=>`<tr class="${t.id===view.taskId?'selected':''}"><td><button class="case-title" data-task="${t.id}" data-focus-key="task-${t.id}" aria-pressed="${t.id===view.taskId}">${esc(t.title)}</button><span class="subtext">${esc(batchNames.get(t.batch_id)??t.batch_id)} · ${esc(t.id.slice(0,8))}</span></td><td>${esc(stageText(t.stage))}</td><td>${badge(t.status)}</td><td>${(t.results??[]).map(r=>`<span class="subtext">${esc(r.tool)} ${badge(r.status)}</span>`).join('')||'<span class="muted">未执行</span>'}</td><td>${t.analysis?badge(t.analysis.bug_assessment):'<span class="muted">尚未分析</span>'}</td></tr>`).join('')}</tbody></table>`:'<div class="empty">没有匹配用例。<button data-clear-filter>清除筛选</button></div>';
 renderPreserved('caseTable',html);
 const hidden=!!selectedTask(project.tasks,view.taskId)&&!tasks.some(t=>t.id===view.taskId);$('selectionNotice').hidden=!hidden;$('selectionNotice').innerHTML=hidden?'当前选中用例被筛选隐藏，详情仍属于该用例。<button data-clear-filter>清除筛选</button>':'';
 renderDetail();
 renderWorkflow();
}
function renderDetail(){
 const task=selectedTask(project.tasks,view.taskId);if(!task){renderPreserved('taskDetail','<div class="empty">选择用例，查看执行事实、资源和日志。</div>');return;}
 const headings=`<div class="detail-heading"><small>用例 ${esc(task.id.slice(0,8))}</small><h3>${esc(task.title)}</h3>${badge(task.status)}</div><nav class="detail-tabs" aria-label="用例详情"><button data-detail="overview" data-focus-key="detail-overview" class="${view.detailTab==='overview'?'active':''}">概览</button><button data-detail="resources" data-focus-key="detail-resources" class="${view.detailTab==='resources'?'active':''}">资源</button><button data-detail="logs" data-focus-key="detail-logs" class="${view.detailTab==='logs'?'active':''}">日志</button></nav>`;
 let content='';
 if(view.detailTab==='resources'||view.detailTab==='logs')content=filesHtml(taskFiles(allFiles,task.id,view.detailTab));
 else {const stages=timeline(task);content=`<section class="detail-section"><h4>验证目的</h4><p>${esc(task.intent)}</p><details data-key="${task.id}-spec"><summary data-focus-key="spec-${task.id}">模型规格与生成尝试</summary><pre>${esc(task.spec)}</pre><pre>${esc(JSON.stringify(task.attempts??[],null,2))}</pre></details>${task.status==='planned'?'<p class="notice">仅有计划，模型未生成、工具未执行。</p>':''}${task.error?`<p class="error">${esc(task.error)}</p>`:''}</section><section class="detail-section"><h4>阶段事实</h4>${stages.length?`<ol class="timeline">${stages.map(stage=>`<li>${esc(stageText(stage.stage))} ${badge(stage.status)}<small>${esc(stage.started_at??'未记录开始时间')} ${stage.finished_at?'→ '+esc(stage.finished_at):''}</small></li>`).join('')}</ol>`:'<p class="muted">尚无已记录阶段，不推断后续结果。</p>'}</section><section class="detail-section"><h4>逐工具结果</h4>${(task.results??[]).map(r=>`<div class="tool-result"><strong>${esc(r.tool)}</strong> ${badge(r.status)}<p>${esc(r.notice||r.error||'')}</p><small>仿真未执行 · 精度 ${esc(labels[r.accuracy??'not_run']??r.accuracy)}</small>${json(r,task.id+'-'+r.tool,'工具原始结果')}</div>`).join('')||'<p class="muted">尚无工具执行结果。</p>'}</section><section class="detail-section">${analysisHtml(task)}</section>`;}
 renderPreserved('taskDetail',headings+content);
}
function syncOptions(id,options){const root=$(id);const old=root.value;const html=options.map(([value,label])=>`<option value="${esc(value)}">${esc(label)}</option>`).join('');if(root.innerHTML!==html)root.innerHTML=html;root.value=options.some(([v])=>v===old)?old:'';}
function renderCalls(){
 const role=$('callRole').value,task=$('callTask').value;
 const rows=calls.filter(c=>(!role||c.role===role)&&(!task||c.task_id===task));
 renderPreserved('calls',rows.map(call=>`<article><h4>${esc(call.role)} ${badge(call.status)}</h4><small>${esc(project.tasks.find(t=>t.id===call.task_id)?.title??'任务级')} · ${esc(call.started_at)} → ${esc(call.finished_at??'等待响应')}</small><p>模型 ${esc(call.model)} · reasoning ${call.reasoning_available?'API 已提供':'API 未提供'}</p>${call.error?`<p class="error">${esc(call.error)}</p>`:''}<p>${esc(readableCall(call))}</p>${call.reasoning_available?`<details data-key="${call.call_id}-reasoning"><summary>API reasoning 摘要</summary><pre>${esc(call.reasoning_summary)}</pre></details>`:''}${json(call,call.call_id,'实际输出与元数据')}</article>`).join('')||'<p class="empty">没有匹配调用。</p>');
}
function renderArchive(){
 renderPreserved('batches',(project.batches??[]).map(b=>`<article>${batchState(b,project.tasks)}<p>${esc(b.request)}</p><p>${esc(b.coverage||b.error||'任务分析进行中')}</p>${json(b,b.id,'设计与配置快照')}</article>`).join('')+filesHtml(groups.find(g=>g.id==='design')?.files));
 renderPreserved('cases',filesHtml(groups.find(g=>g.id==='cases')?.files));renderPreserved('resources',filesHtml(groups.find(g=>g.id==='resources')?.files));renderPreserved('results',filesHtml(groups.find(g=>g.id==='results')?.files));
 renderPreserved('reports','<p>仅评估报告快照内需求与计划，不证明无限空间完备。</p><button id="report" data-focus-key="report" '+(busy()?'disabled':'')+'>生成当前快照报告</button>'+reports.map(reportHtml).join('')+filesHtml(groups.find(g=>g.id==='analysis')?.files));
}
async function refresh() {
 if(refreshing)return;refreshing=true;
 try {campaigns=await api('projects');renderCampaigns();if(!selected)return;const pid=selected;
 const [p,d,c,r,w]=await Promise.all([api(`projects/${pid}`),api(`projects/${pid}/deliverables`),api(`projects/${pid}/calls`),api(`projects/${pid}/reports`),api(`projects/${pid}/workflow`)]);if(pid!==selected)return;
 project={...p,tasks:w.tasks??p.tasks};groups=d.groups??[];calls=c;reports=r;workflow=w;
 if(loadedCampaign!==pid){loadedCampaign=pid;const formOpen=sessionStorage.getItem(`mgv-open-${pid}-generation-panel`);$('generationPanel').open=formOpen===null?!p.tasks.length:formOpen==='true';$('archive').open=sessionStorage.getItem(`mgv-open-${pid}-delivery-archive`)==='true';$('design').querySelectorAll('details[data-key]').forEach(d=>{d.open=sessionStorage.getItem(`mgv-open-${pid}-${d.dataset.key}`)==='true';});}allFiles=[...new Set(groups.flatMap(g=>g.files??[]))];
 $('welcome').hidden=true;$('workspace').hidden=false;$('campaignTitle').textContent=p.title;$('mode').textContent=settings?.mode==='llm'?'真实 LLM 模式 · 追加保留历史与失败现场':'离线演示模式 · 固定用例，不代表任意自然语言生成或真实ATC通过';
 $('reference').textContent=p.reference?`参考模型已保存 · SHA256 ${p.reference.sha256}`:'未上传参考模型';renderFlow(p);renderStats();syncOptions('batchFilter',[['','全部批次'],...p.batches.map((b,i)=>[b.id,`第 ${i+1} 批`])]);$('batchFilter').value=view.batch;
 $('callCount').textContent=c.filter(x=>x.status==='running').length+' 进行中 / '+c.length+' 次调用';syncOptions('callRole',[['','全部角色'],...[...new Set(c.map(x=>x.role))].map(role=>[role,role])]);syncOptions('callTask',[['','全部用例 / 任务级'],...p.tasks.map(t=>[t.id,t.title])]);
 renderCases();renderCalls();renderArchive();buttons();showTab(activeTab);showStage(sessionStorage.getItem('mgv-stage-'+pid)??'requirements');await pollStream();
 }finally{refreshing=false;}
}
async function preview(file,line=1) {
  focusReturn=document.activeElement;focusCampaign=selected;$('previewTitle').textContent=fileInfo(file).basename;$('previewContent').replaceChildren();$('previewInfo').textContent='正在读取任务内产物…';$('search').value='';$('preview').showModal();
  try {
    if(file.endsWith('.onnx')) {const value=await api(`projects/${selected}/view-model`,{file});const frame=document.createElement('iframe');frame.title='本地离线 Netron';frame.src=value.url.startsWith('/api/')?'/mgv'+value.url:value.url;$('previewContent').append(frame);$('previewInfo').textContent='本地离线 Netron，不向外部网站发送模型。';return;}
    const data=await api(`projects/${selected}/preview/${file.split('/').map(encodeURIComponent).join('/')}`);
    $('previewInfo').textContent=`${data.type??data.kind??'文本'} · ${data.truncated?'已截断':'完整预览'}；原文件可下载。`;
    const pre=document.createElement('pre');const content=data.text??data.content??'';
    content.split('\n').forEach((text,index)=>{const row=document.createElement('span');row.className='line';row.dataset.text=text;row.id='line-'+(index+1);row.textContent=`${index+1}  ${text}`;if(index+1===line)row.style.background='light-dark(#fff1ae,#584b20)';pre.append(row);});$('previewContent').append(pre);
    if(file.endsWith('.dot')){const frame=document.createElement('iframe');frame.title='隔离 DOT 图';frame.sandbox='';frame.src=`/mgv/api/projects/${selected}/dot/${file}`;$('previewContent').append(frame);}
    const target=document.getElementById('line-'+line);
    if(target)pre.scrollTop=Math.max(0,target.offsetTop-pre.offsetTop-pre.clientHeight/2);
  } catch(e){$('previewInfo').textContent=e.message+'；可关闭预览后下载原文件。';}
}
document.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;
 if(b.dataset.tab)showTab(b.dataset.tab);
 if(b.dataset.project){saveDraft();selected=b.dataset.project;project=null;workflow=null;streamState={cursor:0,calls:{}};$('workspace').hidden=true;$('welcome').hidden=false;$('welcome').querySelector('h2').textContent='正在加载主题…';remember();restoreDraft();restoreView();refresh().catch(showError);}
 if(b.dataset.task){view.taskId=b.dataset.task;view.detailTab='overview';rememberView();renderCases();}
 if(b.dataset.detail){view.detailTab=b.dataset.detail;rememberView();renderDetail();}
 if(b.hasAttribute('data-clear-filter')){view.query='';view.filter='all';view.batch='';$('caseSearch').value='';$('caseFilter').value='all';$('batchFilter').value='';rememberView();renderCases();}
 if(b.dataset.preview)preview(b.dataset.preview,Number(b.dataset.line)||1);
 if(b.id==='report')action(()=>api(`projects/${selected}/reports`,{}));
 if(b.dataset.stageTarget)showStage(b.dataset.stageTarget);
 if(b.dataset.continueOperation)action(()=>workflowAction({action:'continue',operation_id:b.dataset.continueOperation}));
 if(b.dataset.workflow)action(()=>workflowAction({action:b.dataset.workflow,design_id:b.dataset.design,task_id:b.dataset.taskId}));
 if(b.dataset.editDesign||b.dataset.editCase){const isDesign=!!b.dataset.editDesign;const item=isDesign?workflow.designs.find(d=>d.id===b.dataset.editDesign):project.tasks.find(t=>t.id===b.dataset.editCase);editing={action:isDesign?'revise_design':'revise_case',design_id:isDesign?item.id:undefined,task_id:isDesign?undefined:item.id,base_version:item.version??1};const content=editableContent(editing.action,isDesign?(item.content??item):item);$('editTitle').textContent=isDesign?'修订测试设计':'修订测试用例';$('editJson').value=JSON.stringify(content,null,2);$('editError').textContent='';$('editDialog').showModal();}
});
$('create').onclick=()=>action(async()=>{const title=$('title').value.trim();if(!title)throw Error('请填写主题名称');const p=await api('projects',{title});selected=p.id;streamState={cursor:0,calls:{}};currentStage='requirements';$('title').value='';restoreDraft();remember();restoreView();$('generationPanel').open=true;});
$('request').oninput=saveDraft;
$('planOnly').onchange=()=>{saveDraft();buttons();};
$('runMode').onchange=()=>{saveDraft();buttons();};
$('rules').onchange=saveDraft;
for(const name of ['design','cases','model','analysis'])$(name+'Prompt').oninput=saveDraft;
document.querySelectorAll('[name=purpose]').forEach(input=>input.onchange=saveDraft);
$('generate').onclick=()=>action(async()=>{const text=$('request').value.trim();if(!text)throw Error('请填写验证需求。');const rules=[...$('rules').querySelectorAll('input:checked')].map(x=>x.value);const unchanged=document.querySelector('[name=purpose]:checked').value==='unchanged';if(unchanged&&!project.reference)throw Error('原样验证需要先上传 ONNX。');await workflowAction({action:'design',request:text,rules,mode:$('runMode').value,unchanged,template_overrides:templateOverrides()});showStage('design');});
$('saveRequirement').onclick=()=>action(async()=>{const request=$('request').value.trim();if(!request)throw Error('请填写验证需求。');await workflowAction({action:'requirement',request,template_overrides:templateOverrides(),rules:[...$('rules').querySelectorAll('input:checked')].map(x=>x.value)});});
$('execute').onclick=()=>action(async()=>{
 const pid=selected;
 const tasks=executableCases(project.tasks);
 const results=await executeCasesSequentially(tasks,{
  submit:task=>api(`projects/${pid}/workflow/actions`,{request_id:requestId(),action:'execute',task_id:task.id}),
  readOperation:id=>api(`projects/${pid}/operations/${id}`),
 });
 const failed=results.filter(result=>result.status!=='completed');
 if(failed.length)throw Error(`已处理 ${results.length} 条用例，其中 ${failed.length} 条操作未完成，请查看各用例及操作记录。`);
 return {message:`已完成 ${results.length} 条用例的工具执行，请查看独立结果；分析可另行下发。`};
});
$('nativeOpen').onclick=()=>action(()=>nativeSession('open'));
$('nativeDesign').onclick=()=>action(()=>nativeSession('design'));
$('cancelEdit').onclick=()=>$('editDialog').close();
$('editForm').onsubmit=async event=>{event.preventDefault();if(editSaving)return;const submit=$('editForm').querySelector('[type=submit]');try{const patch=editPatch(editing.action,JSON.parse($('editJson').value));const pid=selected;editSaving=true;submit.disabled=true;$('cancelEdit').disabled=true;$('editError').textContent='正在保存新版本…';const admitted=await workflowAction({...editing,patch});await awaitRevision(admitted,{readOperation:id=>api(`projects/${pid}/operations/${id}`)});$('editDialog').close();await refresh();}catch(error){$('editError').textContent=error.message;}finally{editSaving=false;submit.disabled=false;$('cancelEdit').disabled=false;}};
$('editDialog').addEventListener('cancel',event=>{if(editSaving)event.preventDefault();});
$('upload').onchange=()=>action(async()=>{const file=$('upload').files[0];if(!file)return;const form=new FormData();form.append('file',file);await api(`projects/${selected}/reference`,form);});
$('search').oninput=()=>{const q=$('search').value.toLocaleLowerCase();$('previewContent').querySelectorAll('.line').forEach(row=>{row.hidden=!!q&&!row.dataset.text.toLocaleLowerCase().includes(q);});};
document.addEventListener('keydown',event=>{if(event.key==='Escape')document.querySelectorAll('.help[open]').forEach(d=>d.open=false);});
document.addEventListener('toggle',event=>{const d=event.target;if(d.tagName==='DETAILS'&&d.dataset.key)sessionStorage.setItem(`mgv-open-${selected}-${d.dataset.key}`,String(d.open));},true);
async function initialize(){
 const target=navigationTarget(location.search);const navigationId=new URLSearchParams(location.search).get('navigation_id');if(target)selected=target.project_id;
 settings=await api('settings');const rules=await api('rules');
 $('rules').insertAdjacentHTML('beforeend',rules.map(r=>`<div class="rule-option"><label><input type="checkbox" value="${esc(r.id)}" checked>${esc(r.title)}</label><details class="help" data-key="rule-help-${esc(r.id)}"><summary>${esc(r.title)}规则说明</summary><p>${esc(r.hint)}</p></details></div>`).join(''));
 restoreDraft();restoreView();await refresh();
 if(target){
  if(!project||project.id!==target.project_id)throw Error('回执对应的泛化任务未能加载');
  if(target.task_id){
   if(!project.tasks.some(task=>task.id===target.task_id))throw Error('回执用例不属于此泛化任务');
   view.taskId=target.task_id;view.detailTab='overview';rememberView();renderCases();
  }
  remember();showStage(target.stage);
  history.replaceState(null,'',location.pathname);
  if(window.parent!==window&&/^[A-Za-z0-9_-]{8,80}$/.test(navigationId??''))window.parent.postMessage({type:'mgv:navigation-applied',navigation_id:navigationId},location.origin);
 }
 message('已连接本地领域服务。模型与工具参数复用当前服务配置，宿主模型设置保持原生入口。');
}
initialize().catch(e=>showError(e));setInterval(()=>{if(!document.hidden)refresh().catch(e=>showError(e));},3500);
setInterval(()=>{if(!document.hidden&&selected&&$('llmDrawer').open)pollStream().catch(e=>showError(e));},750);

$('campaignSearch').oninput=renderCampaigns;
$('toggleSidebar').onclick=()=>{const collapsed=document.body.classList.toggle('sidebar-collapsed');$('toggleSidebar').setAttribute('aria-expanded',String(!collapsed));localStorage.setItem('mgv-sidebar-collapsed',String(collapsed));};
if(localStorage.getItem('mgv-sidebar-collapsed')==='true'){document.body.classList.add('sidebar-collapsed');$('toggleSidebar').setAttribute('aria-expanded','false');}
for(const [id,key] of [['caseSearch','query'],['caseFilter','filter'],['batchFilter','batch'],['caseSort','sort']])$(id).addEventListener(id==='caseSearch'?'input':'change',()=>{view[key]=$(id).value;rememberView();renderCases();});
$('openCalls').onclick=()=>{focusReturn=document.activeElement;focusCampaign=selected;$('llmDrawer').showModal();};$('closeCalls').onclick=()=>$('llmDrawer').close();
$('callRole').onchange=renderCalls;$('callTask').onchange=renderCalls;
$('expandPreview').onclick=()=>{const full=$('preview').classList.toggle('expanded');$('expandPreview').textContent=full?'恢复大小':'放大预览';};
for(const id of ['preview','llmDrawer'])$(id).addEventListener('close',()=>restoreFocus());

function restoreFocus(){
 // A polling render can replace the trigger while its dialog is open.
 // Never resolve a previous campaign's trigger against the new campaign.
 if(focusCampaign!==selected){$('generate').focus({preventScroll:true});return;}
 if(focusReturn?.isConnected){focusReturn.focus({preventScroll:true});return;}
 const key=focusReturn?.dataset?.focusKey;const target=key?[...document.querySelectorAll('[data-focus-key]')].find(el=>el.dataset.focusKey===key):null;
 (target??$('openCalls')).focus({preventScroll:true});
}
