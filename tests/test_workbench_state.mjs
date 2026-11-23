import assert from 'node:assert/strict';
import {campaignStats, filterTasks, fileInfo, selectedTask, suspected, taskFiles, timeline, toolFailed} from '../harness/workbench/state.mjs';

const rows = [
  {id: 'pass', title: 'Baseline', batch_id: 'b1', status: 'completed', spec: 'Relu FP32', results: [{status: 'conversion_passed'}], analysis: {bug_assessment: 'suspected'}, created_at: '2026-11-22'},
  {id: 'neutral', title: 'Boundary', batch_id: 'b1', status: 'completed', results: [{status: 'not_configured'}, {status: 'adapter_unsupported'}, {status: 'skipped'}, {status: 'not_run'}, {status: 'future_unknown'}]},
  {id: 'fail', title: 'Conv cascade', intent: 'non-square boundary', batch_id: 'b2', status: 'completed', results: [{status: 'conversion_rejected'}], analysis: {bug_assessment: 'unlikely'}, created_at: '2026-11-23'},
  {id: 'planned', title: 'Plan', batch_id: 'b2', status: 'planned'},
  {id: 'running', title: 'Running', batch_id: 'b2', status: 'queued'},
  {id: 'invalid', title: 'Invalid model', status: 'execution_error', results: []},
];
const original = JSON.stringify(rows);
assert.equal(toolFailed(rows[1]), false);
assert.equal(toolFailed(rows[5]), false, 'a task error alone is not a tool verdict');
assert.equal(toolFailed(rows[2]), true);
assert.equal(suspected(rows[0]), true);
assert.equal(suspected(rows[2]), false);
assert.deepEqual(campaignStats(rows), {total: 6, planned: 1, running: 1, toolFailed: 1, suspected: 1});
assert.deepEqual(filterTasks(rows).map(t => t.id), ['fail', 'pass', 'neutral', 'planned', 'running', 'invalid']);
assert.deepEqual(filterTasks(rows, {filter: 'failed'}).map(t => t.id), ['fail']);
assert.deepEqual(filterTasks(rows, {filter: 'suspected'}).map(t => t.id), ['pass']);
assert.deepEqual(filterTasks(rows, {query: 'FP32'}).map(t => t.id), ['pass']);
assert.deepEqual(filterTasks(rows, {query: 'non-square', batch: 'b2'}).map(t => t.id), ['fail']);
assert.deepEqual(filterTasks(rows, {filter: 'planned'}).map(t => t.id), ['planned']);
assert.deepEqual(filterTasks(rows, {filter: 'running'}).map(t => t.id), ['running']);
assert.equal(filterTasks(rows, {sort: 'newest'})[0], rows[2]);
assert.equal(selectedTask(filterTasks(rows), 'pass'), rows[0]);
assert.equal(selectedTask(filterTasks(rows, {filter: 'failed'}), 'pass'), null);
assert.equal(selectedTask(rows, 'pass'), rows[0], 'selection remains tied to full task ID, not filtered index');
assert.equal(selectedTask(rows, 'missing'), null);
assert.equal(JSON.stringify(rows), original);
assert.equal(filterTasks(rows, {filter: '__proto__'}).length, rows.length);

const files = ['tasks/a/attempt-0/model.onnx', 'tasks/ab/atc.log', 'tasks/a/attempt-0/ir.json', 'tasks/a/attempt-0/atc/atc.log', 'cases/a.json', 'reports/r/report.md'];
assert.deepEqual(taskFiles(files, 'a', 'resources'), [files[0], files[2]]);
assert.deepEqual(taskFiles(['tasks/a/atc/tree.dot'], 'a', 'resources'), ['tasks/a/atc/tree.dot']);
assert.deepEqual(taskFiles(files, 'a', 'logs'), [files[3]]);
assert.deepEqual(taskFiles(files, 'a'), [files[0], files[2], files[3], files[4]]);
assert.deepEqual(fileInfo(files[0]), {path: files[0], basename: 'model.onnx', type: 'onnx', taskId: 'a'});
assert.equal(fileInfo('reports/r/report.md').taskId, null);
assert.equal(fileInfo('tasks/a/../b/model.onnx').taskId, null);

assert.deepEqual(timeline({status: 'planned'}), []);
const recorded = {attempts: [{attempt: 0, status: 'invalid'}, {attempt: 1, status: 'valid'}], stage_results: [{stage: 'inputs', status: 'future_unknown', started_at: 'actual-time', finished_at: 'actual-end'}], analysis: {bug_assessment: 'inconclusive', analysis_error: 'API unavailable'}};
const stages = timeline(recorded);
assert.deepEqual(stages.map(stage => stage.status), ['invalid', 'valid', 'future_unknown', 'failed']);
assert.equal(stages[2].started_at, 'actual-time');
assert.equal(stages[0].started_at, null, 'do not invent timestamps');
assert.equal(stages[2].detail, recorded.stage_results[0]);
console.log('Workbench state projections: stats, filtering, stable identity, file ownership and factual timeline passed');
