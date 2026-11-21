/* Pure presentation helpers. Keep domain status values unchanged. */
export const STATUS_LABELS = {
  planned: ['待执行计划', 'neutral'], queued: ['已排队', 'neutral'],
  planning: ['正在生成计划', 'progress'], running: ['执行中', 'progress'],
  completed: ['执行已完成', 'neutral'], interrupted: ['执行已中断', 'warning'],
  cancelled: ['已取消', 'neutral'], failed: ['执行失败', 'failure'],
  passed: ['检查通过', 'success'], conversion_passed: ['模型转换通过', 'success'],
  conversion_rejected: ['转换被拒绝', 'failure'], tool_failed: ['工具执行失败', 'failure'],
  tool_crash: ['工具异常退出', 'failure'], timeout: ['执行超时', 'warning'],
  invalid_model: ['生成模型无效', 'failure'], reference_failed: ['参考推理失败', 'failure'],
  accuracy_failed: ['精度未通过', 'failure'], environment_error: ['环境错误', 'failure'],
  execution_error: ['执行错误', 'failure'], adapter_error: ['适配器错误', 'failure'],
  skipped: ['已跳过', 'neutral'], not_run: ['未执行', 'neutral'],
  not_configured: ['尚未配置', 'warning'], adapter_unsupported: ['适配器暂不支持', 'warning'],
};

export function statusView(value) {
  const raw = String(value ?? 'unknown');
  const [label, tone] = STATUS_LABELS[raw] ?? [raw, 'neutral'];
  return {raw, label, tone};
}

export function stageLabel(value) {
  const labels = {
    plan: '计划', generation: '模型生成', onnx_check: 'ONNX 检查',
    inputs: '输入数据准备', reference: '参考推理', analysis: '日志分析', finished: '流程收尾',
  };
  if (String(value).startsWith('tool:')) return `验证工具：${String(value).slice(5)}`;
  return labels[value] ?? String(value ?? '计划');
}

export function assessmentView(value) {
  return {
    suspected: {label: '疑似软件缺陷', tone: 'warning'},
    unlikely: {label: '未发现缺陷迹象', tone: 'neutral'},
    inconclusive: {label: '证据不足，需进一步判断', tone: 'neutral'},
  }[value] ?? {label: String(value ?? '尚无分析结论'), tone: 'neutral'};
}

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
}

export function artifactUrl(projectId, file) {
  const parts = String(file).replace(/\\/g, '/').split('/');
  if (!parts.length || parts.some(part => !part || part === '.' || part === '..')) {
    throw new Error('无效产物相对路径');
  }
  return `/api/projects/${encodeURIComponent(projectId)}/files/${parts.map(encodeURIComponent).join('/')}`;
}

export function campaignState(project) {
  const tasks = project.tasks ?? [];
  const busy = (project.batches ?? []).some(batch => ['planning', 'queued'].includes(batch.status))
    || tasks.some(task => ['running', 'queued'].includes(task.status));
  return {busy, plannedCount: tasks.filter(task => task.status === 'planned').length};
}
