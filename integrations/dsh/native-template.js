/** Versioned native-role prompt. Runtime inputs are substituted once, never interpreted. */
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const asset=JSON.parse(readFileSync(new URL('./native-design-template.json',import.meta.url),'utf8'));
const sha256=value=>createHash('sha256').update(value).digest('hex');
export function nativeDesignPrompt({campaignId,requirement,dispatchRequestId,schema}){
 const values={campaign_id:campaignId,requirement_id:requirement.id,requirement:requirement.request,dispatch_request_id:dispatchRequestId};
 const text=asset.text.replace(/\{\{([a-z_]+)\}\}/g,(_token,key)=>{
  if(!Object.hasOwn(values,key))throw Error('未知原生设计模板参数');
  return String(values[key]);
 });
 return {text,template:{template_id:asset.template_id,version:asset.version,sha256:sha256(JSON.stringify({asset,schema}))},prompt_sha256:sha256(text)};
}
