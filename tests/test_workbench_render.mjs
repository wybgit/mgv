import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=readFileSync(new URL('../harness/workbench/app.js',import.meta.url),'utf8');
let html='',focused=false;
const button={dataset:{focusKey:'task-stable'},focus(){focused=true;}};
const container={contains:()=>true,querySelectorAll:selector=>selector==='details[open]'?[]:selector==='details'?[]:[button],set innerHTML(value){html=value;}};
const context={$:()=>container,document:{activeElement:button},sessionStorage:{getItem:()=>null},selected:'campaign'};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function renderPreserved('),source.indexOf('function json(')),context);
context.renderPreserved('caseTable','updated tool state');
assert.equal(html,'updated tool state');assert.equal(focused,true);
console.log('Focused case row does not freeze polling; stable focus restored');

// Polling replaces evidence triggers while the preview stays open. Closing must
// return to the replacement for that exact task/file/line, not the LLM drawer.
let restored='';
const replacement={dataset:{focusKey:'evidence-taskA-atc.log-28'},focus(){restored='evidence';}};
const original={isConnected:false,dataset:{focusKey:replacement.dataset.focusKey}};
const focusContext={focusReturn:original,focusCampaign:'campaignA',selected:'campaignA',
 document:{querySelectorAll:()=>[replacement]},
 $:id=>({focus(){restored=id;}})};
vm.createContext(focusContext);
vm.runInContext(source.slice(source.indexOf('function restoreFocus(){')),focusContext);
focusContext.restoreFocus();assert.equal(restored,'evidence');
// An identical-looking path in another campaign must not receive old focus.
focusContext.selected='campaignB';focusContext.restoreFocus();assert.equal(restored,'generate');
// The same element remains the first choice when no polling render replaced it.
focusContext.selected='campaignA';focusContext.focusReturn={isConnected:true,focus(){restored='original';}};
focusContext.restoreFocus();assert.equal(restored,'original');
const evidenceContext={esc:String,badge:()=>'',json:()=>''};
vm.createContext(evidenceContext);
vm.runInContext(source.slice(source.indexOf('function analysisHtml('),source.indexOf('function rememberView(')),evidenceContext);
const evidenceMarkup=evidenceContext.analysisHtml({id:'taskA',analysis:{evidence:[{file:'atc.log',line:28}]}});
assert.match(evidenceMarkup,/data-focus-key="evidence-taskA-atc\.log-28"/);
const degraded=evidenceContext.analysisHtml({id:'taskA',analysis:{source:'deterministic',analysis_error:'invalid_json: response is incomplete',confidence:0,bug_assessment:'inconclusive'}});
assert.match(degraded,/LLM 分析未完成/);assert.match(degraded,/invalid_json/);assert.doesNotMatch(degraded,/模型自评/);
console.log('Preview focus survives polling and is isolated by campaign');
