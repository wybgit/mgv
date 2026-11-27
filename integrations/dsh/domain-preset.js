/** Restricted preset contributions: no shell/filesystem executor is installed. */
export const inject = ['tools','mgvDomain'];
export const NATIVE_LIMITS={maxSteps:6,maxOutputTokens:4096};
export function apply(ctx) {
  const allowed=['mgv_list_campaigns','mgv_get_campaign','mgv_list_artifacts','mgv_submit_design','mgv_workflow_action','mgv_get_operation'];
  // Preset scopes are ancestors of Agents. An allow:[] restriction also hides
  // tools registered on that ancestor when an Agent resolves its tool set.
  // Register on the actual Agent before its first step; own registrations are
  // exempt from inherited restrictions, while every inherited tool stays hidden.
  ctx.on('agent/created',({agent})=>{
    if(agent.options)agent.options.maxTokens=Math.min(agent.options.maxTokens??NATIVE_LIMITS.maxOutputTokens,NATIVE_LIMITS.maxOutputTokens);
    for(const definition of ctx.mgvDomain.definitions.filter(d=>allowed.includes(d.name)))agent.ctx.tools.register(definition);
  });
  ctx.on('agent/pre-step',async({step},next)=>{
    if(step>NATIVE_LIMITS.maxSteps)throw Error('MGV_NATIVE_STEP_BUDGET_EXCEEDED：本轮已达到6步上限。请查看已保存的工具回执或修正失败原因后继续；未提交的聊天内容不是测试设计。');
    return next();
  });
  ctx.effect(()=>ctx.tools.restrict({allow:[]}),'MGV hide inherited tools; retain Agent-owned domain tools');
  ctx.effect(()=>ctx.tools.guard(exec=>allowed.includes(exec.name)?undefined:'泛化工作区仅允许结构化领域工具。'),'MGV domain execution fence');
}
