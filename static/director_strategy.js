/* Narrative directing strategies: advisory previews, never auto-adopted. */
const directorStrategy = (() => {
  let catalogPromise = null;
  let contextId = null;
  let requestVersion = 0;
  const selections = new Map();

  const sec = (n) => Number.isInteger(n) ? String(n) : Number(n).toFixed(1);

  function loadCatalog() {
    if (!catalogPromise) {
      catalogPromise = api("/api/director-strategy/catalog").then((catalog) => {
        for (const [id, entries] of [["directorStage", catalog.stages], ["directorScene", catalog.scenes]]) {
          const select = $(id);
          const previous = select.value;
          select.replaceChildren(...entries.map((entry) => {
            const option = document.createElement("option");
            option.value = entry.id;
            option.textContent = entry.label;
            return option;
          }));
          if (entries.some((entry) => entry.id === previous)) select.value = previous;
        }
      }).catch((error) => {
        catalogPromise = null;
        throw error;
      });
    }
    return catalogPromise;
  }

  function renderPlanSelection() {
    const host = $("directorPlanSelection");
    const selection = selections.get(state.cursor.segmentId);
    host.classList.toggle("hidden", !selection);
    if (!selection) {
      host.replaceChildren();
      return;
    }
    host.innerHTML = `<div><strong>已选策略：${escapeHtml(selection.name)}</strong>
      <span class="hint-text"> · ${escapeHtml(selection.duration)}秒参考</span></div>
      <p class="hint-text">AI 搭配将参考此策略；离线搭配仍按已有景别规则生成，不保证逐拍实现。候选须人工采用。</p>
      <div class="tool-row"><button type="button" class="btn btn-xs" id="btnChangeDirectorStrategy">更换</button>
      <button type="button" class="btn btn-xs btn-ghost" id="btnClearDirectorStrategy">取消使用</button></div>`;
    $("btnChangeDirectorStrategy").addEventListener("click", () => activateTab("director"));
    $("btnClearDirectorStrategy").addEventListener("click", () => {
      selections.delete(state.cursor.segmentId);
      renderPlanSelection();
    });
  }

  function displayResults(data, segmentId) {
    const result = $("directorRecommendations");
    const aux = new Set();
    const timingWarning = data.voice_seconds > data.duration
      ? `<p class="director-warning">已有镜头的对白 / 实测音频约 ${sec(data.voice_seconds)} 秒，已超过目标时长。请调整时长或分段，保留原台词。</p>`
      : data.current_seconds > data.duration
        ? `<p class="director-warning">现有镜头规则估时 ${sec(data.current_seconds)} 秒，超过目标，节奏仅供参考。</p>` : "";
    const path = data.emotion_path || [];
    const sourceWarning = data.source_duration != null && Math.abs(data.source_duration - data.duration) > 0.01
      ? `<div class="director-warning">原文时间轴合计 ${sec(data.source_duration)} 秒，与目标不同。不会自动拉伸时间轴。<button type="button" class="btn btn-xs btn-primary" id="btnDirectorSourceDuration">使用原文 ${sec(data.source_duration)} 秒</button></div>` : "";
    const emotional = path.length
      ? `<section class="director-card director-emotion"><h3>原文情绪路径</h3><p class="hint-text">根据时间段内的文字线索推断；不是观众留存预测。</p>
        <ol class="director-beats">${path.map(p => `<li><div class="director-beat-time">${sec(p.start)}–${sec(p.end)}秒</div><div><strong>${escapeHtml(p.title)} · ${escapeHtml(p.emotion)}</strong><div class="hint-text">${escapeHtml(p.strategy)}${p.matched ? "" : " · 需人工确认"}</div>${p.evidence.length ? `<div class="hint-text">线索：${p.evidence.map(e=>escapeHtml(e.quote)).join("；")}</div>` : ""}</div></li>`).join("")}</ol></section>`
      : data.emotion ? `<section class="director-card director-emotion"><h3>情绪线索：${escapeHtml(data.emotion.label)}</h3><p class="hint-text">${data.emotion.evidence.map(e=>escapeHtml(e.quote)).join("；")}（仅文字线索，非完整语义判断）</p></section>` : "";
    const sceneCandidates = (data.scene_candidates || []).map(s=>escapeHtml(s.label)).join(" · ");
    result.innerHTML = `${timingWarning}${sourceWarning}${emotional}
      ${sceneCandidates ? `<p class="hint-text">同时出现的场景线索：${sceneCandidates}</p>` : ""}
      <div class="director-combine-note hint-text">将最多两项拍法勾为辅助策略，再点击主策略的「用于双方案搭配」。辅助策略不额外分配整段时长。<span id="directorAuxCount">已选 0/2</span></div>
      <p class="hint-text director-result-note">${data.has_scene_match ? "优先显示与所选场景匹配的策略。" : "当前阶段没有明确场景匹配，以下为可选策略；请自行判断。"}节奏是可调整的示意，并非实际镜头或留存预测。</p>
      ${data.recommendations.map((rec, index) => `<article class="director-card${index === 0 && data.has_scene_match ? " director-card-match" : ""}">
        <div class="director-card-head"><h3>${escapeHtml(rec.name)}</h3>
          ${rec.scene_match ? '<span class="badge badge-green">场景匹配</span>' : ''}
        </div>
        <p class="director-goal">${escapeHtml(rec.goal)}</p>
        <p class="hint-text"><strong>为什么这样拍：</strong>${escapeHtml(rec.why)}</p>
        ${rec.evidence.length ? `<details class="director-evidence"><summary>查看匹配线索</summary><ul>${rec.evidence.map((e) => `<li>${escapeHtml(e.field)}：「${escapeHtml(e.quote)}」</li>`).join("")}</ul></details>` : ""}
        <div class="director-timeline" aria-label="节奏示意">
          ${rec.beats.map((beat) => `<div class="director-timeline-part" style="flex-grow:${Math.max(0.1, beat.end - beat.start)}"></div>`).join("")}
        </div>
        <ol class="director-beats">
          ${rec.beats.map((beat) => `<li><div class="director-beat-time">${sec(beat.start)}–${sec(beat.end)}秒</div><div>${beat.phase ? `<div class="hint-text">${escapeHtml(beat.phase)}</div>` : ""}<strong>${escapeHtml(beat.size)}</strong><br>${escapeHtml(beat.direction)}<div class="hint-text">${escapeHtml(beat.purpose)}</div></div></li>`).join("")}
        </ol>
        <p class="director-caution"><strong>适用边界：</strong>${escapeHtml(rec.caution)}</p>
        <div class="tool-row director-card-actions"><button type="button" class="btn btn-primary btn-xs btn-use-director" data-strategy-id="${escapeHtml(rec.id)}">用于双方案搭配</button>
        ${rec.id !== "timed_sequence" ? `<label class="director-aux-label"><input type="checkbox" class="director-aux" value="${escapeHtml(rec.id)}" /> 作为辅助策略</label>` : ""}</div>
      </article>`).join("")}`;
    $("btnDirectorSourceDuration")?.addEventListener("click", () => {
      $("directorDuration").value = String(data.source_duration);
      $("directorStage").value = "auto";
      $("directorScene").value = "auto";
      requestRecommendations();
    });
    result.querySelectorAll(".director-aux").forEach(box => {
      box.addEventListener("change", () => {
        if (box.checked && aux.size >= 2) { box.checked = false; return; }
        if (box.checked) aux.add(box.value); else aux.delete(box.value);
        $("directorAuxCount").textContent = `已选 ${aux.size}/2`;
        result.querySelectorAll(".director-aux").forEach(other => { other.disabled = !other.checked && aux.size >= 2; });
      });
    });
    result.querySelectorAll(".btn-use-director").forEach((button) => {
      button.addEventListener("click", () => {
        if (state.cursor.segmentId !== segmentId) return;
        const rec = data.recommendations.find((item) => item.id === button.dataset.strategyId);
        if (!rec) return;
        const auxiliary = [...aux].filter(id => id !== rec.id);
        const name = [rec.name, ...auxiliary.map(id=>data.recommendations.find(item=>item.id===id)?.name).filter(Boolean)].join(" ＋ ");
        selections.set(segmentId, { id: rec.id, name, duration: data.duration, auxiliary });
        renderPlanSelection();
        activateTab("plans");
      });
    });
  }

  async function requestRecommendations() {
    const seg = getCurrentSegment();
    const btn = $("btnDirectorRecommend");
    const meta = $("directorResultMeta");
    const results = $("directorRecommendations");
    const version = ++requestVersion;
    if (!seg) {
      meta.textContent = "请先选择段落。";
      results.replaceChildren();
      btn.disabled = true;
      return;
    }
    const duration = Number($("directorDuration").value);
    if (!Number.isFinite(duration) || duration < 0.5 || duration > 90 || Math.abs(duration*10 - Math.round(duration*10)) > 1e-8) {
      meta.textContent = "请输入 0.5–90 秒，最多一位小数。";
      results.replaceChildren();
      btn.disabled = false;
      return;
    }
    btn.disabled = true;
    meta.textContent = "正在读取本段线索…";
    results.replaceChildren();
    try {
      await loadCatalog();
      await flushAllPendingShotSaves();
      if (version !== requestVersion || state.cursor.segmentId !== seg.id) return;
      const data = await api("/api/director-strategy/recommend", {
        method: "POST",
        body: JSON.stringify({
          project_id: state.activeProject.id, segment_id: seg.id,
          stage: $("directorStage").value, scene: $("directorScene").value, duration,
        }),
      });
      if (version !== requestVersion || state.cursor.segmentId !== seg.id) return;
      meta.textContent = `${data.stage_label} · ${data.scene_label} · ${data.duration}秒\n${data.stage_reason} 场景：${data.scene_reason}。`;
      displayResults(data, seg.id);
    } catch (error) {
      if (version === requestVersion) meta.textContent = `推荐失败：${error.message}`;
    } finally {
      if (version === requestVersion) btn.disabled = false;
    }
  }

  function onContext() {
    if (state.activeTab !== "director") return;
    const id = getCurrentSegment()?.id ?? null;
    if (id === contextId && id !== null) return;
    contextId = id;
    $("directorStage").value = "auto";
    $("directorScene").value = "auto";
    $("directorDuration").value = String(selections.get(id)?.duration ?? 15);
    requestRecommendations();
  }

  function invalidate(segmentId) {
    selections.delete(segmentId);
    renderPlanSelection();
    if (contextId === segmentId) {
      contextId = null;
      ++requestVersion;
      onContext();
    }
  }

  function bind() {
    $("btnDirectorRecommend").addEventListener("click", requestRecommendations);
    for (const id of ["directorStage", "directorScene", "directorDuration"]) {
      $(id).addEventListener("change", requestRecommendations);
    }
  }

  function planParams(segmentId) {
    const selected = selections.get(segmentId);
    return selected ? { strategy_id: selected.id, strategy_duration: selected.duration, strategy_auxiliary_ids: selected.auxiliary || [] } : {};
  }

  return { bind, onContext, invalidate, renderPlanSelection, planParams };
})();
