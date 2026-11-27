/* DSH 0.2.2-rc.5 lazy client bundle. No runtime transpiler or remote assets. */
window.__ModuleLoader__.load({id: '@mgv/dsh-model-harness', factory: require => {
  const React = require('react');
  let hostContext;
  let pendingTarget=null;
  const targetListeners=new Set();
  const validId=value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value);
  function receiptTarget(meta,toolName){
    if(!validId(meta?.project_id))return null;
    const result=meta.result??{};
    const task=meta.task_id??result.result?.task_id??result.task_id??result.request?.task_id;
    if(task!==undefined&&!validId(task))return null;
    const action=meta.action??result.action;
    const stages={requirement:'requirements',design:'design',import_design:'design',revise_design:'design',cases:'cases',revise_case:'cases',model:'execution',execute:'execution',analyze:'analysis'};
    const stage=toolName==='mgv_submit_design'?'design':stages[action]??(task?'execution':'cases');
    return {project_id:meta.project_id,...(task?{task_id:task}:{}),stage};
  }
  function returnToWorkbench(meta,toolName){
    const target=receiptTarget(meta,toolName);if(!target)return;
    pendingTarget={...target,navigation_id:crypto.randomUUID()};for(const listener of targetListeners)listener(pendingTarget);
    hostContext.layout.selectPanel('mgv-workbench');
  }
  function targetUrl(target){
    if(!target)return '/mgv/workbench/';
    const query=new URLSearchParams(target);
    return '/mgv/workbench/?'+query.toString();
  }
  function Workbench() {
    const ref=React.useRef(null);
    const [target,setTarget]=React.useState(()=>pendingTarget);
    React.useEffect(()=>{targetListeners.add(setTarget);setTarget(pendingTarget);return()=>targetListeners.delete(setTarget);},[]);
    React.useEffect(()=>{const listener=async event=>{if(event.origin!==location.origin||event.source!==ref.current?.contentWindow)return;if(event.data?.type==='mgv:navigation-applied'){if(event.data.navigation_id===pendingTarget?.navigation_id)pendingTarget=null;return;}if(event.data?.type!=='mgv:open-session'||!/^[a-f0-9]{32}$/.test(event.data.project_id??''))return;try{const response=await fetch('/mgv/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({project_id:event.data.project_id,action:'open'})});if(!response.ok)throw Error('关联对话不可用');const binding=await response.json();hostContext.uiWorkspace.openSession(binding.session_id);}catch(error){ref.current?.contentWindow.postMessage({type:'mgv:session-error',message:error.message},location.origin);}};window.addEventListener('message',listener);return()=>window.removeEventListener('message',listener);},[]);
    return React.createElement('iframe', {ref,title: '模型泛化验证工作台', src: targetUrl(target),
      style: {width: '100%', height: '100%', border: 0, display: 'block'},
      allow: '', referrerPolicy: 'same-origin'});
  }
  function Icon({size = 20}) {
    return React.createElement('span', {style: {fontSize: size}, 'aria-hidden': true}, '◇');
  }
  return {inject: ['slots', 'layout', 'uiWorkspace'], apply(ctx) {
    hostContext=ctx;
    function DomainToolCard(props){const meta=props.phase==='result'?props.block.meta:null;const result=meta?.result;const labels={mgv_submit_design:'提交结构化测试设计',mgv_get_operation:'检查设计落盘结果',mgv_workflow_action:'下发验证阶段',mgv_get_campaign:'读取泛化任务'};return React.createElement('section',{style:{border:'1px solid #8190a540',borderRadius:8,padding:12,margin:'8px 0'}},React.createElement('strong',null,labels[props.toolName]??'泛化领域工具'),React.createElement('p',null,props.phase==='result'?(result?.status??'工具已返回'):props.phase==='preparing'?'正在组织结构化参数':'正在执行领域请求'),result?React.createElement('details',null,React.createElement('summary',null,'领域回执与标识'),React.createElement('pre',{style:{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}},JSON.stringify(result,null,2))):null,React.createElement('button',{disabled:!receiptTarget(meta,props.toolName),onClick:()=>returnToWorkbench(meta,props.toolName)},'回泛化工作台'));}
    ctx.slots.inject('tool.call.toolview',()=>['mgv_submit_design','mgv_get_operation','mgv_workflow_action','mgv_get_campaign'].map(key=>ctx.slots.register({name:'tool.call.toolview',key},DomainToolCard)));
    ctx.slots.inject('main', () => ctx.slots.register({name: 'main', key: 'mgv-workbench'}, Workbench));
    ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
      name: 'sidebar.panellist', id: 'mgv-workbench', order: 30, label: () => '模型泛化验证',
    }, Icon));
  }};
}});
