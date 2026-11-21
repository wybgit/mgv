/* Development diagnostic viewer. DSH remains the primary product entry. */
import {
  artifactUrl, assessmentView, campaignState, escapeHtml as esc, stageLabel, statusView,
} from './ui.mjs';

const element = id => document.getElementById(id);
let selected = null;
let settings = null;
let currentProject = null;
let requestPending = false;
let refreshPending = false;
let toastTimer;

async function api(path, body, method = 'POST') {
  const options = body === undefined ? {} : {
    method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  };
  let response;
  try { response = await fetch(`/api/${path}`, options); }
  catch { throw new Error('无法连接本地服务。请检查 worker 是否已启动，然后重试。'); }
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `服务请求失败（${response.status}）`);
  return value;
}

function notify(text, isError = false) {
  clearTimeout(toastTimer);
  element('toast').textContent = text;
  element('toast').classList.toggle('error', isError);
  element('toast').hidden = false;
  toastTimer = setTimeout(() => { element('toast').hidden = true; }, isError ? 12000 : 6500);
}

function handleAction(action) {
  return async event => {
    try { await action(event); }
    catch (error) { notify(error.message, true); }
  };
}

function badge(value) {
  const view = statusView(value);
  return `<span class="badge ${view.tone}" title="${esc(view.raw)}">${esc(view.label)}</span>`;
}

function syncActionButtons() {
  const state = currentProject ? campaignState(currentProject) : {busy: false, plannedCount: 0};
  element('generateButton').disabled = requestPending || state.busy;
  element('generateButton').textContent = requestPending ? '正在提交…' : '生成 task';
  element('executeButton').disabled = requestPending || state.busy || state.plannedCount === 0;
  element('executeButton').textContent = state.plannedCount
    ? `执行 ${state.plannedCount} 个待运行计划` : '暂无待执行计划';
  element('actionHelp').textContent = state.busy
    ? '当前批次仍在执行。完成后可在此泛化任务中继续追加测试点。'
    : '默认生成后自动执行；勾选“仅生成计划”后，可先审阅再执行。';
}

async function submitOnce(action) {
  if (requestPending) return;
  requestPending = true;
  syncActionButtons();
  try { await action(); }
  finally { requestPending = false; syncActionButtons(); }
}

function renderPreservingDetails(container, html) {
  const openStates = new Map([...container.querySelectorAll('details[data-state-key]')]
    .map(details => [details.dataset.stateKey, details.open]));
  container.innerHTML = html;
  container.querySelectorAll('details[data-state-key]').forEach(details => {
    if (openStates.has(details.dataset.stateKey)) details.open = openStates.get(details.dataset.stateKey);
  });
}

function renderAnalysis(task) {
  if (!task.analysis) return '<p class="muted">末尾日志分析尚未生成。</p>';
  const analysis = task.analysis;
  const assessment = assessmentView(analysis.bug_assessment);
  const evidence = Array.isArray(analysis.evidence) ? analysis.evidence : [];
  const suggestions = Array.isArray(analysis.next_actions) ? analysis.next_actions : [];
  const evidenceHtml = evidence.map(item => {
    const name = String(item.file ?? '未提供文件');
    let reference = esc(name);
    try { reference = `<a href="${artifactUrl(selected, `tasks/${task.id}/${name}`)}">${esc(name)}</a>`; }
    catch { /* Keep malformed evidence readable, without an unsafe URL. */ }
    return `<li>${reference} · 第 ${esc(item.line ?? '未提供')} 行<pre>${esc(item.excerpt)}</pre></li>`;
  }).join('');
  return `<section class="analysis" aria-label="末尾日志分析">
    <h4>日志分析 <span class="badge ${assessment.tone}">${esc(assessment.label)}</span></h4>
    <p>${esc(analysis.summary || analysis.conclusion || '暂无可读摘要，请查看原始分析。')}</p>
    <p class="muted">这是基于当前证据的分析，不能替代缺陷复现或根因确认。</p>
    ${analysis.analysis_error || analysis.error ? `<p class="inline-error">分析未完整完成：${esc(analysis.analysis_error || analysis.error)}</p>` : ''}
    <h5>日志证据</h5>${evidence.length ? `<ul class="evidence">${evidenceHtml}</ul>` : '<p class="muted">未提供可引用的日志证据。</p>'}
    <h5>建议下一步</h5>${suggestions.length ? `<ul>${suggestions.map(item => `<li>${esc(item)}</li>`).join('')}</ul>` : '<p class="muted">暂无额外建议。</p>'}
    <details data-state-key="${esc(task.id)}-analysis"><summary>查看原始分析 JSON</summary><pre>${esc(JSON.stringify(analysis, null, 2))}</pre></details>
  </section>`;
}

function renderTask(task) {
  const results = task.results ?? [];
  return `<article class="task"><div class="row"><h3>${esc(task.title)}</h3>${badge(task.status)}</div>
    <p class="muted">当前阶段：${esc(stageLabel(task.stage))}</p><p>${esc(task.intent)}</p>
    ${task.status === 'completed' ? '<p class="muted">执行已收尾；各工具是否通过，请分别查看下面的结果。</p>' : ''}
    ${task.error ? `<p class="inline-error">${esc(task.error)}</p>` : ''}
    <div class="tool-results">${results.map(result => `<div class="tool-result"><strong>${esc(result.tool)}</strong> ${badge(result.status)}
      ${result.notice || result.error ? `<p>${esc(result.notice || result.error)}</p>` : ''}
      ${result.accuracy ? `<p class="muted">精度验证：${esc(statusView(result.accuracy).label)}</p>` : ''}</div>`).join('') || '<p class="muted">尚无工具执行结果。</p>'}</div>
    ${renderAnalysis(task)}
    <details data-state-key="${esc(task.id)}-spec"><summary>查看模型规格与修复记录</summary><pre>${esc(JSON.stringify({spec: task.spec, attempts: task.attempts}, null, 2))}</pre></details>
  </article>`;
}

async function loadProjects() {
  const rows = await api('projects');
  element('projects').innerHTML = rows.map(project => `<button class="project ${selected === project.id ? 'active' : ''}" data-id="${project.id}">
    ${esc(project.title)}<br><small>${project.tasks.length} 个 task</small></button>`).join('') || '<p class="muted">尚无泛化任务。点击“新建”开始。</p>';
  element('projects').querySelectorAll('button').forEach(button => {
    button.onclick = handleAction(async () => {
      selected = button.dataset.id;
      history.replaceState(null, '', `#${selected}`);
      await refreshProject();
      await loadProjects();
    });
  });
}

async function refreshProject() {
  if (!selected || refreshPending) return;
  refreshPending = true;
  const projectId = selected;
  try {
    const project = await api(`projects/${projectId}`);
    if (projectId !== selected) return;
    currentProject = project;
    element('welcome').hidden = true;
    element('workspace').hidden = false;
    element('projectTitle').textContent = project.title;
    element('modeBanner').textContent = settings?.mode === 'llm'
      ? 'LLM 模式：按需求生成模型。当前 SS928 只验证 ATC 转换，不包含仿真和精度验证。'
      : '离线演示模式：固定 Relu 测试，不解析任意自然语言。可在在线配置中切换到 LLM。';
    element('reference').textContent = project.reference
      ? `已上传参考模型 · ${project.reference.sha256.slice(0, 12)}` : '未上传参考模型';
    const tasks = project.tasks ?? [];
    const metrics = [
      ['全部 task', tasks.length], ['待执行计划', tasks.filter(task => task.status === 'planned').length],
      ['执行中', tasks.filter(task => ['running', 'queued'].includes(task.status)).length],
      ['已收尾', tasks.filter(task => !['running', 'queued', 'planned'].includes(task.status)).length],
    ];
    element('metrics').innerHTML = metrics.map(([label, count]) => `<div class="metric"><strong>${count}</strong><span>${label}</span></div>`).join('');
    // Do not replace a keyboard-focused disclosure while automatic polling runs.
    if (!element('tasks').contains(document.activeElement)) {
      renderPreservingDetails(element('tasks'), tasks.map(renderTask).join('') || '<p class="muted">尚无 task。填写需求后生成第一批测试点。</p>');
    }
    element('batches').innerHTML = (project.batches ?? []).map(batch => `<div class="batch">${badge(batch.status)} · ${esc(new Date(batch.created_at).toLocaleString())}
      <p>${esc(batch.request)}</p><p>${esc(batch.coverage || batch.error || '正在生成计划')}</p>
      <small>新增 ${batch.added ?? '—'} 个 · 精确重复 ${batch.duplicates ?? 0} 个</small></div>`).join('') || '<p class="muted">尚无生成批次。</p>';
    const files = await api(`projects/${projectId}/files`);
    if (projectId !== selected) return;
    element('files').innerHTML = files.map(file => `<a href="${artifactUrl(projectId, file)}">${esc(file)}</a>`).join('') || '<p class="muted">尚无产物。</p>';
    syncActionButtons();
  } finally { refreshPending = false; }
}

function openSettings() {
  element('mode').value = settings.mode;
  element('repairs').value = settings.repairs;
  element('baseUrl').value = settings.llm.base_url;
  element('modelName').value = settings.llm.model;
  element('temperature').value = settings.llm.temperature;
  element('llmTimeout').value = settings.llm.timeout;
  element('apiKey').value = '';
  element('clearKey').checked = false;
  element('tools').value = JSON.stringify(settings.tools, null, 2);
  element('settings').showModal();
}

element('newButton').onclick = () => element('newProject').showModal();
element('cancelNew').onclick = () => element('newProject').close();
element('newForm').onsubmit = handleAction(async event => {
  event.preventDefault();
  await submitOnce(async () => {
    const project = await api('projects', {title: element('newTitle').value});
    selected = project.id;
    history.replaceState(null, '', `#${selected}`);
    element('newProject').close();
    element('newTitle').value = '';
    await loadProjects();
    await refreshProject();
  });
});
element('generateButton').onclick = handleAction(() => submitOnce(async () => {
  const request = element('intent').value.trim();
  const rules = [...element('rules').querySelectorAll('input:checked')].map(input => input.value);
  if (!request) throw new Error('请先填写本次验证需求。');
  if (!rules.length) throw new Error('请至少选择一个泛化规则。');
  await api(`projects/${selected}/generate`, {
    request, rules, limit: Number(element('limit').value),
    plan_only: element('planOnly').checked, unchanged: element('unchanged').checked,
  });
  notify('生成批次已提交。请在测试点和批次区域查看进度。');
  await refreshProject();
}));
element('executeButton').onclick = handleAction(() => submitOnce(async () => {
  const result = await api(`projects/${selected}/execute`, {});
  notify(`已排队 ${result.queued} 个 task。`);
  await refreshProject();
}));
element('refreshButton').onclick = handleAction(refreshProject);
element('upload').onchange = handleAction(async () => {
  const file = element('upload').files[0];
  if (!file) return;
  const form = new FormData();
  form.append('file', file);
  const response = await fetch(`/api/projects/${selected}/reference`, {method: 'POST', body: form});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  notify('参考模型已保存；后续批次将引用此版本。');
  await refreshProject();
});
element('settingsButton').onclick = handleAction(async () => { settings = await api('settings'); openSettings(); });
element('closeSettings').onclick = () => element('settings').close();
element('settingsForm').onsubmit = handleAction(async event => {
  event.preventDefault();
  let tools;
  try { tools = JSON.parse(element('tools').value); }
  catch { throw new Error('工具配置 JSON 格式有误，请检查括号、引号和逗号。'); }
  const config = {...settings, mode: element('mode').value, repairs: Number(element('repairs').value),
    clear_api_key: element('clearKey').checked, tools,
    llm: {...settings.llm, base_url: element('baseUrl').value, model: element('modelName').value,
      api_key: element('apiKey').value, temperature: Number(element('temperature').value), timeout: Number(element('llmTimeout').value)},
  };
  await api('settings', config, 'PUT');
  settings = await api('settings');
  element('apiKey').value = '';
  element('settings').close();
  notify('配置已保存，新批次生效。');
  await refreshProject();
});

async function initialize() {
  settings = await api('settings');
  const rules = await api('rules');
  element('rules').innerHTML = rules.map(rule => `<label title="${esc(rule.hint)}"><input type="checkbox" value="${esc(rule.id)}" checked> ${esc(rule.title)}</label>`).join('');
  if (/^[a-f0-9]{32}$/.test(location.hash.slice(1))) selected = location.hash.slice(1);
  await loadProjects();
  await refreshProject();
}

initialize().catch(error => notify(error.message, true));
setInterval(() => {
  if (selected && !document.hidden) refreshProject().catch(error => notify(error.message, true));
}, 4000);
