import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {navigationTarget} from '../harness/workbench/workflow-ui.mjs';

const projectA='a'.repeat(32),projectB='b'.repeat(32),taskB='c'.repeat(32);
let contribution,state,serial=0;const components=new Map(),listeners=new Map(),selectedPanels=[];
const child={};const iframeRef={contentWindow:child};const effects=[];const setState=value=>{state=value;};
const React={createElement:(type,props,...children)=>({type,props:props??{},children}),useRef:()=>({current:iframeRef}),useState:init=>{if(state===undefined)state=init();return[state,setState];},useEffect:fn=>{effects.push(fn());}};
const window={__ModuleLoader__:{load:def=>{contribution=def.factory(name=>{assert.equal(name,'react');return React;});}},addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener(){}};
vm.runInNewContext(readFileSync(new URL('../integrations/dsh/client.js',import.meta.url),'utf8'),{window,location:{origin:'http://local'},URLSearchParams,crypto:{randomUUID:()=>`navigation-${++serial}`},fetch:()=>{throw Error('unexpected native open');}});
contribution.apply({effect:fn=>fn(),layout:{selectPanel:id=>selectedPanels.push(id)},uiWorkspace:{openSession(){}},slots:{inject:(_name,fn)=>fn(),register:(spec,component)=>{if(spec.name!=='sidebar.panellist')components.set(spec.key??spec.id,component);}}});
const Workbench=components.get('mgv-workbench'),Card=components.get('mgv_submit_design');
const button=node=>node?.type==='button'?node:node?.children?.map(button).find(Boolean);
assert.equal(Workbench().props.src,'/mgv/workbench/');
const card=Card({phase:'result',toolName:'mgv_submit_design',block:{meta:{project_id:projectB,result:{status:'completed',result:{design_id:'d'}}}}});
button(card).props.onClick();
const firstUrl=Workbench().props.src;
assert.deepEqual(navigationTarget(firstUrl.slice(firstUrl.indexOf('?'))),{project_id:projectB,stage:'design'});
assert.equal(selectedPanels.at(-1),'mgv-workbench');
// An already-mounted iframe must reload the receipt target even when the user
// has manually selected another campaign inside its unchanged URL.
button(card).props.onClick();assert.notEqual(Workbench().props.src,firstUrl);
state=undefined;assert.equal(navigationTarget(Workbench().props.src.split('?')[1]).project_id,projectB,'pending target survives panel mount');
const navigationId=new URL(Workbench().props.src,'http://local').searchParams.get('navigation_id');
await listeners.get('message')({origin:'http://outside',source:child,data:{type:'mgv:navigation-applied',navigation_id:navigationId}});
state=undefined;assert.equal(navigationTarget(Workbench().props.src.split('?')[1]).project_id,projectB,'foreign acknowledgment cannot consume the pending route');
await listeners.get('message')({origin:'http://local',source:child,data:{type:'mgv:navigation-applied',navigation_id:navigationId}});
state=undefined;assert.equal(Workbench().props.src,'/mgv/workbench/','ordinary panel reopen must not replay an already applied receipt');
button(Card({phase:'result',toolName:'mgv_workflow_action',block:{meta:{project_id:projectA,result:{action:'analyze',result:{task_id:taskB}}}}})).props.onClick();
assert.deepEqual(navigationTarget(Workbench().props.src.split('?')[1]),{project_id:projectA,task_id:taskB,stage:'analysis'});
button(Card({phase:'result',toolName:'mgv_workflow_action',block:{meta:{project_id:projectB,task_id:taskB,action:'execute',result:{status:'queued'}}}})).props.onClick();
assert.deepEqual(navigationTarget(Workbench().props.src.split('?')[1]),{project_id:projectB,task_id:taskB,stage:'execution'},'queued receipt still carries its source case');
const invalid=button(Card({phase:'result',toolName:'mgv_submit_design',block:{meta:{project_id:'https://outside/',result:{}}}}));
assert.equal(invalid.props.disabled,true);const count=selectedPanels.length;invalid.props.onClick();assert.equal(selectedPanels.length,count);
for(const query of ['?project_id=../../escape',`?project_id=${projectA}&task_id=bad`,`?project_id=${projectA}&stage=javascript:bad`])assert.throws(()=>navigationTarget(query),/无效/);

// Execute the actual app initializer: route identity wins over stored campaign,
// selection is checked against loaded task ownership before choosing details.
const source=readFileSync(new URL('../harness/workbench/app.js',import.meta.url),'utf8');
const initialize=source.slice(source.indexOf('async function initialize(){'),source.indexOf('initialize().catch'));
for(const hasTask of [true,false]){
 const route=`?project_id=${projectB}&task_id=${taskB}&stage=execution&navigation_id=nav-target-123`;
 const context={location:{search:route,pathname:'/mgv/workbench/',origin:'http://local'},URLSearchParams,navigationTarget,selected:projectA,project:null,settings:null,view:{taskId:'old'},api:async path=>path==='rules'?[]:{},$:()=>({insertAdjacentHTML(){}}),restoreDraft(){},restoreView(){},renderCases(){},rememberView(){},remember(){context.saved=true;},showStage(stage){context.stage=stage;},message(){},esc:String};
 context.history={replaceState:(_state,_unused,path)=>{context.replacedPath=path;}};
 context.window={parent:{postMessage:(message,origin)=>{context.ack={message,origin};}}};
 context.refresh=async()=>{context.project={id:context.selected,tasks:hasTask?[{id:taskB}]:[]};};
 vm.runInNewContext(initialize,context);
 if(hasTask){await context.initialize();assert.equal(context.selected,projectB);assert.equal(context.view.taskId,taskB);assert.equal(context.stage,'execution');assert.equal(context.replacedPath,'/mgv/workbench/');assert.equal(context.ack.message.navigation_id,'nav-target-123');assert.equal(context.ack.origin,'http://local');}
 else await assert.rejects(()=>context.initialize(),/不属于此泛化任务/);
}
console.log('Native receipt navigation: source campaign/task, mounted reload, validation and loaded ownership passed');
