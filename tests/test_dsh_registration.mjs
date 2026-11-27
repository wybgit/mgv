import assert from 'node:assert/strict';
import {apply,campaignSummary,campaignContext} from '../integrations/dsh/index.js';
let count=0;const definitions=[];
const ctx={tools:{register(definition){count++;definitions.push(definition);}},effect(){},provide(){},webServer:{},connection:{}};
apply(ctx,{endpoint:'http://127.0.0.1:8601'});
if(count!==9)throw Error('Expected 9 real tool definitions');
const receipt=definitions.find(d=>d.name==='mgv_workflow_action').output.presentationMeta({project_id:'project',task_id:'case',action:'execute'},{data:{status:'queued'}});
assert.equal(receipt.project_id,'project');assert.equal(receipt.task_id,'case');assert.equal(receipt.action,'execute');
const full={id:'a',title:'Campaign',requirements:[{id:'r',request:'test'}],batches:[{config:{huge:'unused'}}],tasks:[{id:'t',title:'case',spec:'Conv',results:[{tool:'atc',status:'conversion_passed',argv:['internal details']}]}]};
assert.equal(campaignSummary(full).task_count,1);assert.equal(campaignSummary(full).tasks,undefined);
const projected=campaignContext(full);assert.equal(projected.tasks.length,full.tasks.length);assert.equal(projected.tasks[0].results[0].status,'conversion_passed');assert.equal(projected.tasks[0].results[0].argv,undefined);assert.equal(projected.batches,undefined);
console.log('All nine DSH tool parameter schemas compiled');

