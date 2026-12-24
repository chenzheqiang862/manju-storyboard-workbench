/* Read-only audit: results are observations, not edits or a quality score. */
const storyboardAudit = (() => {
  let contextId = null, generation = 0, result = null, resultSignature = null, running = false;
  const labels = { error: "明确冲突", warning: "风险提示", review: "待人工确认" };
  const sec = n => n == null ? "未指定" : `${Number(n).toFixed(1)} 秒`;
  function signature() {
    const seg = getCurrentSegment();
    const episode = getCurrentEpisode();
    const neighbors = episode?.segments || [];
    const i = neighbors.findIndex(s => s.id === seg?.id);
    return JSON.stringify([seg?.id, seg?.source_text, seg?.dialogue_lines, seg?.shots, seg?.timing_mode,
      neighbors[i-1]?.shots?.at(-1), neighbors[i+1]?.shots?.[0], $("auditDuration").value]);
  }
  function invalidate(message) {
    ++generation;
    result = resultSignature = null;
    running = false;
    $("auditResults").replaceChildren();
    $("auditStatus").textContent = message;
    setButtons();
  }
  function setButtons() {
    const available = Boolean(getCurrentSegment());
    $("btnAuditLocal").disabled = !available || running;
    $("btnAuditModel").disabled = !available || running || !state.llmStatus?.configured;
    $("btnAuditModel").title = state.llmStatus?.configured ? "发送本段和相邻边界镜头给已配置模型" : "请先配置模型；本地审查仍可用";
  }
  function card(f, index, model) {
    const title = `${f.shot_code ? `镜${f.shot_code} · ` : ""}${f.title}`;
    const locks = f.locked ? " · 已锁整镜" : f.locked_fields?.length ? " · 有字段锁定" : "";
    return `<article class="audit-card audit-${escapeHtml(f.severity)}" data-audit-severity="${escapeHtml(f.severity)}">
      <div class="audit-card-head"><span class="audit-tag">${escapeHtml(model ? "AI 待确认" : labels[f.severity])}</span><span class="hint-text">${escapeHtml(f.category + locks)}</span></div>
      <h3>${escapeHtml(title)}</h3><p>${escapeHtml(f.message)}</p>
      ${f.evidence?.length ? `<details><summary>查看文字依据</summary>${f.evidence.map(e => `<blockquote><strong>${escapeHtml(e.label)}：</strong>${escapeHtml(e.quote)}</blockquote>`).join("")}</details>` : ""}
      <p class="audit-suggestion"><strong>修改建议：</strong>${escapeHtml(f.suggestion)}</p>
      ${f.shot_id ? `<button type="button" class="btn btn-xs btn-ghost audit-locate" data-index="${index}" data-model="${model ? "1" : "0"}">定位到单镜精修</button>` : ""}
    </article>`;
  }
  function render() {
    if (!result) return;
    const t = result.timing, counts = result.counts;
    $("auditResults").innerHTML = `<section class="audit-summary tool-card">
      <div class="audit-metrics"><div><strong>${escapeHtml(sec(t.estimated))}</strong><span>现有分镜估时</span></div><div><strong>${escapeHtml(sec(t.target))}</strong><span>目标时长</span></div><div><strong>${escapeHtml(sec(t.voice_min))}</strong><span>口播 / 实测音频</span></div></div>
      <p class="hint-text">${t.shot_count} 个镜头 · ${t.measured_shots} 镜已录入实测音频${t.source_duration == null ? "" : ` · 原文时间轴 ${escapeHtml(sec(t.source_duration))}`}</p>
      <div class="audit-totals"><span class="audit-total-error">明确冲突 ${counts.error}</span><span class="audit-total-warning">风险提示 ${counts.warning}</span><span>待确认 ${counts.review}</span></div>
      <label class="audit-label">筛选规则结果<select id="auditSeverity" class="text-input"><option value="all">全部</option><option value="error">明确冲突</option><option value="warning">风险提示</option><option value="review">待人工确认</option></select></label>
      <p class="hint-text">${escapeHtml(result.limitations)}</p></section>
      <div id="auditLocalCards">${result.findings.length ? result.findings.map((f,i)=>card(f,i,false)).join("") : '<div class="info-box">没有发现规则可识别的冲突；这不代表分镜或成片已经通过人工审查。</div>'}</div>
      ${result.model_reviewed ? `<section class="tool-card"><h3>AI 深度审查（${escapeHtml(result.model_used)}）</h3><p class="hint-text">模型建议仅供核对，文字依据已校验，不代表判断正确。</p></section>${result.model_findings.length ? result.model_findings.map((f,i)=>card(f,i,true)).join("") : '<p class="hint-text">模型未返回可验证的具体疑点；仍需人工核对。</p>'}` : ""}`;
    $("auditSeverity").addEventListener("change", () => {
      const filter = $("auditSeverity").value;
      $("auditLocalCards").querySelectorAll("[data-audit-severity]").forEach(el => el.hidden = filter !== "all" && el.dataset.auditSeverity !== filter);
    });
    $("auditResults").querySelectorAll(".audit-locate").forEach(btn => btn.addEventListener("click", () => {
      if (!result || signature() !== resultSignature) { invalidate("分镜已变化，请重新审查。"); return; }
      const items = btn.dataset.model === "1" ? result.model_findings : result.findings;
      const finding = items[Number(btn.dataset.index)];
      if (getCurrentSegment()?.shots?.some(s => s.id === finding?.shot_id)) selectShot(finding.shot_id, true);
    }));
  }
  async function run(mode) {
    const seg = getCurrentSegment();
    if (!seg || running) return;
    const raw = $("auditDuration").value.trim(), duration = raw === "" ? null : Number(raw);
    if (duration != null && (!Number.isFinite(duration) || duration < .5 || duration > 90 || Math.abs(duration*10 - Math.round(duration*10)) > 1e-8)) {
      invalidate("请输入 0.5–90 秒，最多一位小数，或留空采用原文时间轴。"); return;
    }
    const request = ++generation;
    running = true; setButtons();
    $("auditStatus").textContent = mode === "model" ? "正在请求配置模型进行深度审查…" : "正在读取当前分镜并执行本地检查…";
    $("auditResults").replaceChildren();
    try {
      await flushAllPendingShotSaves();
      if (request !== generation || state.cursor.segmentId !== seg.id) return;
      const currentSignature = signature();
      const data = await api("/api/storyboard-audit", {method:"POST", body:JSON.stringify({project_id:state.activeProject.id, segment_id:seg.id, duration, mode, confirm_model_transfer:mode === "model"})});
      if (request !== generation || state.cursor.segmentId !== seg.id) return;
      if (currentSignature !== signature()) { invalidate("审查期间分镜已变化，请重新审查。"); return; }
      result = data; resultSignature = currentSignature;
      $("auditStatus").textContent = "审查完成 · 当前分镜未被修改。";
      render();
    } catch (err) {
      if (request === generation) { result = resultSignature = null; $("auditStatus").textContent = `审查失败：${err.message}。可重新执行本地规则审查。`; }
    } finally {
      if (request === generation) { running = false; setButtons(); }
    }
  }
  function onContext() {
    if (state.activeTab !== "audit") return;
    const id = getCurrentSegment()?.id ?? null;
    if (id !== contextId) {
      contextId = id;
      $("auditDuration").value = "";
      invalidate(id ? "请选择本地规则审查或 AI 深度审查。" : "请先选择段落。");
    } else if (result && resultSignature !== signature()) invalidate("分镜已变化，请重新审查。");
    setButtons();
  }
  function bind() {
    $("btnAuditLocal").addEventListener("click", () => run("local"));
    $("btnAuditModel").addEventListener("click", () => run("model"));
    $("auditDuration").addEventListener("input", () => invalidate("目标时长已变化，请重新审查。"));
  }
  return { onContext, bind };
})();
