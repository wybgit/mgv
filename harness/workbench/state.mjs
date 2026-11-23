/** Read-only UI projections. No backend transitions or inferred tool verdicts. */
const TOOL_FAILURES = new Set([
  'failed', 'tool_failed', 'accuracy_failed', 'execution_error', 'conversion_rejected',
  'tool_crash', 'timeout', 'environment_error', 'adapter_error',
]);
const ACTIVE = new Set(['queued', 'running']);
const array = value => Array.isArray(value) ? value : [];

/** Unknown and neutral tool statuses remain visible but do not count as failure. */
export function toolFailed(task) {
  return array(task?.results).some(result => TOOL_FAILURES.has(result?.status));
}

export function suspected(task) {
  return task?.analysis?.bug_assessment === 'suspected';
}

export function campaignStats(tasks) {
  const rows = array(tasks);
  return {
    total: rows.length,
    planned: rows.filter(task => task.status === 'planned').length,
    running: rows.filter(task => ACTIVE.has(task.status)).length,
    toolFailed: rows.filter(toolFailed).length,
    suspected: rows.filter(suspected).length,
  };
}

/** Filtering and sorting preserve original task objects and never mutate the input. */
export function filterTasks(tasks, {query = '', filter = 'all', batch = '', sort = 'failures'} = {}) {
  const needle = String(query).trim().toLocaleLowerCase();
  const predicates = {
    all: () => true,
    planned: task => task.status === 'planned',
    running: task => ACTIVE.has(task.status),
    failed: toolFailed,
    suspected,
  };
  const predicate = Object.hasOwn(predicates, filter) ? predicates[filter] : predicates.all;
  const rows = array(tasks).map((task, index) => ({task, index})).filter(({task}) => {
    const text = [task.title, task.intent, task.spec].map(value => typeof value === 'object' ? JSON.stringify(value) : String(value ?? '')).join('\n').toLocaleLowerCase();
    return (!needle || text.includes(needle)) && (!batch || batch === 'all' || task.batch_id === batch) && predicate(task);
  });
  rows.sort((a, b) => {
    let order = 0;
    if (sort === 'title') order = String(a.task.title ?? '').localeCompare(String(b.task.title ?? ''));
    else if (sort === 'newest') order = (Date.parse(b.task.created_at) || 0) - (Date.parse(a.task.created_at) || 0);
    else if (sort === 'failures') order = Number(toolFailed(b.task)) - Number(toolFailed(a.task));
    return order || a.index - b.index;
  });
  return rows.map(row => row.task);
}

export function selectedTask(tasks, id) {
  return array(tasks).find(task => task.id === id) ?? null;
}

export function fileInfo(path) {
  const value = String(path ?? '');
  const basename = value.split('/').at(-1) ?? value;
  const canonical = !value.startsWith('/') && !value.includes('\\') && !value.split('/').some(part => part === '.' || part === '..');
  const taskMatch = canonical ? value.match(/^tasks\/([^/]+)\//) ?? value.match(/^cases\/([^/]+)\.json$/) : null;
  return {path: value, basename, type: basename.includes('.') ? basename.split('.').at(-1).toLowerCase() : 'file', taskId: taskMatch?.[1] ?? null};
}

export function taskFiles(files, id, kind = 'all') {
  if (!id) return [];
  return array(files).filter(path => {
    const info = fileInfo(path);
    if (info.taskId !== id) return false;
    if (kind === 'logs') return ['log', 'txt'].includes(info.type);
    if (kind === 'resources') return ['onnx', 'om', 'bin', 'npy', 'npz', 'dot'].includes(info.type) || ['ir.json', 'input-manifest.json'].includes(info.basename);
    return true;
  });
}

/** Only recorded facts appear; a planned task with no records has no timeline. */
export function timeline(task) {
  const attempts = array(task?.attempts).map((attempt, index) => ({
    id: `attempt-${attempt.attempt ?? index}`, kind: 'attempt', stage: 'generation',
    status: attempt.status, started_at: attempt.started_at ?? null,
    finished_at: attempt.finished_at ?? null, detail: attempt,
  }));
  const stages = array(task?.stage_results).map((stage, index) => ({
    id: `stage-${stage.stage ?? index}`, kind: 'stage', stage: stage.stage,
    status: stage.status, started_at: stage.started_at ?? null,
    finished_at: stage.finished_at ?? null, detail: stage,
  }));
  const analysis = task?.analysis ? [{
    id: 'analysis', kind: 'analysis', stage: 'analysis',
    status: task.analysis.analysis_error || task.analysis.error ? 'failed' : 'recorded',
    started_at: task.analysis.started_at ?? null,
    finished_at: task.analysis.finished_at ?? null, detail: task.analysis,
  }] : [];
  return [...attempts, ...stages, ...analysis];
}
