import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {mergeDeltas,caseActions,caseSheet,designView,stageState,nextStep,operationView,activeOperations,executableCases,executeCasesSequentially,editableContent,editPatch,awaitRevision} from '../harness/workbench/workflow-ui.mjs';
// Use a persisted record, including immutable metadata, as the editor input.
const persistedDesign={id:'design-1',version:1,batch_id:'batch-1',requirement_id:'req-1',created_at:'time',source:{provider:'worker'},supersedes:null,objective:'original',scope:['Conv'],constraints:[],coverage_dimensions:[],test_points:[{point_id:'p1'}],exclusions:[],open_questions:[],recommended_case_count:1,count_rationale:'one point',complete:true,continuation:null};
const designEditor=editableContent('revise_design',persistedDesign);
assert.deepEqual(Object.keys(designEditor),['objective','scope','constraints','coverage_dimensions','test_points','exclusions','open_questions','recommended_case_count','count_rationale','complete','continuation']);
designEditor.objective='revised';designEditor.test_points[0].point_id='p2';
assert.equal(persistedDesign.objective,'original');assert.equal(persistedDesign.test_points[0].point_id,'p1','editing cannot mutate the persisted projection');
assert.deepEqual(editPatch('revise_design',designEditor),designEditor);
assert.throws(()=>editPatch('revise_design',{...designEditor,id:'replacement'}),/只读/);
const persistedCase={id:'case-1',version:1,batch_id:'b',design_id:'d',created_at:'time',status:'completed',model:'model.onnx',results:[{}],attempts:[{}],runs:[{}],analyses:[{}],fingerprint:'hash',title:'Conv',intent:'conversion',spec:'Conv spec',rule:'baseline',point_ids:['p1'],operators:['Conv'],model_spec:{opset:13,nodes:[{}]},preconditions:[],input_strategy:'random',expected_checks:['conversion'],bug_signals:[],limitations:[]};
const caseEditor=editableContent('revise_case',persistedCase);
assert.deepEqual(Object.keys(caseEditor),['title','intent','spec','rule','point_ids','operators','model_spec','preconditions','input_strategy','expected_checks','bug_signals','limitations']);
caseEditor.title='Conv revision';assert.equal(persistedCase.title,'Conv');assert.deepEqual(editPatch('revise_case',caseEditor),caseEditor);
assert.throws(()=>editPatch('revise_case',{...caseEditor,model:'replacement.onnx'}),/只读/);
for(const invalid of [null,[],true,'text'])assert.throws(()=>editPatch('revise_case',invalid),/业务字段对象/);
const appSource=readFileSync(new URL('../harness/workbench/app.js',import.meta.url),'utf8');
const actualSubmit=appSource.slice(appSource.indexOf("$('editForm').onsubmit="),appSource.indexOf("$('editDialog').addEventListener('cancel'"));
for(const [action,content] of [['revise_design',designEditor],['revise_case',caseEditor]]){
 for(const succeeds of [true,false]){
  let resolveTerminal;const terminal=new Promise(resolve=>{resolveTerminal=resolve;});let reads=0,closed=0,refreshed=0,posted;
  const submit={disabled:false};const nodes={editForm:{querySelector:()=>submit},editJson:{value:JSON.stringify(content)},editError:{textContent:''},cancelEdit:{disabled:false},editDialog:{close:()=>closed++}};
  const initialText=nodes.editJson.value;
  const context={$:id=>nodes[id],editing:{action,base_version:1},selected:'campaign',editSaving:false,editPatch,awaitRevision,
   workflowAction:async command=>{posted=command;return {operation_id:'op',status:'queued'};},
   api:async()=>{reads++;return terminal;},refresh:async()=>refreshed++};
  vm.runInNewContext(actualSubmit,context);
  const saving=nodes.editForm.onsubmit({preventDefault(){}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(reads,1,nodes.editError.textContent);assert.equal(closed,0,'202 must not close the editor');assert.equal(submit.disabled,true);assert.equal(nodes.cancelEdit.disabled,true);
  resolveTerminal(succeeds?{id:'op',status:'completed'}:{id:'op',status:'failed',error:'server rejected revision'});
  await saving;
  assert.deepEqual(posted.patch,content);assert.equal(nodes.editJson.value,initialText);
  assert.equal(closed,succeeds?1:0);assert.equal(refreshed,succeeds?1:0);assert.equal(submit.disabled,false);assert.equal(nodes.cancelEdit.disabled,false);
  if(!succeeds)assert.equal(nodes.editError.textContent,'server rejected revision','failure stays visible with the user input');
 }
}
const first=mergeDeltas({cursor:0,calls:{}},[{seq:1,type:'call_started',call_id:'one',role:'Designer'},{seq:2,type:'output_delta',call_id:'one',delta:'{"a":'},{seq:3,type:'output_delta',call_id:'one',delta:'1}'}]);
assert.equal(first.calls.one.text,'{"a":1}');
const replay=mergeDeltas(first,[{seq:2,type:'output_delta',call_id:'one',delta:'duplicate'},{seq:4,type:'call_finished',call_id:'one',status:'completed'}]);
assert.equal(replay.calls.one.text,'{"a":1}');assert.equal(replay.calls.one.status,'completed');assert.equal(replay.cursor,4);
const empty=caseActions({id:'id',status:'planned',results:[]},String);assert.match(empty,/data-workflow="execute"[^>]*disabled/);
const ready=caseActions({id:'id',status:'model_ready',model:'m',results:[]},String);assert.doesNotMatch(ready,/data-workflow="execute"[^>]*disabled/);
assert.match(caseActions({id:'id',status:'completed',model:'m',results:[{}]},String),/data-workflow="execute"[^>]*disabled/);
assert.equal(stageState({designs:[]},'design'),'未生成');
assert.match(designView({id:'d',version:2,objective:'test',recommended_case_count:0,count_rationale:'already covered'},String,()=>''),/0 条/);
const analysis={tasks:[{id:'a',status:'completed',results:[{}]}],operations:[{action:'analyze',status:'running'}]};
assert.equal(stageState(analysis,'analysis'),'进行中');assert.equal(activeOperations(analysis).length,1);
assert.match(nextStep(analysis),/只读取已有证据/);assert.doesNotMatch(nextStep({tasks:[{status:'planned'}]}),/执行全部/);
assert.match(nextStep({tasks:[{status:'model_ready',model:'m'}]}),/执行已生成模型/);
const incomplete=operationView({operations:[{id:'op',action:'cases',status:'needs_continuation',error_code:'resource_budget_exceeded'}]},String,()=>'',false);
assert.match(incomplete,/规划未完成/);assert.match(incomplete,/管理员/);assert.match(incomplete,/data-continue-operation="op"/);
assert.match(incomplete,/复用已保存的完整计划，不重新生成/);
const continued=operationView({operations:[{id:'old',action:'cases',status:'needs_continuation',continued_by:'child'}]},String,()=>'',false);
assert.match(continued,/已由后续操作继续/);assert.doesNotMatch(continued,/data-continue-operation/);
const sheet=caseSheet({id:'case',status:'planned',model_spec:{inputs:[{name:'X',shape:[1,3],dtype:'float32',range:[-1,1]}]}},String,()=>'',false);
assert.match(sheet,/<dt>名称<\/dt><dd>X/);assert.match(sheet,/1 × 3/);assert.doesNotMatch(sheet,/\{"name"/);
assert.match(designView({id:'d'},String,()=>'',true),/data-workflow="cases"[^>]*disabled/);
assert.match(designView({id:'legacy',legacy:true},String,()=>''),/data-workflow="cases"[^>]*disabled/);
const exhausted=caseActions({id:'bad',attempts:[{status:'invalid'}],status:'invalid_model'},String);
assert.match(exhausted,/data-workflow="model"[^>]*disabled/);assert.doesNotMatch(exhausted,/data-workflow="analyze"[^>]*disabled/);
assert.match(caseActions({id:'ran',model:'m',runs:[{}]},String),/data-workflow="execute"[^>]*disabled/);
const tasks=executableCases([{id:'a',model:'a',status:'model_ready'},{id:'b',model:'b',status:'model_ready'},{id:'ran',model:'m',runs:[{}]},{id:'busy',model:'m',status:'running'}]);
assert.deepEqual(tasks.map(task=>task.id),['a','b']);
const trace=[];let active=null;
const batch=await executeCasesSequentially(tasks,{
 submit:async task=>{assert.equal(active,null,'second request must await the first terminal state');trace.push('submit:'+task.id);active=task.id;return {operation_id:task.id,status:'queued'};},
 readOperation:async id=>{trace.push('read:'+id);const status=trace.filter(item=>item==='read:'+id).length===1?'running':id==='a'?'failed':'completed';if(status!=='running')active=null;return {id,status};},
 wait:async()=>{},
});
assert.deepEqual(trace,['submit:a','read:a','read:a','submit:b','read:b','read:b']);
assert.deepEqual(batch.map(result=>result.status),['failed','completed'],'independent terminal failure must not skip the next case');
console.log('Workflow UI: replay-safe real deltas and independent action prerequisites passed');
