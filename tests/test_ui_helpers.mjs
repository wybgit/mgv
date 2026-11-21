import assert from 'node:assert/strict';
import {
  artifactUrl, assessmentView, campaignState, escapeHtml, stageLabel, statusView,
} from '../harness/static/ui.mjs';

assert.equal(statusView('completed').label, '执行已完成');
assert.notEqual(statusView('completed').tone, 'success');
assert.equal(statusView('conversion_passed').tone, 'success');
assert.equal(statusView('conversion_rejected').tone, 'failure');
for (const status of ['not_configured', 'adapter_unsupported', 'not_run']) {
  assert.notEqual(statusView(status).tone, 'failure', `${status} must not look like a failed validation`);
}
assert.deepEqual(statusView('future_tool_status'), {
  raw: 'future_tool_status', label: 'future_tool_status', tone: 'neutral',
});
assert.equal(stageLabel('tool:new-plugin'), '验证工具：new-plugin');
assert.equal(stageLabel('future_stage'), 'future_stage');
assert.equal(assessmentView('suspected').label, '疑似软件缺陷');
assert.equal(assessmentView(undefined).label, '尚无分析结论');
assert.equal(escapeHtml('<img src="x">'), '&lt;img src=&quot;x&quot;&gt;');
assert.equal(artifactUrl('abc', 'tasks/a/log with space.log'), '/api/projects/abc/files/tasks/a/log%20with%20space.log');
assert.throws(() => artifactUrl('abc', 'tasks/../settings.json'), /无效产物/);
assert.throws(() => artifactUrl('abc', '/absolute'), /无效产物/);
assert.deepEqual(campaignState({tasks: [], batches: []}), {busy: false, plannedCount: 0});
assert.deepEqual(campaignState({tasks: [{status: 'planned'}], batches: []}), {busy: false, plannedCount: 1});
assert.deepEqual(campaignState({tasks: [{status: 'completed'}], batches: []}), {busy: false, plannedCount: 0});
assert.equal(campaignState({tasks: [], batches: [{status: 'planning'}]}).busy, true);
assert.equal(campaignState({tasks: [{status: 'running'}], batches: []}).busy, true);

console.log('UI presentation helper checks passed (status, scope, escaping, artifacts, action conditions).');
