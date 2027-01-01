const $ = id => document.getElementById(id);
let modelReady = false;
let activeJob = null;
let displayedJob = null;
let inspectedFlowNode = null;
const flowNodes = [...document.querySelectorAll('[data-node]')];
const demos = [...document.querySelectorAll('[data-demo]')];
const nodeDescriptions = Object.fromEntries(flowNodes.map(node => [node.dataset.node,node.querySelector('.node-detail').textContent]));
const statuses = {queued:'排队中',running:'运行中',finished:'流程结束',failed:'运行失败',completed:'已完成',partial:'部分完成',needs_review:'需要复核'};
const label = value => statuses[value] || value || '—';
Object.assign(statuses, {paused:'已暂停', interrupted:'已中断',budget_exhausted:'已达预算上限'});
const stopped = job => ['finished','failed','paused','interrupted'].includes(job.status);
const backendName = backend => backend === 'docker' ? 'Docker 容器' : '本机执行';
async function request(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) throw Object.assign(new Error(body.error || `请求失败 (${response.status})`), {status:response.status});
  return body;
}
function part(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  return element;
}
function renderEvidence(summary) {
  const rounds = (summary.round_details || []).filter(item => item.quality?.evidence_verified && item.quality.matrix);
  $('matrix-panel').hidden = !rounds.length;
  $('matrices').replaceChildren(...rounds.map(({round,quality}) => {
    const matrix = quality.matrix;
    const box = part('article','matrix','');
    box.append(part('strong','matrix-title',`第 ${round} 轮 · ${matrix.covered}/${matrix.total} 有证据（${matrix.percent}%）`));
    for (const row of matrix.rows) {
      const detail = part('details','matrix-row','');
      const label = part('summary','matrix-label','');
      const state = {covered:'有证据',missing:'缺失',uncertain:'待复核'}[row.status];
      label.append(part('span','matrix-status ' + row.status,state),part('span','',row.requirement_id + ' · ' + row.requirement));
      detail.append(label);
      if (row.status === 'covered') {
        detail.append(part('div','muted',`场景 ${row.scenario_ids.join('、')} · ${row.test} · 第 ${row.line} 行`),
          part('pre','',row.assertion));
      } else {
        detail.append(part('div','muted',row.finding_id + ' · ' + row.description));
        detail.open = true;
      }
      box.append(detail);
    }
    return box;
  }));
  const diffs = summary.test_diffs || [];
  $('diff-panel').hidden = !diffs.length;
  $('diffs').replaceChildren(...diffs.map(change => {
    const block = part('details','test-diff','');
    block.open = true;
    const feedback = (summary.messages || []).find(item => item.consumer_round === change.to_round &&
      item.source_round === change.from_round && item.consumed && item.consumer_node === 'test_generation');
    const reason = {execution_feedback:'执行反馈',quality_feedback:'质量反馈'}[feedback?.type];
    const heading = part('summary','',`第 ${change.from_round} → ${change.to_round} 轮${reason ? ' · ' + reason : ''}`);
    block.append(heading);
    if (!change.available || !change.lines.length) {
      block.append(part('p','muted',change.available ? '两轮代码行相同' : '缺少可比较的候选代码'));
    } else {
      heading.append(part('span','delta-add',' ＋' + change.added),part('span','delta-remove',' −' + change.removed));
      const code = part('pre','patch','');
      for (const line of change.lines) {
        const kind = ({'+':'add','-':'remove','@':'range'})[line[0]] || 'same';
        code.append(part('span',kind,line + '\n'));
      }
      block.append(code);
    }
    return block;
  }));
}
function render(job) {
  if (displayedJob?.id !== job.id) inspectedFlowNode = null;
  displayedJob = job;
  renderFlow(job);
  $('job-status').textContent = label(job.status);
  $('output-dir').textContent = job.outputDir;
  $('request-error').textContent = job.error || '';
  const state = job.state || {};
  const summary = job.summary || {};
  const mode = state.config?.mode || summary.mode || job.mode;
  const backend = backendName(state.config?.backend || summary.backend || job.backend);
  $('run-mode').textContent = mode === 'offline' ? '离线演示 · 固定模型回复 · ' + backend
    : mode === 'real' ? '自定义任务 · DeepSeek · ' + backend : '';
  $('pause').hidden = stopped(job);
  $('pause').disabled = Boolean(job.pauseRequested);
  $('resume').hidden = !job.resumable;
  $('resume').disabled = mode === 'real' && !modelReady;
  $('resume-hint').textContent = job.pauseRequested ? '已请求暂停，正在等待当前节点完成。'
    : job.resumable ? (mode === 'real' ? '恢复将使用原模型，未记录结果的请求可能重新计费。' : '从已保存的进度继续，已完成节点不会重复执行。')
    : ['paused','interrupted'].includes(job.status) ? '此记录没有可用的恢复信息。' : '';
  const budget = summary.budgets;
  const titles = {repair:'测试修复',coverage:'覆盖补充',quality:'质量补测',model_calls:'模型调用'};
  $('budget-result').textContent = budget ? ['repair','coverage','quality'].map(key =>
    titles[key] + ' ' + budget.used[key] + '/' + budget.limits[key]).join(' · ') +
    ' · 模型调用 ' + (budget.model_calls ?? '未知') + '/' + budget.max_model_calls +
    (budget.blocked ? ' · 已达上限 ' + titles[budget.blocked] : '') : '';
  if (job.error === 'docker_unavailable') $('request-error').textContent = 'Docker 不可用，请检查引擎和 test-workflow-runner:1 镜像。';
  $('demo-inputs').hidden = mode !== 'offline' || !state.agent_state;
  $('demo-source').textContent = state.agent_state?.source_info?.source_code || '';
  $('demo-spec').textContent = state.agent_state?.behavior_specification || '';
  renderEvidence(summary);
  $('task-status').textContent = label(summary.task_status || state.task_status);
  $('stop-reason').textContent = summary.stop_reason || state.stop_reason || '—';
  $('selected-round').textContent = summary.selected_round || state.selected_round || '—';
  const requests = summary.model_usage ? summary.model_usage.total.external_requests
    : state.config?.quality_review_enabled ? null : summary.external_requests;
  $('calls').textContent = `${requests ?? '—'} / ${summary.pytest_processes ?? '—'}`;
  const qualityNames = {disabled:'未启用',not_run:'尚未审查',passed:'已批准',changes_requested:'仍有质量缺口',needs_review:'规格需复核',error:'审查错误',skipped:'未送审'};
  const qualityStatus = summary.quality_status || state.quality_status || (job.quality_review_enabled ? 'not_run' : 'disabled');
  const lastQuality = state.quality_assessments?.at(-1);
  const unresolved = summary.unresolved_findings || lastQuality?.decision.findings.filter(item => item.blocking) || [];
  const unresolvedRound = summary.unresolved_findings_round ?? (unresolved.length ? lastQuality?.round : null);
  const approvalLabel = value => value == null ? '未知 / 不适用' : value ? '是' : '否';
  $('quality-status').textContent = `质量审查：${qualityNames[qualityStatus] || qualityStatus} · ${summary.quality_stop_reason || state.quality_stop_reason || '—'} · 选中候选已批准：${approvalLabel(summary.selected_quality_approved)} · 最新候选已批准：${approvalLabel(summary.latest_quality_approved)} · 导出已批准：${approvalLabel(summary.exported_quality_approved)}`;
  $('quality-status').textContent += ` · 已记录未解决发现：${unresolved.length}${unresolvedRound ? `（来源第 ${unresolvedRound} 轮）` : ''}`;
  $('model-usage').replaceChildren(...Object.entries(summary.model_usage || {}).map(([name, usage]) => {
    const row = document.createElement('p'); row.className = 'muted';
    row.textContent = `${{generation:'生成',review:'审查',total:'合计'}[name]}：调用 ${usage.client_calls ?? '未知'} · 外部请求 ${usage.external_requests ?? '未知'}（已知 ${usage.known_external_requests}） · tokens ${usage.token_usage?.total_tokens ?? '未知'}（已知 ${usage.known_token_usage?.total_tokens ?? '未知'}）`;
    return row;
  }));
  const qualityRows = summary.round_details || (state.agent_state?.history || []).map(candidate => {
    const assessment = state.quality_assessments?.find(item => item.round === candidate.number);
    return {round:candidate.number,assessment:null,quality:{
      status:assessment ? {approve:'passed',request_revision:'changes_requested',request_review:'needs_review'}[assessment.decision.verdict]
        : !state.config?.quality_review_enabled ? 'disabled' : candidate.number < state.current_round ? 'skipped' : qualityStatus,
      reason:assessment?.decision.summary || state.quality_stop_reason,assessment}};
  });
  $('quality-details').replaceChildren(...qualityRows.map(row => {
    const card = document.createElement('article'); card.className = 'quality-card';
    const title = document.createElement('strong'), detail = document.createElement('p');
    const quality = row.quality || {status:'disabled',reason:'历史任务未启用审查'};
    title.textContent = `第 ${row.round} 轮 · 基础执行：${row.assessment?.task_status || '见执行事件'} · 质量：${qualityNames[quality.status] || quality.status}`;
    const decision = quality.assessment?.decision;
    const lines = [quality.reason || decision?.summary || '尚无审查记录'];
    for (const finding of decision?.findings || []) lines.push(`${finding.blocking ? '阻塞' : '建议'} · ${finding.category} · ${finding.target_functions.join(', ')}：${finding.description}\n规格：${finding.spec_quote || '—'}\n测试：${finding.test_code_quote || '—'}\n建议：${finding.suggested_case || '—'}`);
    for (const question of decision?.questions || []) lines.push(`规格问题：${question}`);
    for (const feedback of quality.feedback || []) lines.push(`${feedback.message_id}：第 ${feedback.source_round} 轮反馈 → ${feedback.consumed ? `第 ${feedback.consumer_round} 轮 ${feedback.consumer_node} 已消费` : '未消费'}`);
    if (quality.assessment) lines.push(`审查者：test_quality_review\n记录：${quality.assessment_path || `quality_reviews/${String(row.round).padStart(2,'0')}/assessment.json`}\n执行证据：${quality.assessment.execution_assessment.path}`);
    detail.textContent = lines.join('\n'); card.append(title, detail); return card;
  }));
  $('events').textContent = (job.events || []).map(e => `${e.seq}. [第 ${e.round ?? '—'} 轮] ${e.node || 'workflow'} · ${e.type}${e.duration_seconds == null ? '' : ` (${e.duration_seconds.toFixed(2)}s)`}`).join('\n') || '等待节点事件…';
  $('messages').textContent = job.messages?.length ? JSON.stringify(job.messages, null, 2) : '暂无消息';
  $('test-code').textContent = job.testCode || '暂无最终测试';
  $('report').textContent = job.reportMarkdown || '报告将在流程结束后生成';
  $('rounds').replaceChildren(...(summary.round_details || []).map(row => {
    const element = document.createElement('div'); element.className = 'round';
    const execution = row.execution;
    const coverage = row.coverage;
    const line = coverage?.line_percent == null ? '不可用' : `${coverage.line_percent}%`;
    const branch = coverage?.total_branches === 0 ? '不适用' : coverage?.branch_percent == null ? '不可用' : `${coverage.branch_percent}%`;
    element.textContent = `第 ${row.round} 轮 · ${execution ? `${execution.passed} 通过 / ${execution.failed} 失败 / ${execution.errors} 错误` : '未执行'} · 行覆盖 ${line} / 分支覆盖 ${branch} · ${row.assessment?.action || row.validation_error || '—'}`;
    return element;
  }));
  const names = {tests:'下载测试',source:'下载源码副本',report:'下载报告',summary:'下载摘要',state:'下载状态'};
  $('downloads').replaceChildren(...Object.entries(job.downloads || {}).map(([name, url]) => {
    const link = document.createElement('a'); link.href = url; link.textContent = names[name]; link.download = ''; return link;
  }));
}
function renderFlow(job) {
  const view = WorkflowView.derive(job);
  $('flow-round').textContent = view.round ? `第 ${view.round} / ${job.state?.config?.max_rounds || $('max-rounds').value} 轮` : label(job.status);
  $('flow-progress').textContent = view.active.length ? `当前：${view.active.map(id => WorkflowView.nodeNames[id]).join('、')}`
    : ['paused','interrupted'].includes(job.status) ? label(job.status)
    : ['finished','failed'].includes(job.status) ? `流程已结束 · ${label(job.summary?.task_status || job.state?.task_status || job.status)}` : '等待节点启动';
  const selected = inspectedFlowNode || view.active[0] || (['finished','failed'].includes(job.status) ? 'end' : 'input');
  for (const element of flowNodes) {
    const id = element.dataset.node, node = view.nodes[id];
    element.dataset.status = node.status;
    element.querySelector('.node-state').textContent = WorkflowView.statusNames[node.status];
    element.querySelector('.node-detail').textContent = node.detail || nodeDescriptions[id];
    element.classList.toggle('is-selected', id === selected);
    element.setAttribute('aria-pressed', String(id === selected));
    if (node.status === 'running') element.setAttribute('aria-current','step');
    else element.removeAttribute('aria-current');
  }
  for (const edge of document.querySelectorAll('[data-edge]')) edge.classList.toggle('is-traversed',view.edges.includes(edge.dataset.edge));
  $('flow-route').textContent = `路由：${view.routeText} · 事件 #${view.eventSequence}`;
  $('flow-evidence-title').textContent = `${WorkflowView.nodeNames[selected]} · ${WorkflowView.statusNames[view.nodes[selected].status]}`;
  const events = (job.events || []).filter(event => selected === 'end' ? ['workflow_stopped','workflow_finished','workflow_error'].includes(event.type)
    : selected === 'input' ? event.type === 'workflow_started' : event.node === selected && event.round === view.round);
  const related = view.messages.filter(message => selected === 'feedback' ? ['execution_feedback','quality_feedback'].includes(message.type)
    : message.sender === selected || message.receiver === selected).slice(-2);
  const evidence = events.slice(-3).map(event => `#${event.seq} ${event.type}${event.round ? ` · 第 ${event.round} 轮` : ''}${event.error_code ? ` · ${event.error_code}` : ''}${event.duration_seconds == null ? '' : ` · ${event.duration_seconds.toFixed(2)} 秒`}${event.result_path ? `\n产物：${event.result_path}` : ''}`);
  evidence.push(...related.map(message => `${message.message_id} · 候选 ${message.payload.candidate_id} · ${message.consumed ? '已消费' : '待消费'}`));
  $('flow-evidence').textContent = evidence.join('\n') || '该节点暂无执行证据。';
  $('handoff-count').textContent = `${view.messages.length} 条消息 · 反馈 ${view.consumedFeedback} / ${view.feedbackCount} 已消费`;
  $('handoffs').replaceChildren(...view.messages.map(message => {
    const row = document.createElement('article'); row.className = 'handoff';
    const title = document.createElement('strong');
    title.textContent = `${WorkflowView.nodeNames[message.sender] || message.sender} → ${WorkflowView.nodeNames[message.receiver] || message.receiver}`;
    const status = document.createElement('span'); status.className = 'badge'; status.textContent = message.consumed ? '已消费' : '待消费';
    const detail = document.createElement('p'); detail.className = 'muted';
    const messageType = {execution_feedback:'执行反馈',quality_feedback:'质量反馈',review_ready:'送审交接',candidate_ready:'候选交接'}[message.type] || message.type;
    detail.textContent = `第 ${message.round} 轮 · ${messageType} · ${message.payload.candidate_id}\n${message.payload.reason || ''}`;
    row.append(title,status,detail); return row;
  }));
}
for (const node of flowNodes) node.addEventListener('click', () => {
  inspectedFlowNode = node.dataset.node;
  renderFlow(displayedJob || {});
});
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
async function poll(identity) {
  let failures = 0;
  while (true) {
    try {
      const job = await request(`/api/runs/${identity}`);
      render(job);
      failures = 0;
      if (stopped(job)) return;
    } catch (error) {
      if (error.status === 404 || ++failures >= 5) {
        sessionStorage.removeItem('workflowJob');
        throw error;
      }
      $('request-error').textContent = `${error.message}；正在重试读取任务状态…`;
    }
    await delay(1200);
  }
}
function controls(busy) {
  $('submit').disabled = busy || !modelReady;
  $('docker').disabled = busy;
  for (const button of demos) button.disabled = busy;
}
async function loadHistory() {
  try {
    const {runs} = await request('/api/runs');
    const rows = runs.map(row => {
      const date = new Date(row.started_at).toLocaleString('zh-CN',{hour12:false});
      const item = part('button','history-item',date + ' · ' + (row.mode === 'real' ? 'DeepSeek' : '离线演示') + ' · ' + backendName(row.backend));
      item.type = 'button';
      item.disabled = Boolean(activeJob);
      item.append(part('small','',row.id.slice(0,8) + ' · 第 ' + row.round + ' 轮 · ' +
        label(row.task_status || row.status) + (row.resumable ? ' · 可继续' : '')));
      item.addEventListener('click', () => openHistory(row.id));
      return item;
    });
    $('history-list').replaceChildren(...(rows.length ? rows : [part('p','muted','尚无已保存的任务。')]));
  } catch (error) { $('request-error').textContent = error.message; }
}
const command = (id, name) => request('/api/runs/' + id + '/' + name,
  {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
async function openHistory(id, resume=false) {
  if (activeJob) return;
  activeJob = id;
  controls(true);
  try {
    if (resume) await command(id,'resume');
    sessionStorage.setItem('workflowJob',id);
    await poll(id);
  } catch (error) { $('request-error').textContent = error.message; }
  finally {
    activeJob = null; controls(false);
    if ($('history-panel').open) await loadHistory();
  }
}
$('history-panel').addEventListener('toggle', () => { if ($('history-panel').open) return loadHistory(); });
$('refresh-history').addEventListener('click', loadHistory);
$('pause').addEventListener('click', async () => {
  if (!activeJob || activeJob !== displayedJob?.id) return;
  $('pause').disabled = true;
  try { await command(activeJob,'pause'); }
  catch (error) { $('request-error').textContent = error.message; $('pause').disabled = false; }
});
$('resume').addEventListener('click', () => openHistory(displayedJob.id,true));
$('docker').addEventListener('change', () => { $('backend-note').hidden = !$('docker').checked; });
async function launch(payload) {
  if (activeJob || (!payload.demo && !modelReady)) return;
  activeJob = 'submitting';
  if ($('docker').checked) payload.backend = 'docker';
  controls(true);
  $('request-error').textContent = '';
  try {
    const job = await request('/api/runs', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    activeJob = job.id;
    render({...job,mode:payload.demo ? 'offline' : 'real',backend:payload.backend,events:[],messages:[],outputDir:'正在创建任务目录…'});
    sessionStorage.setItem('workflowJob', activeJob);
    await poll(activeJob);
  } catch (error) { $('request-error').textContent = error.message; }
  finally { activeJob = null; controls(false); if ($('history-panel').open) await loadHistory(); }
}
for (const button of demos) button.addEventListener('click', () => launch({demo:button.dataset.demo}));
$('run-form').addEventListener('submit', event => {
  event.preventDefault();
  return launch({source:$('source').value, spec:$('spec').value,
    max_rounds:Number($('max-rounds').value), timeout:Number($('timeout').value),
    max_model_calls:Number($('budget-model').value),
    feedback_budget:Object.fromEntries(['repair','coverage','quality'].map(key=>[key,Number($('budget-' + key).value)])),
    quality_review_enabled:$('quality-review').checked});
});
async function init() {
  try {
    const bootstrap = await request('/api/bootstrap');
    const config = bootstrap.config;
    modelReady = config.ready;
    $('config-status').textContent = config.ready ? `DeepSeek · ${config.model}` : 'DeepSeek 未配置';
    if (!modelReady) $('model-hint').textContent = '自定义任务需先配置 .env，离线演示可直接运行。';
    $('max-rounds').value = config.max_rounds;
    $('timeout').value = config.timeout;
    $('quality-review').checked = config.quality_review_enabled ?? false;
    const previous = sessionStorage.getItem('workflowJob');
    if (previous) {
      try {
        const job = await request(`/api/runs/${previous}`); render(job);
        if (!stopped(job)) { activeJob = previous; await poll(previous); }
      } catch { sessionStorage.removeItem('workflowJob'); }
    }
  } catch (error) { $('request-error').textContent = error.message; }
  finally { activeJob = null; controls(false); }
}
init();
