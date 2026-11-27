/** Exercise the installed DSH registry, including preset -> Agent inheritance. */
import assert from 'node:assert/strict';
import {Context} from '../integrations/dsh/node_modules/@deepseek-ai/cordis/lib/index.js';
import {ToolsService,defineTool} from '../integrations/dsh/node_modules/@deepseek-ai/dsh-tools/lib/index.js';
import {createScope} from '../integrations/dsh/node_modules/@deepseek-ai/dsh-scope/lib/index.js';
import {apply as applyPreset} from '../integrations/dsh/domain-preset.js';
const root=new Context();
root.provide('systemPrompt',{tools(){},section(){}});
root.plugin(ToolsService);
await new Promise((resolve,reject)=>root.inject(['tools'],async ctx=>{
  const presetKey={},agentKey={};
  const preset=createScope(ctx,presetKey);
  const agentScope=createScope(ctx,agentKey,{parent:presetKey});
  try {
    const tool=name=>defineTool({name,parameters:{},output:{schema:{type:'object',additionalProperties:true},render:()=>[]},execute:async()=>({})});
    ctx.tools.register(tool('shell'));
    const expected=['mgv_get_campaign','mgv_submit_design','mgv_get_operation'];
    preset.ctx.provide('mgvDomain',{definitions:[...expected.map(tool),tool('bash')]});
    let onCreated;
    // Keep actual Cordis tools context/scope while capturing the lifecycle callback.
    const contribution=preset.ctx.extend({});
    contribution.on=(event,listener)=>{if(event==='agent/created')onCreated=listener;};
    applyPreset(contribution);
    assert.deepEqual(ctx.tools.schemas(agentKey).map(t=>t.name),[]);
    onCreated({agent:{ctx:agentScope.ctx}});
    assert.deepEqual(ctx.tools.schemas(agentKey).map(t=>t.name).sort(),expected.sort());
    assert.equal(ctx.tools.get('shell',agentKey),undefined);
    assert.equal(ctx.tools.get('bash',agentKey),undefined);
    const admitted=await ctx.tools.resolve({agent:agentKey,signal:new AbortController().signal});
    assert.deepEqual(ctx.tools.schemas(agentKey,admitted).map(t=>t.name).sort(),expected.sort());
    admitted.dispose();
    console.log('Actual DSH registry preserves Agent-owned domain tools and hides inherited executors');
    resolve();
  } catch(error) {reject(error);}
  finally {await agentScope.dispose();await preset.dispose();}
}));
