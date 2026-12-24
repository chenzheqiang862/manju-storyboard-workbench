const state = {
  projects: [],
  activeProject: null,
  cursor: { projectId: null, episodeId: null, segmentId: null, shotId: null },
  llmStatus: null,
  searchQuery: "",
  activeTab: "plans",
  pendingSaves: new Map(),
  pendingPerfSaves: new Map(),
  shotSavesInFlight: 0,
  archiveInProgress: false,
  cameraMovesLibrary: [],
  cmState: {
    targetShotId: null,
    originalCameraMove: "",
    primaryId: null,
    modifierIds: [],
    hasConflict: false,
    previewDirty: false,
  },
  showOriginalSourceBackup: false,
  dialogueDraft: null,
};

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showAlert(title, message, kind = "error") {
  const el = $("globalAlert");
  $("globalAlertTitle").textContent = title;
  $("globalAlertMsg").textContent = message;
  el.classList.remove("hidden", "info");
  if (kind === "info") el.classList.add("info");
}

function hideAlert() {
  $("globalAlert").classList.add("hidden");
}

function markSaved(label = null) {
  const now = new Date();
  const hh = String(now.getHours()).padStart(2, "0");
  const mm = String(now.getMinutes()).padStart(2, "0");
  const ss = String(now.getSeconds()).padStart(2, "0");
  $("autosaveBadge").textContent = label || `已自动保存 ${hh}:${mm}:${ss}`;
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = {};
  try {
    data = await res.json();
  } catch (_) {
    data = { ok: false, error: `HTTP ${res.status}` };
  }
  if (!res.ok || data.ok === false) {
    const err = new Error(data.error || `请求失败 (${res.status})`);
    err.status = res.status;
    err.code = data.code || "";
    err.detail = data.detail || "";
    err.data = data;
    throw err;
  }
  return data;
}

function getFlatSegments() {
  const list = [];
  for (const ep of state.activeProject?.episodes || []) {
    for (const seg of ep.segments || []) {
      list.push({ ep, seg });
    }
  }
  return list;
}

function getCurrentSegment() {
  const found = getFlatSegments().find((x) => x.seg.id === state.cursor.segmentId);
  return found ? found.seg : null;
}

function getCurrentEpisode() {
  return (state.activeProject?.episodes || []).find((e) => e.id === state.cursor.episodeId) || null;
}

function getCurrentShot() {
  const seg = getCurrentSegment();
  if (!seg) return null;
  return (seg.shots || []).find((sh) => sh.id === state.cursor.shotId) || null;
}

function replaceSegmentInTree(updatedSeg) {
  for (const ep of state.activeProject?.episodes || []) {
    const idx = (ep.segments || []).findIndex((s) => s.id === updatedSeg.id);
    if (idx !== -1) {
      ep.segments[idx] = updatedSeg;
      if (Array.isArray(updatedSeg.episode_boundary_warnings)) {
        for (const segment of ep.segments) {
          segment.boundary_warnings = updatedSeg.episode_boundary_warnings.filter(
            (w) => w.prev_segment_id === segment.id || w.next_segment_id === segment.id
          );
        }
      }
      return;
    }
  }
}

async function persistCursor() {
  try {
    await api("/api/cursor", { method: "PUT", body: JSON.stringify(state.cursor) });
    markSaved();
  } catch (e) {
    console.warn("cursor save error", e);
  }
}

async function loadInitialState() {
  try {
    const [data, cmData] = await Promise.all([
      api("/api/state"),
      api("/api/camera-moves").catch(() => ({ library: [] })),
    ]);
    state.projects = data.projects || [];
    state.activeProject = data.activeProject || null;
    state.cursor = data.cursor || {};
    state.llmStatus = data.llmStatus || null;
    state.cameraMovesLibrary = cmData.library || [];
    renderAll();
  } catch (e) {
    showAlert("加载失败", e.message);
  }
}

async function switchProject(projectId) {
  await flushAllPendingShotSaves();
  try {
    const data = await api(`/api/projects/${projectId}`);
    state.activeProject = data.project;
    const eps = data.project.episodes || [];
    const firstEp = eps[0] || null;
    const firstSeg = firstEp?.segments?.[0] || null;
    const firstShot = firstSeg?.shots?.[0] || null;
    state.cursor = {
      projectId: data.project.id,
      episodeId: firstEp?.id || null,
      segmentId: firstSeg?.id || null,
      shotId: firstShot?.id || null,
    };
    await persistCursor();
    renderAll();
  } catch (e) {
    showAlert("切换项目失败", e.message);
  }
}

async function selectSegment(episodeId, segmentId, shotId = null) {
  await flushAllPendingShotSaves();
  if (state.dialogueDraft && state.dialogueDraft.segmentId !== segmentId) {
    state.dialogueDraft = null;
  }
  state.showOriginalSourceBackup = false;
  state.cursor.episodeId = episodeId;
  state.cursor.segmentId = segmentId;
  const seg = getCurrentSegment();
  if (shotId) {
    state.cursor.shotId = shotId;
  } else if (seg && seg.shots && seg.shots.length > 0) {
    state.cursor.shotId = seg.shots[0].id;
  } else {
    state.cursor.shotId = null;
  }
  persistCursor();
  renderAll();
}

function selectShot(shotId, switchTab = false) {
  const prevId = $("shotInspectorForm")?.dataset?.editingShotId;
  if (prevId && prevId !== shotId) {
    flushPendingShotSave(prevId);
  }
  state.cursor.shotId = shotId;
  if (switchTab) {
    activateTab("inspector");
  }
  persistCursor();
  renderTree();
  renderCurrentShots();
  renderInspector();
  syncCameraMoveModalTargetNotice();
}

function activateTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  if (tabName === "director") directorStrategy.onContext();
  if (tabName === "audit") storyboardAudit.onContext();
}

function renderAll() {
  renderTopbar();
  renderTree();
  renderCenterPane();
  renderRightPane();
}

function renderTopbar() {
  const sel = $("projectSelect");
  sel.innerHTML = "";
  for (const p of state.projects) {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.is_demo ? `[演示] ${p.name}` : p.name;
    if (state.activeProject && p.id === state.activeProject.id) opt.selected = true;
    sel.appendChild(opt);
  }

  const llm = state.llmStatus;
  if (llm) {
    const dot = $("llmStatusDot");
    const txt = $("llmStatusText");
    if (llm.configured) {
      dot.classList.add("ready");
      txt.textContent = `模型就绪: ${llm.model}`;
    } else {
      dot.classList.remove("ready");
      txt.textContent = "未配置模型（离线可用）";
    }
  }

  const tpBtn = $("btnTimingPreview");
  if (tpBtn) {
    const isLegacy = (state.activeProject?.timing_mode || "legacy") === "legacy";
    tpBtn.textContent = isLegacy ? "旧版时长 · 预览新规则" : "口播/空镜时长规则对比";
    tpBtn.classList.toggle("badge-amber", isLegacy);
    tpBtn.disabled = !state.activeProject;
  }
}

function renderTree() {
  const container = $("projectTree");
  if (!state.activeProject) {
    container.innerHTML = `<div class="empty-state">暂无项目，请点击上方导入。</div>`;
    return;
  }
  const statusMap = {
    selected: { text: "已定拍法", cls: "badge-green" },
    draft: { text: "草稿", cls: "badge-amber" },
    unselected: { text: "未选", cls: "badge-muted" },
  };
  let html = "";
  for (const ep of state.activeProject.episodes || []) {
    html += `<div class="tree-ep">
      <div class="tree-ep-title">
        <span class="tree-ep-name">${escapeHtml(ep.ep_number)} ${escapeHtml(ep.title)}</span>
        <span class="tree-ep-actions">
          <span>${(ep.segments || []).length} 段</span>
          <button type="button" class="btn btn-xs tree-ep-archive" data-ep="${escapeHtml(ep.id)}"
            aria-label="归档 ${escapeHtml(ep.ep_number)} ${escapeHtml(ep.title)}"
            ${state.archiveInProgress ? "disabled" : ""}>归档</button>
        </span>
      </div>`;
    for (const seg of ep.segments || []) {
      const isActiveSeg = seg.id === state.cursor.segmentId;
      const st = statusMap[seg.plan_status] || statusMap.unselected;
      html += `<div class="tree-seg ${isActiveSeg ? "active" : ""}">
        <div class="tree-seg-head" data-ep="${ep.id}" data-seg="${seg.id}">
          <span class="tree-seg-name">${escapeHtml(seg.seg_code)}｜${escapeHtml(seg.title || "未命名")}</span>
          <span class="badge ${st.cls}">${st.text}</span>
        </div>`;
      if (isActiveSeg) {
        html += `<div class="tree-shots">`;
        for (const sh of seg.shots || []) {
          const isActShot = sh.id === state.cursor.shotId;
          const lockIcon = sh.locked ? "🔒 " : (sh.locked_fields?.length ? "🔐 " : "");
          const sugTag = sh.is_director_suggestion ? `<span class="badge badge-purple">建议</span>` : "";
          const label = sh.dialogue_text
            ? `${sh.dialogue_speaker || "台词"}：${sh.dialogue_text}`
            : sh.subject_action;
          html += `<div class="tree-shot-item ${isActShot ? "active" : ""}" data-shot="${sh.id}">
            <span class="tree-shot-label">${lockIcon}镜${escapeHtml(sh.shot_code)} · ${escapeHtml(label)}</span>
            ${sugTag}
          </div>`;
        }
        html += `</div>`;
      }
      html += `</div>`;
    }
    html += `</div>`;
  }
  container.innerHTML = html;

  container.querySelectorAll(".tree-ep-archive").forEach((el) => {
    el.addEventListener("click", () => archiveEpisode(el.dataset.ep));
  });
  container.querySelectorAll(".tree-seg-head").forEach((el) => {
    el.addEventListener("click", () => selectSegment(el.dataset.ep, el.dataset.seg));
  });
  container.querySelectorAll(".tree-shot-item").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      selectShot(el.dataset.shot, true);
    });
  });
}

async function archiveEpisode(episodeId) {
  const project = state.activeProject;
  const episode = project?.episodes?.find((ep) => ep.id === episodeId);
  if (!episode || state.archiveInProgress) return;
  const current = getCurrentSegment();
  const sourceDirty = current && !$("sourceEditWrap").classList.contains("hidden")
    && $("sourceTextEditor").value !== (current.source_text || "");
  if (state.pendingSaves.size || state.pendingPerfSaves.size || state.shotSavesInFlight
    || $("autosaveBadge").textContent === "自动保存失败" || state.dialogueDraft || sourceDirty) {
    showAlert("请先处理正在编辑的内容", "等自动保存结束，并保存或取消原文和台词编辑后再归档。");
    return;
  }
  const label = [episode.ep_number, episode.title].filter(Boolean).join(" ");
  if (!window.confirm("归档「" + label + "」整章？\n工作台会先保存本地 TXT，确认写入后移除本章及其全部段落和镜头。")) return;

  state.archiveInProgress = true;
  renderTree();
  try {
    const url = "/api/projects/" + encodeURIComponent(project.id)
      + "/episodes/" + encodeURIComponent(episodeId) + "/archive";
    const data = await api(url, { method: "POST", body: JSON.stringify({ confirm: true }) });
    if (state.activeProject?.id === project.id && data.project) {
      state.activeProject = data.project;
      if (state.cursor.episodeId === episodeId) {
        const next = data.project.episodes[0];
        const segment = next?.segments?.[0];
        state.cursor.episodeId = next?.id || null;
        state.cursor.segmentId = segment?.id || null;
        state.cursor.shotId = segment?.shots?.[0]?.id || null;
        await persistCursor();
      }
      $("searchInput").value = "";
      await runSearch("");
      renderAll();
    }
    showAlert("章节已归档", data.archive_path, "info");
  } catch (e) {
    showAlert("归档未完成", e.message);
  } finally {
    state.archiveInProgress = false;
    renderTree();
  }
}

function renderCenterPane() {
  const seg = getCurrentSegment();
  const ep = getCurrentEpisode();
  if (!seg) {
    $("segHeaderTitle").textContent = "暂无段落";
    $("segHeaderSub").textContent = "";
    $("sourceTextView").textContent = "";
    $("verbatimDialogueList").innerHTML = "";
    $("currentShotsList").innerHTML = `<div class="empty-state">请先新建或导入内容</div>`;
    return;
  }

  $("segHeaderTitle").textContent = `${ep ? ep.ep_number + " · " : ""}${seg.seg_code}｜${seg.title || "未命名段落"}`;
  const timingSummary = computeSegmentTimingSummary(seg.shots || [], getActiveTimingMode()).summary;
  $("segHeaderSub").textContent = `共 ${(seg.shots || []).length} 个镜头 · 段落总时长 ${timingSummary.total_duration_sec.toFixed(1)} 秒${timingSummary.timing_mode === "legacy" ? "（旧版估算）" : ""}`;
  $("segPlanStatusSelect").value = seg.plan_status || "unselected";

  // Neighboring context
  const flat = getFlatSegments();
  const idx = flat.findIndex((x) => x.seg.id === seg.id);
  if (idx > 0) {
    const prev = flat[idx - 1];
    const lastSh = prev.seg.shots?.[prev.seg.shots.length - 1];
    $("prevContextText").textContent = lastSh
      ? `${prev.seg.seg_code} 尾镜[${lastSh.shot_code}]：${lastSh.subject_action}`
      : `${prev.seg.seg_code}（${prev.seg.title}）`;
  } else {
    $("prevContextText").textContent = "本段为开篇首段";
  }
  if (idx !== -1 && idx + 1 < flat.length) {
    const next = flat[idx + 1];
    const firstSh = next.seg.shots?.[0];
    $("nextContextText").textContent = firstSh
      ? `${next.seg.seg_code} 首镜[${firstSh.shot_code}]：${firstSh.subject_action}`
      : `${next.seg.seg_code}（${next.seg.title}）`;
  } else {
    $("nextContextText").textContent = "本段为当前末段";
  }

  // Source text with search highlight & original backup toggle
  const src = seg.source_text || "（当前段落暂未挂载小说原文，可点击右侧“编辑原文”补入）";
  const q = state.searchQuery.trim();
  if (q && seg.source_text) {
    const safeSrc = escapeHtml(src);
    const safeQ = escapeHtml(q).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    $("sourceTextView").innerHTML = safeSrc.replace(new RegExp(safeQ, "gi"), (m) => `<mark>${m}</mark>`);
  } else {
    $("sourceTextView").textContent = src;
  }
  $("sourceTextEditor").value = seg.source_text || "";

  const origBtn = $("btnToggleOriginalSource");
  const origBox = $("originalSourceBackupView");
  const hasBackupDiff = Boolean(seg.original_source_text && seg.original_source_text !== (seg.source_text || ""));
  if (origBtn && origBox) {
    origBtn.classList.toggle("hidden", !hasBackupDiff);
    if (!hasBackupDiff) {
      state.showOriginalSourceBackup = false;
      origBox.classList.add("hidden");
    } else {
      origBtn.textContent = state.showOriginalSourceBackup ? "收起导入原版" : "查看导入原版";
      origBox.textContent = `导入原版备份（叙述与原句保留）：\n${seg.original_source_text}`;
      origBox.classList.toggle("hidden", !state.showOriginalSourceBackup);
    }
  }

  // Finalized editable dialogue lines
  renderVerbatimDialogueList(seg);

  renderBoundaryContinuityBanner();
  renderCurrentShots();
}

function jumpToCutPointEditor(shotId) {
  if (!shotId) return;
  selectShot(shotId, true);
  setTimeout(() => {
    const el = $("inspCutIn") || $("inspDialogueText");
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.focus();
    }
  }, 40);
}

function buildDefaultSplitAllocations(preview, fullText) {
  const shots = preview?.affected_shots || [];
  if (shots.length <= 1) return [];
  if (Array.isArray(preview.split_allocations) && preview.split_allocations.length === shots.length) {
    return preview.split_allocations;
  }
  const n = shots.length;
  const oldLengths = shots.map((s) => Math.max(1, (s.current_text || "").length));
  const totalOld = oldLengths.reduce((a, b) => a + b, 0) || fullText.length || 1;
  const totalNew = fullText.length;
  const out = [];
  let pos = 0;
  for (let i = 0; i < n; i++) {
    const sh = shots[i];
    let text = "";
    if (i === n - 1) {
      text = fullText.slice(pos);
    } else {
      let targetEnd = pos + Math.max(1, Math.round((oldLengths[i] / totalOld) * totalNew));
      targetEnd = Math.min(targetEnd, Math.max(pos + 1, totalNew - (n - 1 - i)));
      // Prefer nearby punctuation boundary
      const winStart = Math.max(pos + 1, targetEnd - 4);
      const winEnd = Math.min(totalNew - (n - 1 - i), targetEnd + 4);
      let snap = targetEnd;
      for (let k = targetEnd; k <= winEnd; k++) {
        if ("，。！？；：、…".includes(fullText[k - 1] || "")) {
          snap = k;
          break;
        }
      }
      if (snap === targetEnd) {
        for (let k = targetEnd; k >= winStart; k--) {
          if ("，。！？；：、…".includes(fullText[k - 1] || "")) {
            snap = k;
            break;
          }
        }
      }
      text = fullText.slice(pos, snap);
      pos = snap;
    }
    out.push({
      shot_id: sh.shot_id,
      shot_code: sh.shot_code,
      item_id: sh.item_id || "",
      text,
    });
  }
  return out;
}

function findPunctuationCutPositions(text) {
  const pts = [];
  for (let i = 1; i < text.length; i++) {
    const ch = text[i - 1];
    if ("，。！？；、… ".includes(ch)) {
      if (ch === "…" && text[i] === "…") continue;
      pts.push({ pos: i, label: `${text.slice(Math.max(0, i - 4), i)} | ${text.slice(i, i + 4)}` });
    }
  }
  return pts;
}

async function openDialogueLineEditor(lineId) {
  const seg = getCurrentSegment();
  if (!seg) return;
  const dl = (seg.dialogue_lines || []).find((x) => (x.id || x.line_id) === lineId);
  if (!dl) return;
  await flushAllPendingShotSaves();

  state.dialogueDraft = {
    segmentId: seg.id,
    lineId,
    speaker: dl.speaker || "待确认",
    oldText: dl.text || "",
    draftText: dl.text || "",
    loading: true,
    saving: false,
    preview: null,
    confirmedShotIds: [],
    splitAllocations: [],
    conflictError: null,
  };
  renderVerbatimDialogueList(seg);

  try {
    const res = await api(`/api/segments/${seg.id}/dialogue-lines/preview`, {
      method: "POST",
      body: JSON.stringify({ line_id: lineId, new_text: dl.text || "" }),
    });
    if (!state.dialogueDraft || state.dialogueDraft.lineId !== lineId) return;
    const prev = res.preview;
    state.dialogueDraft.loading = false;
    state.dialogueDraft.preview = prev;
    state.dialogueDraft.confirmedShotIds = (prev.affected_shots || []).map((s) => s.shot_id);
    if ((prev.affected_shots || []).length > 1) {
      state.dialogueDraft.splitAllocations = (prev.affected_shots || []).map((s) => ({
        shot_id: s.shot_id,
        shot_code: s.shot_code,
        item_id: s.item_id || "",
        text: s.suggested_text !== undefined ? s.suggested_text : (s.current_text || ""),
      }));
    }
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  } catch (e) {
    if (state.dialogueDraft && state.dialogueDraft.lineId === lineId) {
      state.dialogueDraft.loading = false;
      state.dialogueDraft.conflictError = { code: "preview_error", message: e.message };
      renderVerbatimDialogueList(getCurrentSegment() || seg);
    }
  }
}

async function refreshDialoguePreviewForConfirm() {
  const draft = state.dialogueDraft;
  const seg = getCurrentSegment();
  if (!draft || !seg) return;
  try {
    const res = await api(`/api/segments/${seg.id}/dialogue-lines/preview`, {
      method: "POST",
      body: JSON.stringify({
        line_id: draft.lineId,
        new_text: draft.draftText,
        confirmed_shot_ids: draft.confirmedShotIds,
      }),
    });
    if (!state.dialogueDraft || state.dialogueDraft.lineId !== draft.lineId) return;
    state.dialogueDraft.preview = res.preview;
    if ((res.preview.affected_shots || []).length > 1) {
      state.dialogueDraft.splitAllocations = buildDefaultSplitAllocations(res.preview, draft.draftText);
    } else {
      state.dialogueDraft.splitAllocations = [];
    }
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  } catch (e) {
    draft.conflictError = { code: "preview_error", message: e.message };
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  }
}

async function commitDialogueLineEdit() {
  const draft = state.dialogueDraft;
  const seg = getCurrentSegment();
  if (!draft || !seg || draft.saving) return;

  const prev = draft.preview;
  if (prev && (prev.binding_status === "ambiguous" || prev.binding_status === "unlinked") && (!draft.confirmedShotIds || draft.confirmedShotIds.length === 0)) {
    draft.conflictError = {
      code: "ambiguous_binding",
      message: "请先勾选确认这句台词对应的镜号，再保存并同步。",
    };
    renderVerbatimDialogueList(seg);
    return;
  }

  draft.saving = true;
  draft.conflictError = null;
  renderVerbatimDialogueList(seg);

  const expectedShotVersions = {};
  for (const s of prev?.affected_shots || []) {
    if (s.shot_id && s.dialogue_version !== undefined) {
      expectedShotVersions[s.shot_id] = s.dialogue_version;
    }
  }

  const payload = {
    line_id: draft.lineId,
    new_text: draft.draftText,
    expected_segment_updated_at: prev?.segment_updated_at || seg.updated_at || "",
    expected_shot_versions: expectedShotVersions,
  };
  if (draft.confirmedShotIds && draft.confirmedShotIds.length > 0 && prev && prev.binding_status !== "resolved") {
    payload.confirmed_shot_ids = draft.confirmedShotIds;
  } else if (prev && prev.binding_status === "resolved" && draft.confirmedShotIds && draft.confirmedShotIds.length > 0) {
    payload.confirmed_shot_ids = draft.confirmedShotIds;
  }
  if ((prev?.affected_shots || []).length > 1 && draft.splitAllocations && draft.splitAllocations.length > 1) {
    payload.split_allocations = draft.splitAllocations.map((a) => ({
      shot_id: a.shot_id,
      item_id: a.item_id || "",
      text: a.text,
    }));
  }

  try {
    const res = await fetch(`/api/segments/${seg.id}/dialogue-lines/commit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      draft.saving = false;
      draft.conflictError = {
        code: data.code || `http_${res.status}`,
        message: data.error || `保存失败 (${res.status})`,
        detail: data.data || null,
      };
      renderVerbatimDialogueList(getCurrentSegment() || seg);
      return;
    }

    replaceSegmentInTree(data.segment);
    state.dialogueDraft = null;
    markSaved();
    renderTree();
    renderCenterPane();
    renderInspector();
    renderSupplements();
    syncCameraMoveModalTargetNotice();
    if ($("searchInput")?.value?.trim()) {
      await runSearch($("searchInput").value);
    }

    const syncInfo = data.sync_summary || {};
    const overCodes = (syncInfo.all_over_3s_shots || []).map((x) => `镜${x.shot_code}(${x.effective_duration_sec.toFixed(1)}s)`).join("、");
    const measCodes = (syncInfo.measured_review_shots || []).map((x) => `镜${x.shot_code}`).join("、");
    if (overCodes || measCodes) {
      const notes = [];
      if (measCodes) notes.push(`含实测音频待复核：${measCodes}`);
      if (overCodes) notes.push(`超过3.0秒需留意切点：${overCodes}`);
      setSaveStatus(`已全段同步 · ${notes.join("；")}`);
    }
  } catch (e) {
    draft.saving = false;
    draft.conflictError = { code: "network_error", message: e.message };
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  }
}

function renderVerbatimDialogueList(seg) {
  const listEl = $("verbatimDialogueList");
  const dLines = seg?.dialogue_lines || [];
  $("dialogueCountBadge").textContent = `${dLines.length} 句`;
  if (!listEl) return;
  if (dLines.length === 0) {
    listEl.innerHTML = `<div class="hint-text">本段暂无对白（纯动作/环境/无声段落）。</div>`;
    return;
  }

  // Detect duplicate identical lines by same speaker to label occurrence clearly
  const pairCounts = new Map();
  for (const dl of dLines) {
    const key = `${dl.speaker || ""}::${dl.text || ""}`;
    pairCounts.set(key, (pairCounts.get(key) || 0) + 1);
  }

  const draft = state.dialogueDraft && state.dialogueDraft.segmentId === seg.id ? state.dialogueDraft : null;

  listEl.innerHTML = dLines
    .map((dl) => {
      const lid = dl.id || dl.line_id || "";
      const key = `${dl.speaker || ""}::${dl.text || ""}`;
      const isDup = (pairCounts.get(key) || 0) > 1;
      const dupBadge = isDup
        ? `<span class="badge badge-muted">第${(dl.occurrence_index || 0) + 1}次出现</span>`
        : "";
      const linkedShots = (seg.shots || [])
        .filter((sh) => {
          const items = Array.isArray(sh.dialogue_items) ? sh.dialogue_items : [];
          return items.some((it) => it.line_id && it.line_id === lid);
        })
        .map((sh) => `镜${sh.shot_code}`);
      const linkedBadge = linkedShots.length > 0
        ? `<span class="badge badge-muted">${linkedShots.join(" / ")}</span>`
        : "";

      const isEditing = Boolean(draft && draft.lineId === lid);
      if (!isEditing) {
        return `<div class="verbatim-item" data-line-id="${escapeHtml(lid)}">
          <div class="verbatim-item-row">
            <div class="verbatim-item-main">
              <span class="verbatim-speaker">${escapeHtml(dl.speaker || "待确认")}</span>
              <span class="badge badge-muted">${escapeHtml(dl.type || "画内对白")}</span>
              ${dupBadge}
              ${linkedBadge}：
              <span class="verbatim-quote-text">“${escapeHtml(dl.text)}”</span>
            </div>
            <button type="button" class="btn btn-xs btn-edit-dialogue-line" data-line-id="${escapeHtml(lid)}">编辑</button>
          </div>
        </div>`;
      }

      // Render inline editor
      const prev = draft.preview;
      const liveChars = countSpokenChars(draft.draftText, false);
      const liveSec = (liveChars / 6.0).toFixed(1);
      const affected = prev?.affected_shots || [];
      const affectedCodesText = affected.length > 0
        ? affected.map((s) => `镜 ${s.shot_code}${s.mode === "continuity" ? "(延续/仅字幕)" : ""}`).join("、")
        : "待确认对应镜号";

      let statusBadges = `<span class="badge badge-muted">影响镜头：${escapeHtml(affectedCodesText)}</span>
        <span class="badge badge-muted" id="dlLiveCountBadge">口播 ${liveChars} 字 / 约 ${liveSec} 秒</span>`;
      if (affected.length === 1 && affected[0].counts_for_timing !== false) {
        const extraSec = Number(affected[0].effective_duration_sec || 0) - Number(affected[0].voiceover_sec || 0);
        const estTotal = liveChars / 6.0 + Math.max(0, extraSec);
        if (!affected[0].has_measured_audio && estTotal > 3.0) {
          statusBadges += `<span class="badge badge-amber">⏱ 改后约 ${estTotal.toFixed(1)} 秒（超 3.0 秒）</span>`;
        }
      }

      let confirmHtml = "";
      if (prev && (prev.binding_status === "ambiguous" || prev.binding_status === "unlinked")) {
        const candidates = (prev.candidate_shots && prev.candidate_shots.length > 0)
          ? prev.candidate_shots
          : (seg.shots || []).map((sh) => ({
              shot_id: sh.id,
              shot_code: sh.shot_code,
              speaker: sh.dialogue_speaker || "",
              dialogue_text: sh.dialogue_text || "",
              locked: Boolean(sh.locked),
            }));
        confirmHtml = `<div class="dl-confirm-box">
          <div style="font-weight:600;color:var(--amber);">⚠️ ${escapeHtml(prev.binding_reason || "旧项目/多候选对应关系不明确，请确认要同步的镜号")}</div>
          <div class="dl-confirm-list">
            ${candidates
              .map((c) => {
                const checked = (draft.confirmedShotIds || []).includes(c.shot_id) ? "checked" : "";
                return `<label class="checkbox-inline">
                  <input type="checkbox" class="dl-confirm-shot-cb" value="${escapeHtml(c.shot_id)}" ${checked} />
                  <span>镜 ${escapeHtml(c.shot_code)}（${escapeHtml(c.speaker || "待确认")}：“${escapeHtml((c.dialogue_text || "").slice(0, 24))}”）</span>
                </label>`;
              })
              .join("")}
          </div>
        </div>`;
      }

      let splitHtml = "";
      if (affected.length > 1 && draft.splitAllocations && draft.splitAllocations.length > 1) {
        const punctCuts = findPunctuationCutPositions(draft.draftText);
        const totalLen = Math.max(1, draft.draftText.length);
        const firstLen = (draft.splitAllocations[0]?.text || "").length;
        const twoShotSlider = draft.splitAllocations.length === 2 && totalLen >= 2
          ? `<div class="dl-cut-slider-row">
              <span class="hint-text">两镜切点位置（第 ${firstLen}/${totalLen} 字）：</span>
              <input type="range" id="dlSplitSlider" min="1" max="${totalLen - 1}" value="${Math.min(totalLen - 1, Math.max(1, firstLen))}" />
              ${punctCuts
                .slice(0, 6)
                .map((p) => `<button type="button" class="btn btn-xs dl-punct-cut-btn" data-pos="${p.pos}" title="${escapeHtml(p.label)}">切点: ${escapeHtml(p.label)}</button>`)
                .join("")}
            </div>`
          : "";
        splitHtml = `<div class="dl-split-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <strong>一句拆在多镜中（共 ${affected.length} 镜）——保存前可调整每镜台词切点</strong>
            <button type="button" class="btn btn-xs" id="btnDlAutoSplit">按标点/比例重分</button>
          </div>
          ${twoShotSlider}
          <div class="dl-split-items">
            ${draft.splitAllocations
              .map((alloc, aIdx) => {
                const shInfo = affected[aIdx] || {};
                const chCount = countSpokenChars(alloc.text || "", false);
                const estVo = (chCount / 6.0).toFixed(1);
                const overWarn = shInfo.counts_for_timing !== false && !shInfo.has_measured_audio && chCount / 6.0 > 3.0
                  ? `<span class="badge badge-amber">⏱ 超过 3.0 秒</span>`
                  : "";
                return `<div class="dl-split-item">
                  <div class="dl-split-item-head">
                    <span>镜 ${escapeHtml(alloc.shot_code || shInfo.shot_code || "")} · ${escapeHtml(shInfo.speaker || draft.speaker)}</span>
                    <span>${chCount} 字 / ${estVo} 秒 ${overWarn}</span>
                  </div>
                  <textarea class="textarea-input dl-split-textarea" data-split-idx="${aIdx}" rows="2">${escapeHtml(alloc.text || "")}</textarea>
                </div>`;
              })
              .join("")}
          </div>
        </div>`;
      }

      const measuredWarnHtml = (prev?.measured_review_shots || []).length > 0
        ? `<div class="dl-conflict-box" style="border-color:rgba(245,158,11,0.45);background:rgba(245,158,11,0.08);color:var(--amber);">
            ⚠️ 受影响镜头 ${(prev.measured_review_shots || []).map((x) => `镜${x.shot_code}(实测${x.measured_audio_sec}s)`).join("、")} 已录实测音频，同步后将自动标为「实测音频待复核」。
          </div>`
        : "";

      const conflictHtml = draft.conflictError
        ? `<div class="dl-conflict-box">
            <div><strong>同步被阻止（保留当前输入草稿）：</strong>${escapeHtml(draft.conflictError.message)}</div>
            <div style="display:flex;gap:8px;margin-top:6px;">
              <button type="button" class="btn btn-xs" id="btnDlReloadLatestKeepDraft">刷新最新分镜数据（保留输入）</button>
            </div>
          </div>`
        : "";

      return `<div class="verbatim-item" data-line-id="${escapeHtml(lid)}">
        <div class="dl-inline-editor">
          <div class="dl-editor-meta">
            <span><strong class="verbatim-speaker">${escapeHtml(draft.speaker)}</strong> <span class="badge badge-muted">${escapeHtml(dl.type || "画内对白")}</span> ${dupBadge}</span>
            ${statusBadges}
          </div>
          ${draft.loading ? `<div class="hint-text">正在检查受影响镜头与锁定状态…</div>` : ""}
          <textarea id="dlEditTextarea" class="textarea-input" rows="2" placeholder="可直接修改本句定稿台词（完整保留标点、省略号与空格）">${escapeHtml(draft.draftText)}</textarea>
          <div class="hint-text">将同步到：定稿台词、本段原文对应引语、左侧目录与搜索、中央镜头卡、单镜精修及后续 Markdown/提示词导出（保留原导入备份与现有景别/运镜/灯光/表演）。</div>
          ${confirmHtml}
          ${splitHtml}
          ${measuredWarnHtml}
          ${conflictHtml}
          <div class="dl-editor-actions">
            <button type="button" class="btn btn-xs" id="btnCancelDialogueEdit">取消</button>
            <button type="button" class="btn btn-xs btn-primary" id="btnCommitDialogueEdit" ${draft.saving ? "disabled" : ""}>${draft.saving ? "正在保存同步…" : "保存并同步"}</button>
          </div>
        </div>
      </div>`;
    })
    .join("");

  // Bind buttons inside verbatimDialogueList
  listEl.querySelectorAll(".btn-edit-dialogue-line").forEach((btn) => {
    btn.addEventListener("click", () => openDialogueLineEditor(btn.dataset.lineId));
  });

  const ta = $("dlEditTextarea");
  if (ta && draft) {
    ta.addEventListener("input", (e) => {
      draft.draftText = e.target.value;
      const chars = countSpokenChars(draft.draftText, false);
      const sec = (chars / 6.0).toFixed(1);
      const badge = $("dlLiveCountBadge");
      if (badge) badge.textContent = `口播 ${chars} 字 / 约 ${sec} 秒`;
      if ((draft.preview?.affected_shots || []).length > 1) {
        draft.splitAllocations = buildDefaultSplitAllocations(draft.preview, draft.draftText);
        // Update split textareas and range slider bounds live without losing focus on #dlEditTextarea
        listEl.querySelectorAll(".dl-split-textarea").forEach((sta) => {
          const idx = Number(sta.dataset.splitIdx);
          if (draft.splitAllocations[idx]) {
            sta.value = draft.splitAllocations[idx].text || "";
          }
        });
        const sl = $("dlSplitSlider");
        if (sl && draft.splitAllocations.length === 2) {
          const totalLen = Math.max(1, draft.draftText.length);
          const firstLen = (draft.splitAllocations[0].text || "").length;
          sl.max = String(Math.max(1, totalLen - 1));
          sl.value = String(Math.min(Math.max(1, totalLen - 1), Math.max(1, firstLen)));
        }
      }
    });
  }

  listEl.querySelectorAll(".dl-confirm-shot-cb").forEach((cb) => {
    cb.addEventListener("change", () => {
      const checkedIds = Array.from(listEl.querySelectorAll(".dl-confirm-shot-cb:checked")).map((x) => x.value);
      draft.confirmedShotIds = checkedIds;
      refreshDialoguePreviewForConfirm();
    });
  });

  const slider = $("dlSplitSlider");
  if (slider && draft && draft.splitAllocations?.length === 2) {
    slider.addEventListener("input", (e) => {
      const pos = Number(e.target.value);
      draft.splitAllocations[0].text = draft.draftText.slice(0, pos);
      draft.splitAllocations[1].text = draft.draftText.slice(pos);
      renderVerbatimDialogueList(getCurrentSegment() || seg);
      // Restore focus to slider after re-render
      const s2 = $("dlSplitSlider");
      if (s2) s2.focus();
    });
  }

  listEl.querySelectorAll(".dl-punct-cut-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pos = Number(btn.dataset.pos);
      if (!draft || draft.splitAllocations?.length !== 2) return;
      draft.splitAllocations[0].text = draft.draftText.slice(0, pos);
      draft.splitAllocations[1].text = draft.draftText.slice(pos);
      renderVerbatimDialogueList(getCurrentSegment() || seg);
    });
  });

  $("btnDlAutoSplit")?.addEventListener("click", () => {
    if (!draft || !draft.preview) return;
    draft.splitAllocations = buildDefaultSplitAllocations(draft.preview, draft.draftText);
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  });

  listEl.querySelectorAll(".dl-split-textarea").forEach((sta) => {
    sta.addEventListener("input", (e) => {
      const idx = Number(sta.dataset.splitIdx);
      if (draft?.splitAllocations?.[idx]) {
        draft.splitAllocations[idx].text = e.target.value;
      }
    });
  });

  $("btnDlReloadLatestKeepDraft")?.addEventListener("click", async () => {
    const savedDraft = state.dialogueDraft ? { ...state.dialogueDraft, conflictError: null } : null;
    if (!state.activeProject) return;
    const tree = await api(`/api/projects/${state.activeProject.id}`);
    state.activeProject = tree.project;
    state.dialogueDraft = savedDraft;
    renderTree();
    renderCenterPane();
    if (savedDraft) {
      await refreshDialoguePreviewForConfirm();
    }
  });

  $("btnCancelDialogueEdit")?.addEventListener("click", () => {
    state.dialogueDraft = null;
    renderVerbatimDialogueList(getCurrentSegment() || seg);
  });
  $("btnCommitDialogueEdit")?.addEventListener("click", commitDialogueLineEdit);
}

function renderBoundaryContinuityBanner() {
  const banner = $("boundaryContinuityBanner");
  if (!banner) return;
  const seg = getCurrentSegment();
  if (!seg) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }
  const warns = seg.boundary_warnings || [];
  if (!warns.length) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }
  banner.classList.remove("hidden");
  banner.innerHTML = warns.map((w) => `
    <div class="boundary-banner-item">
      <span><span class="badge badge-amber">${escapeHtml(w.label)}</span> ${escapeHtml(w.message)}</span>
      <span style="display:flex;gap:5px;flex-shrink:0;">
        <button type="button" class="btn btn-xs btn-jump-boundary" data-ep="${w.episode_id}" data-seg="${w.prev_segment_id}" data-shot="${w.prev_shot_id}">调${escapeHtml(w.prev_seg_code)}尾镜</button>
        <button type="button" class="btn btn-xs btn-jump-boundary" data-ep="${w.episode_id}" data-seg="${w.next_segment_id}" data-shot="${w.next_shot_id}">调${escapeHtml(w.next_seg_code)}首镜</button>
      </span>
    </div>
  `).join("");
  banner.querySelectorAll(".btn-jump-boundary").forEach((btn) => {
    btn.addEventListener("click", () => selectSegment(btn.dataset.ep, btn.dataset.seg, btn.dataset.shot));
  });
}

const CN_DIGITS = "零一二三四五六七八九";
const CN_UNITS_SMALL = ["", "十", "百", "千"];
const CN_UNITS_BIG = ["", "万", "亿", "兆"];

function intSectionToCn(val, isTopSection = true) {
  if (val === 0) return "";
  const digits = String(val).padStart(4, "0").split("").map(Number);
  const parts = [];
  let zeroPending = false;
  let started = false;
  digits.forEach((d, idx) => {
    const pos = 3 - idx;
    if (d === 0) {
      if (started) zeroPending = true;
      return;
    }
    if (zeroPending) {
      parts.push("零");
      zeroPending = false;
    }
    started = true;
    if (pos === 1 && d === 1 && parts.length === 0 && isTopSection) {
      parts.push("十");
    } else {
      parts.push(CN_DIGITS[d] + CN_UNITS_SMALL[pos]);
    }
  });
  return parts.join("");
}

function intToChinese(n) {
  if (!Number.isFinite(n) || n <= 0) return "零";
  const sections = [];
  let rem = Math.floor(n);
  while (rem > 0) {
    sections.push(rem % 10000);
    rem = Math.floor(rem / 10000);
  }
  const out = [];
  let needZeroBetween = false;
  const topIdx = sections.length - 1;
  for (let idx = topIdx; idx >= 0; idx--) {
    const sec = sections[idx];
    if (sec === 0) {
      if (out.length > 0) needZeroBetween = true;
      continue;
    }
    const isTop = idx === topIdx;
    if (needZeroBetween || (!isTop && sec < 1000 && out.length > 0)) {
      out.push("零");
    }
    needZeroBetween = false;
    out.push(intSectionToCn(sec, isTop) + CN_UNITS_BIG[idx]);
  }
  return out.join("");
}

function numberToChinese(numStr, isYear = false) {
  const s = String(numStr || "").trim();
  if (!s) return "";
  if (isYear && /^\d+$/.test(s)) {
    return s.split("").map((ch) => CN_DIGITS[Number(ch)]).join("");
  }
  if (s.includes(".")) {
    const [intPart, fracPart] = s.split(".", 2);
    const intCn = /^\d+$/.test(intPart) ? intToChinese(Number(intPart)) : "";
    const fracCn = fracPart.split("").filter((c) => /\d/.test(c)).map((c) => CN_DIGITS[Number(c)]).join("");
    if (fracCn) return intCn ? `${intCn}点${fracCn}` : `零点${fracCn}`;
    return intCn;
  }
  if (/^\d+$/.test(s)) return intToChinese(Number(s));
  return s;
}

function countSpokenChars(rawText, stripSpeakerPrefix = true) {
  const text = String(rawText || "").replace(/\r\n/g, "\n").trim();
  if (!text) return 0;
  const linePrefixRe = /^\s*[A-Za-z0-9\u4e00-\u9fff]{1,8}(?:\s*[（(](?:OS|os|画外|内心独白|内心)[）)])?\s*[：:]\s*/;
  const bracketMetaRe = /【[^】]*】|\[[^\]]*\]/g;
  const parenMetaRe = /[（(]\s*(?:OS|os|画外(?:延续)?|内心(?:独白)?|停顿|沉默|压低|低声|冷笑|轻笑|叹气|哽咽|电话音|混响|耳语|旁白|音效|BGM|音乐|画外音)[^）)]*[）)]/g;
  const joined = text
    .split("\n")
    .map((ln) => {
      let cur = ln.trim();
      if (stripSpeakerPrefix) cur = cur.replace(linePrefixRe, "");
      return cur.replace(bracketMetaRe, "").replace(parenMetaRe, "").trim();
    })
    .filter(Boolean)
    .join("");
  const expanded = joined
    .replace(/(\d+(?:\.\d+)?)\s*[%％]/g, (_, num) => `百分之${numberToChinese(num)}`)
    .replace(/(?<!\d)((?:19|20)\d{2})(?=年)/g, (_, yr) => numberToChinese(yr, true))
    .replace(/\d+(?:\.\d+)?/g, (num) => numberToChinese(num));
  const tokens = expanded.match(/[\u4e00-\u9fff]|[A-Za-z]/g);
  return tokens ? tokens.length : 0;
}

function countShotSpokenChars(sh) {
  const items = sh?.dialogue_items;
  if (Array.isArray(items) && items.length > 0) {
    return items.reduce((acc, it) => {
      if (!it || it.counts_for_timing === false) return acc;
      const hasSp = Boolean(String(it.speaker || "").trim());
      return acc + countSpokenChars(it.text || "", !hasSp);
    }, 0);
  }
  const hasSp = Boolean(String(sh?.dialogue_speaker || "").trim());
  return countSpokenChars(sh?.dialogue_text || "", !hasSp);
}

function getActiveTimingMode() {
  return state.activeProject?.timing_mode || "legacy";
}

function computeShotTimingLocal(sh, prevDialogueShot = null, timingMode = "v2") {
  const spokenChars = countShotSpokenChars(sh);
  const voiceoverRaw = spokenChars / 6.0;
  const isEmpty = Boolean(sh?.is_empty_shot);
  const voiceoverCovered = Boolean(sh?.voiceover_covered);
  const emptyUnit = sh?.empty_shot_sec !== undefined && sh?.empty_shot_sec !== null ? Math.max(0, Number(sh.empty_shot_sec)) : 1.0;
  const independentEmptyRaw = (isEmpty && !voiceoverCovered) ? emptyUnit : 0.0;
  const extraActionRaw = Math.max(0, Number(sh?.extra_action_sec || 0));
  const rawMeas = sh?.measured_audio_sec;
  const hasMeasured = rawMeas !== null && rawMeas !== undefined && String(rawMeas).trim() !== "" && Number(rawMeas) > 0;
  const measuredRaw = hasMeasured ? Number(rawMeas) : null;

  const isLockedDur = Boolean(sh?.locked) || (sh?.locked_fields || []).includes("estimated_duration_sec");
  let effectiveRaw = 0;
  let durationSource = timingMode;
  if (hasMeasured) {
    effectiveRaw = measuredRaw + independentEmptyRaw + extraActionRaw;
    durationSource = "measured_audio";
  } else if (isLockedDur && sh?.legacy_duration_sec !== null && sh?.legacy_duration_sec !== undefined) {
    effectiveRaw = Math.max(0, Number(sh?.estimated_duration_sec || 0));
    durationSource = "locked_preserved";
  } else if (timingMode === "legacy") {
    effectiveRaw = Math.max(0, Number(sh?.estimated_duration_sec || 0));
    durationSource = "legacy";
  } else {
    effectiveRaw = voiceoverRaw + independentEmptyRaw + extraActionRaw;
    durationSource = "v2_rule";
  }

  let coveredByCode = "";
  if (voiceoverCovered && prevDialogueShot) {
    coveredByCode = prevDialogueShot.shot_code || "";
  }
  return {
    timing_mode: timingMode,
    spoken_char_count: spokenChars,
    voiceover_sec_raw: voiceoverRaw,
    voiceover_sec: Number(voiceoverRaw.toFixed(1)),
    is_empty_shot: isEmpty,
    voiceover_covered: voiceoverCovered,
    covered_by_shot_code: coveredByCode,
    empty_shot_sec: Number(emptyUnit.toFixed(1)),
    independent_empty_sec_raw: independentEmptyRaw,
    independent_empty_sec: Number(independentEmptyRaw.toFixed(1)),
    extra_action_sec_raw: extraActionRaw,
    extra_action_sec: Number(extraActionRaw.toFixed(1)),
    has_measured_audio: hasMeasured,
    measured_audio_sec_raw: measuredRaw,
    measured_audio_sec: hasMeasured ? Number(measuredRaw.toFixed(1)) : null,
    effective_duration_sec_raw: effectiveRaw,
    effective_duration_sec: Number(effectiveRaw.toFixed(1)),
    duration_source: durationSource,
  };
}

function computeSegmentTimingSummary(shots = [], timingMode = "v2") {
  let prevDialogue = null;
  const shotTimings = [];
  let totalChars = 0;
  let voiceoverRaw = 0;
  let emptyRaw = 0;
  let extraRaw = 0;
  let measuredRaw = 0;
  let totalRaw = 0;
  let measuredCount = 0;
  let emptyCount = 0;
  let coveredEmptyCount = 0;

  for (const sh of shots) {
    const t = computeShotTimingLocal(sh, prevDialogue, timingMode);
    shotTimings.push(t);
    totalChars += t.spoken_char_count;
    if (t.spoken_char_count > 0) {
      prevDialogue = { id: sh.id, shot_code: sh.shot_code };
    }
    if (t.is_empty_shot) {
      if (t.voiceover_covered) coveredEmptyCount += 1;
      else emptyCount += 1;
    }
    if (t.has_measured_audio) {
      measuredCount += 1;
      measuredRaw += t.measured_audio_sec_raw || 0;
      emptyRaw += t.independent_empty_sec_raw;
      extraRaw += t.extra_action_sec_raw;
    } else if (t.duration_source === "v2_rule") {
      voiceoverRaw += t.voiceover_sec_raw;
      emptyRaw += t.independent_empty_sec_raw;
      extraRaw += t.extra_action_sec_raw;
    }
    totalRaw += t.effective_duration_sec_raw;
  }

  return {
    shotTimings,
    summary: {
      timing_mode: timingMode,
      shot_count: shots.length,
      spoken_char_count: totalChars,
      voiceover_sec_raw: voiceoverRaw,
      voiceover_sec: Number(voiceoverRaw.toFixed(1)),
      empty_shot_sec_raw: emptyRaw,
      empty_shot_sec: Number(emptyRaw.toFixed(1)),
      extra_action_sec_raw: extraRaw,
      extra_action_sec: Number(extraRaw.toFixed(1)),
      measured_audio_sec_raw: measuredRaw,
      measured_audio_sec: Number(measuredRaw.toFixed(1)),
      measured_shot_count: measuredCount,
      empty_shot_count: emptyCount,
      covered_empty_shot_count: coveredEmptyCount,
      total_duration_sec_raw: totalRaw,
      total_duration_sec: Number(totalRaw.toFixed(1)),
    },
  };
}

function sumDuration(shots = []) {
  return computeSegmentTimingSummary(shots, getActiveTimingMode()).summary.total_duration_sec.toFixed(1);
}

function renderSegmentTimingFooter() {
  const footer = $("segmentTimingFooter");
  if (!footer) return;
  const seg = getCurrentSegment();
  if (!seg) {
    footer.innerHTML = "";
    return;
  }
  const mode = getActiveTimingMode();
  const { shotTimings, summary } = computeSegmentTimingSummary(seg.shots || [], mode);
  const coverTxt = summary.covered_empty_shot_count > 0 ? ` · 口播覆盖 ${summary.covered_empty_shot_count} 镜` : "";
  const measHtml = summary.measured_shot_count > 0
    ? `<span class="timing-pill">实测音频：<strong>${summary.measured_audio_sec.toFixed(1)} 秒</strong>（${summary.measured_shot_count} 镜）</span>`
    : "";
  const legacyNotice = mode === "legacy"
    ? `<button type="button" id="btnFooterTimingPreview" class="btn btn-xs">旧版估算 · 按新规则计算预览</button>`
    : `<span class="hint-text">口播 ÷ 6 · 未四舍五入汇总</span>`;

  const over3List = (seg.shots || [])
    .map((sh, i) => ({ sh, tm: shotTimings[i] }))
    .filter(({ sh, tm }) => tm && !tm.has_measured_audio && tm.effective_duration_sec > 3.0);
  const reviewList = (seg.shots || []).filter((sh) => sh.audio_review_needed);

  const over3Html = over3List.length > 0
    ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;width:100%;margin-top:6px;">
        <span class="badge badge-amber">⏱ 超过 3.0 秒镜头：</span>
        ${over3List
          .map(
            ({ sh, tm }) =>
              `<button type="button" class="btn btn-xs btn-footer-jump-cut" data-shot-id="${sh.id}">镜 ${escapeHtml(sh.shot_code)}（${tm.effective_duration_sec.toFixed(1)}s）调整切点</button>`
          )
          .join("")}
      </div>`
    : "";
  const reviewHtml = reviewList.length > 0
    ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;width:100%;margin-top:4px;">
        <span class="badge badge-red">⚠️ 实测音频待复核：</span>
        ${reviewList
          .map(
            (sh) =>
              `<button type="button" class="btn btn-xs btn-footer-jump-cut" data-shot-id="${sh.id}">镜 ${escapeHtml(sh.shot_code)} 核对音频</button>`
          )
          .join("")}
      </div>`
    : "";

  footer.innerHTML = `
    <div class="timing-footer-metrics">
      <span class="timing-pill">口播：<strong>${summary.spoken_char_count} 字 / ${summary.voiceover_sec.toFixed(1)} 秒</strong></span>
      <span class="timing-pill">独立空镜：<strong>${summary.empty_shot_sec.toFixed(1)} 秒</strong>（${summary.empty_shot_count} 镜${coverTxt}）</span>
      <span class="timing-pill">额外动作/停顿：<strong>${summary.extra_action_sec.toFixed(1)} 秒</strong></span>
      ${measHtml}
      <span class="timing-pill total">段落总时长：<strong>${summary.total_duration_sec.toFixed(1)} 秒</strong></span>
    </div>
    <div>${legacyNotice}</div>
    ${over3Html}
    ${reviewHtml}
  `;
  const prevBtn = $("btnFooterTimingPreview");
  if (prevBtn) {
    prevBtn.addEventListener("click", openTimingPreviewModal);
  }
  footer.querySelectorAll(".btn-footer-jump-cut").forEach((btn) => {
    btn.addEventListener("click", () => jumpToCutPointEditor(btn.dataset.shotId));
  });
  const headerSub = $("segHeaderSub");
  if (headerSub) {
    headerSub.textContent = `共 ${(seg.shots || []).length} 个镜头 · 段落总时长 ${summary.total_duration_sec.toFixed(1)} 秒${mode === "legacy" ? "（旧版估算）" : ""}`;
  }
}

function isShotCompositionUnconfirmedLocal(sh) {
  return (
    !(sh?.in_frame_characters || []).length &&
    !(sh?.off_frame_characters || []).length &&
    (sh?.foreground_status || "unconfirmed") === "unconfirmed" &&
    !(sh?.foreground_characters || []).length &&
    !(sh?.eyelines || []).length &&
    !(sh?.timeline_beats || []).length &&
    !String(sh?.reference_usage || "").trim()
  );
}

function foregroundDisplayLabelLocal(sh) {
  const status = sh?.foreground_status || "unconfirmed";
  const chars = sh?.foreground_characters || [];
  if (status === "none") return "无前景人物";
  if (status === "specified" && chars.length > 0) {
    return chars
      .map((c) => {
        const d = [c.body_part, c.screen_edge, c.frame_share].filter(Boolean).join(" · ");
        return `${c.name || "角色"}${d ? `（${d}）` : ""}`;
      })
      .join("；");
  }
  return "待确认";
}

function renderCurrentShots() {
  const seg = getCurrentSegment();
  const listEl = $("currentShotsList");
  if (!seg || !(seg.shots || []).length) {
    listEl.innerHTML = `<div class="empty-state">本段暂无镜头，可点击「+ 新增镜头」或「+ 新增空镜」，或在右侧「双方案搭配」生成。</div>`;
    renderSegmentTimingFooter();
    return;
  }

  const { shotTimings } = computeSegmentTimingSummary(seg.shots || [], getActiveTimingMode());

  listEl.innerHTML = seg.shots
    .map((sh, idx) => {
      const tm = shotTimings[idx];
      const isAct = sh.id === state.cursor.shotId;
      const lockedClass = sh.locked ? "locked" : "";
      const lockBadge = sh.locked
        ? `<span class="badge badge-amber">🔒 已锁整镜</span>`
        : sh.locked_fields?.length
        ? `<span class="badge badge-amber">🔐 已锁 ${sh.locked_fields.length} 字段</span>`
        : "";
      const originBadge = sh.is_director_suggestion
        ? `<span class="badge badge-purple">编导建议</span>`
        : sh.source_origin === "imported"
        ? `<span class="badge badge-muted">导入</span>`
        : `<span class="badge badge-blue">${escapeHtml(sh.source_origin || "镜头")}</span>`;
      const emptyBadge = tm.voiceover_covered
        ? `<span class="badge badge-green">口播覆盖${tm.covered_by_shot_code ? "（镜" + escapeHtml(tm.covered_by_shot_code) + "）" : ""} · 不另加时</span>`
        : tm.is_empty_shot
        ? `<span class="badge badge-purple">独立空镜</span>`
        : "";
      const durBadge = tm.has_measured_audio
        ? `<span class="badge badge-green">实测音频 ${tm.measured_audio_sec.toFixed(1)} 秒</span>`
        : `<span class="badge badge-muted">约 ${tm.effective_duration_sec.toFixed(1)} 秒（估算）</span>`;
      const over3Badge = !tm.has_measured_audio && tm.effective_duration_sec > 3.0
        ? `<span class="badge badge-amber">⏱ 超3秒</span><button class="btn btn-xs btn-jump-cutpoint" data-shot-id="${sh.id}" title="跳到右侧切点/拆分位置">调整切点</button>`
        : "";
      const audioReviewBadge = sh.audio_review_needed
        ? `<span class="badge badge-red">⚠️ 实测音频待复核</span>`
        : "";

      const items = sh.dialogue_items || [];
      let dialogueHtml = "";
      if (items.length > 0) {
        const linesHtml = items
          .map((it) => {
            const perfHtml = it.speaking_performance
              ? `<div class="shot-perf-line"><strong>说话表演：</strong>${escapeHtml(it.speaking_performance)}</div>`
              : "";
            const compHtml = (it.companion_reactions || [])
              .map((cr) => {
                const carry = cr.carryover_shot ? `（承接：镜${escapeHtml(cr.carryover_shot)}）` : "";
                return `<div class="shot-comp-line"><strong>同伴[${escapeHtml(cr.companion || "同伴")}]：</strong>${escapeHtml(cr.reaction || "")}${carry}</div>`;
              })
              .join("");
            const vs = it.voice_source || (["画外延续", "内心独白(OS)"].includes(it.sound_type || sh.sound_type) ? "画外" : "画内");
            const mv = it.mouth_visible !== undefined && it.mouth_visible !== null ? Boolean(it.mouth_visible) : vs === "画内";
            const owner = it.lip_sync_owner || (mv ? (it.speaker || "说话人") : "无（画内闭口）");
            const noCountTag = it.counts_for_timing === false ? ` · 延续同句不重计` : "";
            return `<div style="margin-bottom:4px;">
              <strong>${escapeHtml(it.speaker || "未知角色")}</strong>
              <span class="badge badge-muted">${escapeHtml(it.sound_type || sh.sound_type)}</span>
              <span class="badge badge-muted">声音:${escapeHtml(vs)} · ${mv ? "嘴可见" : "嘴不可见"} · 口型:${escapeHtml(owner)}${escapeHtml(noCountTag)}</span>：
              “${escapeHtml(it.text)}”
              ${perfHtml}
              ${compHtml}
            </div>`;
          })
          .join("");
        dialogueHtml = `<div class="shot-dialogue-box">
          ${linesHtml}
          ${sh.audio_bridge ? `<div class="hint-text mt-6">声画跨镜：${escapeHtml(sh.audio_bridge)}</div>` : ""}
        </div>`;
      } else if (sh.dialogue_text) {
        dialogueHtml = `<div class="shot-dialogue-box">
            <strong>${escapeHtml(sh.dialogue_speaker || "未知角色")}</strong>
            <span class="badge badge-muted">${escapeHtml(sh.sound_type)}</span>：
            “${escapeHtml(sh.dialogue_text)}”
            ${sh.audio_bridge ? `<div class="hint-text mt-6">声画跨镜：${escapeHtml(sh.audio_bridge)}</div>` : ""}
          </div>`;
      } else {
        dialogueHtml = `<div class="hint-text mb-8">声音：${escapeHtml(sh.sound_type || "同期声/无对白")}${sh.audio_bridge ? " · " + escapeHtml(sh.audio_bridge) : ""}</div>`;
      }

      const voCoverBtn = (tm.is_empty_shot || tm.spoken_char_count === 0)
        ? `<button class="btn btn-xs btn-toggle-vo-cover" data-shot-id="${sh.id}" title="切换是否由上镜台词口播覆盖（不另加时）">${tm.voiceover_covered ? "取消覆盖" : "口播覆盖"}</button>`
        : "";
      const extraInfo = tm.extra_action_sec_raw > 0 ? ` ｜ 动作/停顿 ${tm.extra_action_sec.toFixed(1)} 秒` : "";
      const measInfo = tm.has_measured_audio ? ` ｜ 实测音频 ${tm.measured_audio_sec.toFixed(1)} 秒（以实测排镜）` : "";

      const compIssues = sh.composition_issues || [];
      const errCnt = compIssues.filter((i) => i.level === "error").length;
      const compWarnBadge = errCnt > 0
        ? `<span class="badge badge-amber">⚠️ 构图/口型冲突 ${errCnt} 项</span>`
        : sh.composition_recheck_needed
        ? `<span class="badge badge-amber">⚠️ 请重新核对构图</span>`
        : "";
      const covWarnBadge = sh.coverage_warning
        ? `<span class="badge badge-amber">⚠️ 原口播来源失效</span>`
        : "";
      const unconfirmedComp = isShotCompositionUnconfirmedLocal(sh);
      const inStr = (sh.in_frame_characters || []).length
        ? sh.in_frame_characters.map((c) => `${escapeHtml(c.name || "?")}(${escapeHtml(c.visible_range || c.screen_pos || "-")})`).join("；")
        : "待确认";
      const offStr = (sh.off_frame_characters || []).length
        ? sh.off_frame_characters.map((c) => escapeHtml(c.name || "?")).join("、")
        : (unconfirmedComp ? "待确认" : "无");
      const fgStr = escapeHtml(foregroundDisplayLabelLocal(sh));
      const eyeStr = (sh.eyelines || []).length
        ? sh.eyelines.map((e) => `${escapeHtml(e.character || "?")}→${escapeHtml(e.target || "-")}(${escapeHtml(e.screen_direction || "-")})`).join("；")
        : "待确认";
      const entryStr = sh.entry_mode === "continuous"
        ? `连续镜头${(sh.timeline_beats || []).length ? `(${sh.timeline_beats.length}节点)` : ""}`
        : "硬切";

      const szText = (sh.start_shot_size || sh.end_shot_size)
        ? `${sh.shot_size}（起:${sh.start_shot_size || sh.shot_size}→落:${sh.end_shot_size || sh.shot_size}）`
        : sh.shot_size;

      return `<div class="shot-card ${isAct ? "active" : ""} ${lockedClass}" data-shot-id="${sh.id}">
        <div class="shot-card-top">
          <div class="shot-card-badges">
            <span class="badge badge-blue">镜 ${escapeHtml(sh.shot_code)}</span>
            ${originBadge}
            ${emptyBadge}
            ${lockBadge}
            ${covWarnBadge}
            ${compWarnBadge}
            <span class="badge badge-muted">${escapeHtml(szText)} · ${escapeHtml(sh.angle)}</span>
            ${durBadge}
            ${over3Badge}
            ${audioReviewBadge}
          </div>
          <div class="shot-card-actions">
            ${voCoverBtn}
            <button class="btn btn-xs btn-insert-before" data-idx="${idx}" title="在此镜前插入新镜">+前插</button>
            <button class="btn btn-xs btn-move-up" data-idx="${idx}" ${idx === 0 ? "disabled" : ""} title="上移">↑</button>
            <button class="btn btn-xs btn-move-down" data-idx="${idx}" ${idx === seg.shots.length - 1 ? "disabled" : ""} title="下移">↓</button>
            <button class="btn btn-xs btn-toggle-lock" data-shot-id="${sh.id}" title="锁定/解锁整镜">${sh.locked ? "解锁" : "🔒锁镜"}</button>
            <button class="btn btn-xs btn-del-shot" data-shot-id="${sh.id}" title="删除镜头">删</button>
          </div>
        </div>
        <div class="shot-timing-strip">口播 ${tm.spoken_char_count} 字 ｜ 预计口播 ${tm.voiceover_sec.toFixed(1)} 秒 ｜ 独立空镜 ${tm.independent_empty_sec.toFixed(1)} 秒${extraInfo}${measInfo}</div>
        <div class="shot-comp-strip">画内：${inStr} ｜ 画外：${offStr} ｜ 前景：${fgStr} ｜ 视线：${eyeStr} ｜ 切入：${entryStr}</div>
        ${sh.coverage_warning ? `<div class="hint-text" style="color:#fbbf24;margin-bottom:4px;">⚠️ ${escapeHtml(sh.coverage_warning)}</div>` : ""}
        <div class="shot-subject">${escapeHtml(sh.subject_action || "（待补全画面描述）")}</div>
        ${dialogueHtml}
        <div class="shot-meta-grid">
          <div>机位：${escapeHtml(sh.camera_position || "-")}</div>
          <div>运镜：${escapeHtml(sh.camera_move || "-")}</div>
          <div>灯光：${escapeHtml(sh.lighting || "-")}</div>
          <div>焦点：${escapeHtml(sh.focus_depth || "-")}</div>
          <div>切入：${escapeHtml(sh.cut_in || "-")}</div>
          <div>切出：${escapeHtml(sh.cut_out || "-")}</div>
        </div>
        ${sh.audience_gain ? `<div class="hint-text mt-6"><strong>观众会多看懂：</strong>${escapeHtml(sh.audience_gain)}</div>` : ""}
        ${sh.director_note ? `<div class="hint-text mt-6"><strong>导演备注：</strong>${escapeHtml(sh.director_note)}</div>` : ""}
        ${sh.source_quote ? `<div class="hint-text mt-6">原文依据：${escapeHtml(sh.source_quote)}</div>` : ""}
      </div>`;
    })
    .join("");

  listEl.querySelectorAll(".shot-card").forEach((card) => {
    card.addEventListener("click", () => selectShot(card.dataset.shotId, true));
  });
  listEl.querySelectorAll(".btn-jump-cutpoint").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      jumpToCutPointEditor(btn.dataset.shotId);
    });
  });
  listEl.querySelectorAll(".btn-insert-before").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      insertShotAt(Number(btn.dataset.idx));
    });
  });
  listEl.querySelectorAll(".btn-move-up").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      moveShot(Number(btn.dataset.idx), -1);
    });
  });
  listEl.querySelectorAll(".btn-move-down").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      moveShot(Number(btn.dataset.idx), 1);
    });
  });
  listEl.querySelectorAll(".btn-toggle-lock").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleWholeShotLock(btn.dataset.shotId);
    });
  });
  listEl.querySelectorAll(".btn-toggle-vo-cover").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleVoiceoverCover(btn.dataset.shotId);
    });
  });
  listEl.querySelectorAll(".btn-del-shot").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      deleteShot(btn.dataset.shotId);
    });
  });
  renderSegmentTimingFooter();
  renderBoundaryContinuityBanner();
}

function renderRightPane() {
  renderCandidatePlans();
  renderInspector();
  renderSupplements();
  directorStrategy.onContext();
  storyboardAudit.onContext();
}

function renderCandidatePlans() {
  const seg = getCurrentSegment();
  directorStrategy.renderPlanSelection();
  const container = $("candidatePlansContainer");
  const metaEl = $("planGenMeta");
  if (!seg) {
    container.innerHTML = "";
    metaEl.textContent = "";
    return;
  }
  const plans = seg.candidate_plans || {};
  if (!plans.schemeA && !plans.schemeB) {
    metaEl.textContent = "尚无候选方案。点击上方按钮生成两套有真实剪辑/调度差异的拍法，采用前不会覆盖当前镜头。";
    container.innerHTML = `<div class="empty-state">提示：若你已锁定某镜或某字段，重新搭配时将严格保留锁定项与逐字台词。</div>`;
    return;
  }

  metaEl.textContent = `最近生成：${plans.generatedAt || "-"} · 来源：${plans.modelUsed || "-"} · 当前选用：${
    plans.activeScheme === "A" ? "方案 A" : plans.activeScheme === "B" ? "方案 B" : "自定义混合"
  }`;
  if (plans.directorStrategy) {
    metaEl.textContent += ` · 导演策略：${plans.directorStrategy.name}（${plans.directorStrategy.duration}秒参考）`;
  }

  const renderScheme = (key, scheme) => {
    if (!scheme) return "";
    const isAct = plans.activeScheme === key;
    const shotsHtml = (scheme.shots || [])
      .map((sh, idx) => {
        const sugBadge = sh.is_director_suggestion ? `<span class="badge badge-purple">编导建议</span>` : "";
        const retBadge = sh.retention_mode ? `<span class="badge badge-muted">${escapeHtml(sh.retention_mode)}</span>` : "";
        const covBadge = sh.voiceover_covered ? `<span class="badge badge-green">口播覆盖·不另加时</span>` : "";
        const lockTag = sh.locked ? `<span class="badge badge-amber">🔒 锁定保留</span>` : "";
        const shootTarget = sh.shoot_target || sh.start_subject || "";
        const inSummary = (sh.in_frame_characters || []).length
          ? sh.in_frame_characters.map((c) => `${c.name}(${c.visible_range || c.screen_pos || "画内"})`).join("、")
          : "";
        const offSummary = (sh.off_frame_characters || []).length
          ? sh.off_frame_characters.map((c) => `${c.name}(${c.role_in_shot || "画外"})`).join("、")
          : "";
        const items = sh.dialogue_items || [];
        let candDlgHtml = "";
        if (items.length > 0) {
          candDlgHtml = items
            .map(
              (it) => `<div class="hint-text mt-6"><strong>${escapeHtml(it.speaker || "")}</strong>（${escapeHtml(it.sound_type || sh.sound_type)}）：“${escapeHtml(it.text)}”</div>`
            )
            .join("");
        } else if (sh.dialogue_text) {
          candDlgHtml = `<div class="hint-text mt-6"><strong>${escapeHtml(sh.dialogue_speaker || "")}</strong>（${escapeHtml(sh.sound_type)}）：“${escapeHtml(sh.dialogue_text)}”</div>`;
        } else {
          candDlgHtml = `<div class="hint-text mt-6">声音：${escapeHtml(sh.sound_type)}</div>`;
        }
        return `<div class="cand-shot">
          <div class="cand-shot-head">
            <div>
              <span class="badge badge-blue">镜 ${escapeHtml(sh.shot_code)}</span>
              <span class="badge badge-muted">推荐景别：${escapeHtml(sh.shot_size)} · ${escapeHtml(sh.angle)}</span>
              ${retBadge} ${covBadge} ${sugBadge} ${lockTag}
            </div>
            <button class="btn btn-xs btn-adopt-single" data-scheme="${key}" data-idx="${idx}">仅采用此镜</button>
          </div>
          ${shootTarget ? `<div class="hint-text"><strong>拍摄对象：</strong>${escapeHtml(shootTarget)}${inSummary ? ` ｜ 画内：${escapeHtml(inSummary)}` : ""}${offSummary ? ` ｜ 画外：${escapeHtml(offSummary)}` : ""}</div>` : ""}
          <div>${escapeHtml(sh.subject_action)}</div>
          ${sh.visible_change ? `<div class="hint-text"><strong>具体可见变化：</strong>${escapeHtml(sh.visible_change)}</div>` : ""}
          ${sh.audience_gain ? `<div class="hint-text"><strong>观众会多看懂：</strong>${escapeHtml(sh.audience_gain)}</div>` : ""}
          ${sh.director_note ? `<div class="hint-text"><strong>理由 / 导演备注：</strong>${escapeHtml(sh.director_note)}</div>` : ""}
          ${candDlgHtml}
          <div class="hint-text">运镜：${escapeHtml(sh.camera_move)}</div>
          <div class="hint-text">切点/声画：入：${escapeHtml(sh.cut_in)} ｜ 出：${escapeHtml(sh.cut_out)} ｜ ${escapeHtml(sh.audio_bridge)}（约 ${escapeHtml(sh.estimated_duration_sec)} 秒·估算）</div>
        </div>`;
      })
      .join("");

    return `<div class="scheme-card ${isAct ? "active-scheme" : ""}">
      <div class="scheme-head">
        <div class="scheme-title">${escapeHtml(scheme.scheme_name || "方案 " + key)}</div>
        <button class="btn btn-xs btn-primary btn-adopt-scheme" data-scheme="${key}">采用整套方案 ${key}</button>
      </div>
      <div class="scheme-rationale">
        <div><strong>观众注意力放在哪：</strong>${escapeHtml(scheme.attention_focus || "-")}</div>
        <div><strong>关键切点为什么落在这：</strong>${escapeHtml(scheme.cut_rationale || "-")}</div>
      </div>
      ${shotsHtml}
    </div>`;
  };

  container.innerHTML = renderScheme("A", plans.schemeA) + renderScheme("B", plans.schemeB);

  container.querySelectorAll(".btn-adopt-scheme").forEach((btn) => {
    btn.addEventListener("click", () => adoptPlan(btn.dataset.scheme, null));
  });
  container.querySelectorAll(".btn-adopt-single").forEach((btn) => {
    btn.addEventListener("click", () => adoptPlan(btn.dataset.scheme, Number(btn.dataset.idx)));
  });
}

function renderInspector() {
  const sh = getCurrentShot();
  const empty = $("shotInspectorEmpty");
  const form = $("shotInspectorForm");
  if (!sh) {
    form.dataset.editingShotId = "";
    empty.classList.remove("hidden");
    form.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");
  form.classList.remove("hidden");
  form.dataset.editingShotId = sh.id;

  $("inspShotLabel").textContent = `镜 ${sh.shot_code}`;
  $("inspLockedWhole").checked = Boolean(sh.locked);
  $("inspShotCode").value = sh.shot_code || "";
  $("inspIsSuggestion").checked = Boolean(sh.is_director_suggestion);
  $("inspSourceQuote").value = sh.source_quote || "";
  $("inspSubjectAction").value = sh.subject_action || "";
  ensureSelectOption($("inspShotSize"), sh.shot_size || "中近景");
  $("inspStartSubject").value = sh.start_subject || "";
  $("inspEndSubject").value = sh.end_subject || "";
  $("inspStartShotSize").value = sh.start_shot_size || "";
  $("inspEndShotSize").value = sh.end_shot_size || "";
  ensureSelectOption($("inspAngle"), sh.angle || "平视");
  $("inspCameraPosition").value = sh.camera_position || "";
  $("inspCameraMove").value = sh.camera_move || "";
  $("inspLighting").value = sh.lighting || "";
  $("inspFocusDepth").value = sh.focus_depth || "";
  ensureSelectOption($("inspSoundType"), sh.sound_type || "画内对白");
  $("inspSpeaker").value = sh.dialogue_speaker || "";
  $("inspDialogueText").value = sh.dialogue_text || "";
  $("inspAudioBridge").value = sh.audio_bridge || "";
  $("inspCutIn").value = sh.cut_in || "";
  $("inspCutOut").value = sh.cut_out || "";
  $("inspIsEmptyShot").checked = Boolean(sh.is_empty_shot);
  $("inspVoiceoverCovered").checked = Boolean(sh.voiceover_covered);
  $("inspEmptyShotSec").value = sh.empty_shot_sec ?? 1.0;
  $("inspExtraActionSec").value = sh.extra_action_sec ?? 0.0;
  $("inspMeasuredAudioSec").value = sh.measured_audio_sec !== null && sh.measured_audio_sec !== undefined ? sh.measured_audio_sec : "";
  $("inspDuration").value = sh.estimated_duration_sec ?? 0.0;
  $("inspAudienceGain").value = sh.audience_gain || "";
  $("inspDirectorNote").value = sh.director_note || "";
  updateInspectorTimingReadout(sh);

  renderDialoguePerfEditor(sh);
  renderCompositionEditor(sh);

  const lockedSet = new Set(sh.locked_fields || []);
  $("inspStartSubject").disabled = sh.locked || lockedSet.has("start_subject");
  $("inspEndSubject").disabled = sh.locked || lockedSet.has("end_subject");
  form.querySelectorAll(".field-lock-btn").forEach((btn) => {
    const isLocked = lockedSet.has(btn.dataset.field);
    btn.classList.toggle("locked", isLocked);
    btn.textContent = isLocked ? "🔒" : "🔓";
  });
}

function updateInspectorCompositionIssues(sh) {
  const badge = $("inspCompValidationBadge");
  const box = $("inspCompIssuesList");
  const recheckBox = $("inspRecheckNotice");
  const recheckReason = $("inspRecheckReasonText");
  if (!badge || !box || !sh) return;

  if (recheckBox && recheckReason) {
    if (sh.composition_recheck_needed && sh.composition_recheck_reason) {
      recheckReason.textContent = `⚠️ ${sh.composition_recheck_reason}`;
      recheckBox.classList.remove("hidden");
    } else {
      recheckBox.classList.add("hidden");
    }
  }

  const issues = sh.composition_issues || [];
  const errors = issues.filter((i) => i.level === "error");
  if (issues.length === 0) {
    if (isShotCompositionUnconfirmedLocal(sh)) {
      badge.className = "badge badge-muted";
      badge.textContent = "待确认";
    } else {
      badge.className = "badge badge-green";
      badge.textContent = "校验通过";
    }
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  badge.className = errors.length > 0 ? "badge badge-amber" : "badge badge-blue";
  badge.textContent = errors.length > 0 ? `⚠️ 冲突 ${errors.length} 项` : `提示 ${issues.length} 项`;
  box.classList.remove("hidden");
  box.innerHTML = issues
    .map((i) => `<div class="${i.level === "info" ? "comp-issue-info" : ""}">${i.level === "info" ? "ℹ️" : "⚠️"} ${escapeHtml(i.message)}</div>`)
    .join("");
}

function scheduleCompositionArraySave(shotId, fieldName) {
  if (!shotId) return;
  const sh = findShotByIdInProject(shotId);
  if (!sh) return;
  let arr = [];
  if (fieldName === "in_frame_characters") {
    arr = Array.from($("inspInFrameWrap").querySelectorAll(".comp-row")).map((row) => ({
      name: row.querySelector(`[data-cf="name"]`)?.value || "",
      stance: row.querySelector(`[data-cf="stance"]`)?.value || "",
      screen_pos: row.querySelector(`[data-cf="screen_pos"]`)?.value || "",
      visible_range: row.querySelector(`[data-cf="visible_range"]`)?.value || "",
    }));
  } else if (fieldName === "off_frame_characters") {
    arr = Array.from($("inspOffFrameWrap").querySelectorAll(".comp-row")).map((row) => ({
      name: row.querySelector(`[data-cf="name"]`)?.value || "",
      role_in_shot: row.querySelector(`[data-cf="role_in_shot"]`)?.value || "",
    }));
  } else if (fieldName === "foreground_characters") {
    arr = Array.from($("inspForegroundWrap").querySelectorAll(".comp-row")).map((row) => ({
      name: row.querySelector(`[data-cf="name"]`)?.value || "",
      body_part: row.querySelector(`[data-cf="body_part"]`)?.value || "",
      screen_edge: row.querySelector(`[data-cf="screen_edge"]`)?.value || "",
      frame_share: row.querySelector(`[data-cf="frame_share"]`)?.value || "",
    }));
  } else if (fieldName === "eyelines") {
    arr = Array.from($("inspEyelinesWrap").querySelectorAll(".comp-row")).map((row) => ({
      character: row.querySelector(`[data-cf="character"]`)?.value || "",
      target: row.querySelector(`[data-cf="target"]`)?.value || "",
      screen_direction: row.querySelector(`[data-cf="screen_direction"]`)?.value || "",
    }));
  } else if (fieldName === "timeline_beats") {
    arr = Array.from($("inspTimelineBeatsWrap").querySelectorAll(".comp-row")).map((row) => ({
      time_mark: row.querySelector('[data-cf="time_mark"]')?.value || "",
      character: row.querySelector('[data-cf="character"]')?.value || "",
      visibility: row.querySelector('[data-cf="visibility"]')?.value || "",
      event: row.querySelector(`[data-cf="event"]`)?.value || "",
    }));
  }
  sh[fieldName] = arr;
  if (fieldName === "foreground_characters" && arr.length > 0 && sh.foreground_status !== "specified") {
    sh.foreground_status = "specified";
    $("inspForegroundStatus").value = "specified";
  }
  updateInspectorCompositionIssues(sh);
  renderCurrentShots();

  const existing = state.pendingSaves.get(shotId);
  if (existing) clearTimeout(existing.timer);
  const patch = { ...(existing?.patch || {}), [fieldName]: arr };
  if (fieldName === "foreground_characters" && arr.length > 0) {
    patch.foreground_status = "specified";
  }
  $("autosaveBadge").textContent = "保存中…";
  const timer = setTimeout(() => {
    const cur = state.pendingSaves.get(shotId);
    if (!cur) return;
    state.pendingSaves.delete(shotId);
    commitShotPatch(shotId, cur.patch);
  }, 240);
  state.pendingSaves.set(shotId, { timer, patch });
}

function renderCompositionEditor(sh) {
  if (!$("inspInFrameWrap")) return;
  $("inspForegroundStatus").value = sh.foreground_status || "unconfirmed";
  $("inspEntryMode").value = sh.entry_mode || "cut";
  $("inspReferenceUsage").value = sh.reference_usage || "";

  const inChars = sh.in_frame_characters || [];
  $("inspInFrameWrap").innerHTML = inChars.length
    ? inChars.map((c, idx) => `<div class="comp-row" data-field="in_frame_characters" data-idx="${idx}">
        <input type="text" class="text-input comp-input" data-field="in_frame_characters" data-cf="name" value="${escapeHtml(c.name || "")}" placeholder="角色（如：甲）" style="max-width:85px;" />
        <input type="text" class="text-input comp-input" data-field="in_frame_characters" data-cf="stance" value="${escapeHtml(c.stance || "")}" placeholder="站位（如：桌左侧站立）" />
        <input type="text" class="text-input comp-input" data-field="in_frame_characters" data-cf="screen_pos" value="${escapeHtml(c.screen_pos || "")}" placeholder="画面位置（如：画面左缘）" />
        <input type="text" class="text-input comp-input" data-field="in_frame_characters" data-cf="visible_range" value="${escapeHtml(c.visible_range || "")}" placeholder="可见范围（如：只露左肩背/半身）" />
        <button type="button" class="btn btn-xs btn-del-comp-row" data-field="in_frame_characters" data-idx="${idx}">删</button>
      </div>`).join("")
    : `<div class="hint-text">待确认（未添加画内人物；只露手/肩/背也请点击「+ 画内人物」列出）</div>`;

  const offChars = sh.off_frame_characters || [];
  $("inspOffFrameWrap").innerHTML = offChars.length
    ? offChars.map((c, idx) => `<div class="comp-row" data-field="off_frame_characters" data-idx="${idx}">
        <input type="text" class="text-input comp-input" data-field="off_frame_characters" data-cf="name" value="${escapeHtml(c.name || "")}" placeholder="画外角色" style="max-width:95px;" />
        <input type="text" class="text-input comp-input" data-field="off_frame_characters" data-cf="role_in_shot" value="${escapeHtml(c.role_in_shot || "")}" placeholder="作用（提供画外对白/视线目标；全程不含肩背倒影）" />
        <button type="button" class="btn btn-xs btn-del-comp-row" data-field="off_frame_characters" data-idx="${idx}">删</button>
      </div>`).join("")
    : `<div class="hint-text">${isShotCompositionUnconfirmedLocal(sh) ? "待确认" : "无画外人物"}</div>`;

  const fgStatus = sh.foreground_status || "unconfirmed";
  const fgChars = sh.foreground_characters || [];
  if (fgStatus === "none") {
    $("inspForegroundWrap").innerHTML = `<div class="hint-text">已确认：无前景人物（前景道具请写入画面或运镜描述）。</div>`;
  } else if (fgChars.length > 0) {
    $("inspForegroundWrap").innerHTML = fgChars.map((c, idx) => `<div class="comp-row" data-field="foreground_characters" data-idx="${idx}">
        <input type="text" class="text-input comp-input" data-field="foreground_characters" data-cf="name" value="${escapeHtml(c.name || "")}" placeholder="角色" style="max-width:85px;" />
        <input type="text" class="text-input comp-input" data-field="foreground_characters" data-cf="body_part" value="${escapeHtml(c.body_part || "")}" placeholder="身体局部（如：左肩背/手）" />
        <input type="text" class="text-input comp-input" data-field="foreground_characters" data-cf="screen_edge" value="${escapeHtml(c.screen_edge || "")}" placeholder="画缘（如：左缘）" style="max-width:95px;" />
        <input type="text" class="text-input comp-input" data-field="foreground_characters" data-cf="frame_share" value="${escapeHtml(c.frame_share || "")}" placeholder="占幅（如：约占1/5）" style="max-width:105px;" />
        <button type="button" class="btn btn-xs btn-del-comp-row" data-field="foreground_characters" data-idx="${idx}">删</button>
      </div>`).join("");
  } else {
    $("inspForegroundWrap").innerHTML = `<div class="hint-text">${fgStatus === "specified" ? "请点击「+ 前景局部」填写角色与身体局部" : "待确认（请选择「无前景人物」或点击「+ 前景局部」）"}</div>`;
  }

  const eyelines = sh.eyelines || [];
  $("inspEyelinesWrap").innerHTML = eyelines.length
    ? eyelines.map((e, idx) => `<div class="comp-row" data-field="eyelines" data-idx="${idx}">
        <input type="text" class="text-input comp-input" data-field="eyelines" data-cf="character" value="${escapeHtml(e.character || "")}" placeholder="角色" style="max-width:85px;" />
        <input type="text" class="text-input comp-input" data-field="eyelines" data-cf="target" value="${escapeHtml(e.target || "")}" placeholder="看向谁或什么" />
        <input type="text" class="text-input comp-input" data-field="eyelines" data-cf="screen_direction" value="${escapeHtml(e.screen_direction || "")}" placeholder="朝向画面哪一侧（如：朝画面左侧）" />
        <button type="button" class="btn btn-xs btn-del-comp-row" data-field="eyelines" data-idx="${idx}">删</button>
      </div>`).join("")
    : `<div class="hint-text">待确认（点击「+ 视线」填写看向对象与屏幕方向）</div>`;

  const beats = sh.timeline_beats || [];
  const beatsLocked = sh.locked || (sh.locked_fields || []).some((field) => ["entry_mode", "timeline_beats"].includes(field));
  const disabled = beatsLocked ? "disabled" : "";
  $("btnAddTimelineBeat").disabled = beatsLocked;
  $("inspTimelineBeatsWrap").innerHTML = beats.length
    ? beats.map((b, idx) => `<div class="comp-row" data-field="timeline_beats" data-idx="${idx}">
        <input type="text" class="text-input comp-input" data-field="timeline_beats" data-cf="time_mark" value="${escapeHtml(b.time_mark || "")}" placeholder="镜内秒数" aria-label="镜内秒数" style="max-width:100px;" ${disabled} />
        <input type="text" class="text-input comp-input" data-field="timeline_beats" data-cf="character" value="${escapeHtml(b.character || "")}" placeholder="角色" aria-label="进出画角色" style="max-width:100px;" ${disabled} />
        <select class="select-input comp-input" data-field="timeline_beats" data-cf="visibility" aria-label="进出画动作" ${disabled}>
          <option value="" ${!b.visibility ? "selected" : ""}>仅动作说明</option>
          <option value="enter" ${b.visibility === "enter" ? "selected" : ""}>入画</option>
          <option value="exit" ${b.visibility === "exit" ? "selected" : ""}>出画</option>
        </select>
        <input type="text" class="text-input comp-input" data-field="timeline_beats" data-cf="event" value="${escapeHtml(b.event || "")}" placeholder="方向或动作说明（选填）" aria-label="方向或动作说明" ${disabled} />
        <button type="button" class="btn btn-xs btn-del-comp-row" data-field="timeline_beats" data-idx="${idx}" ${disabled}>删</button>
      </div>`).join("")
    : "";

  const section = $("inspCompositionSection");
  section.querySelectorAll(".comp-input").forEach((el) => {
    el.addEventListener("input", () => scheduleCompositionArraySave(sh.id, el.dataset.field));
    el.addEventListener("change", () => scheduleCompositionArraySave(sh.id, el.dataset.field));
  });
  section.querySelectorAll(".btn-del-comp-row").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await flushPendingShotSave(sh.id);
      const cur = findShotByIdInProject(sh.id);
      if (!cur) return;
      const fld = btn.dataset.field;
      const idx = Number(btn.dataset.idx);
      const next = [...(cur[fld] || [])];
      next.splice(idx, 1);
      await commitShotPatch(sh.id, { [fld]: next });
      renderInspector();
    });
  });

  updateInspectorCompositionIssues(sh);
}

function renderDialoguePerfEditor(sh) {
  const itemsWrap = $("inspDialogueItemsWrap");
  const quickHeader = $("inspQuickDialogueHeader");
  const quickText = $("inspDialogueText");
  const items = sh.dialogue_items || [];

  if (items.length === 0) {
    itemsWrap.classList.add("hidden");
    itemsWrap.innerHTML = "";
    quickHeader.classList.remove("hidden");
    quickText.classList.remove("hidden");
    return;
  }

  quickHeader.classList.add("hidden");
  quickText.classList.add("hidden");
  itemsWrap.classList.remove("hidden");
  itemsWrap.dataset.dialogueVersion = sh.dialogue_version || "";

  const soundOpts = ["画内对白", "画外延续", "内心独白(OS)", "同期声/无对白", "混合"];
  itemsWrap.innerHTML = items
    .map((it, idx) => {
      const itemId = escapeHtml(it.id || "");
      const optsHtml = soundOpts
        .map((opt) => `<option value="${opt}" ${it.sound_type === opt ? "selected" : ""}>${opt}</option>`)
        .join("");
      const reactions = it.companion_reactions || [];
      const reactionsHtml = reactions
        .map(
          (cr, cIdx) => `<div class="companion-row" data-item-idx="${idx}" data-item-id="${itemId}" data-cr-idx="${cIdx}">
            <div class="companion-row-top">
              <input type="text" class="text-input cr-input" data-item-idx="${idx}" data-item-id="${itemId}" data-cr-idx="${cIdx}" data-cr-field="companion" value="${escapeHtml(cr.companion || "")}" placeholder="同伴姓名（如：店主）" style="flex:1;" />
              <input type="text" class="text-input cr-input" data-item-idx="${idx}" data-item-id="${itemId}" data-cr-idx="${cIdx}" data-cr-field="carryover_shot" value="${escapeHtml(cr.carryover_shot || "")}" placeholder="承接镜号（可选）" style="width:115px;" />
              <button type="button" class="btn btn-xs btn-del-cr" data-item-idx="${idx}" data-cr-idx="${cIdx}" title="删除该同伴反应">删</button>
            </div>
            <textarea rows="2" class="textarea-input cr-input" data-item-idx="${idx}" data-item-id="${itemId}" data-cr-idx="${cIdx}" data-cr-field="reaction" placeholder="例：听到金额时，原本要翻页的手停在页边，视线仍压在册子上（画内听者闭口，口型始终归实际说话人）">${escapeHtml(cr.reaction || "")}</textarea>
          </div>`
        )
        .join("");

      const vs = it.voice_source || (["画外延续", "内心独白(OS)"].includes(it.sound_type || sh.sound_type) ? "画外" : "画内");
      const mv = it.mouth_visible !== undefined && it.mouth_visible !== null ? Boolean(it.mouth_visible) : vs === "画内";
      const lipOwner = it.lip_sync_owner || (mv ? (it.speaker || "") : "无（画内闭口）");
      const countsTiming = it.counts_for_timing !== false;

      return `<div class="perf-card" data-item-idx="${idx}" data-item-id="${itemId}">
        <div class="perf-card-head">
          <span class="badge badge-blue">句 ${idx + 1}</span>
          <input type="text" class="text-input item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="speaker" value="${escapeHtml(it.speaker || "")}" placeholder="说话人" style="width:95px;" />
          <select class="select-input item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="sound_type" style="width:125px;">${optsHtml}</select>
          <button type="button" class="btn btn-xs btn-del-item" data-item-idx="${idx}" title="删除本句">删句</button>
        </div>
        <div class="voice-meta-row">
          <label>声音来自：
            <select class="select-input item-meta-input item-voice-source" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="voice_source" style="width:74px;">
              <option value="画内" ${vs === "画内" ? "selected" : ""}>画内</option>
              <option value="画外" ${vs === "画外" ? "selected" : ""}>画外</option>
            </select>
          </label>
          <label class="checkbox-inline"><input type="checkbox" class="item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="mouth_visible" ${mv ? "checked" : ""} /><span>嘴可见</span></label>
          <input type="text" class="text-input item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="lip_sync_owner" value="${escapeHtml(lipOwner)}" placeholder="口型归属" style="width:120px;" />
          <label class="checkbox-inline" title="若本句只是延续上一镜同一段口播且已在上一镜计时，可取消勾选避免重复计时长"><input type="checkbox" class="item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="counts_for_timing" ${countsTiming ? "checked" : ""} /><span>计入口播时长</span></label>
        </div>
        <textarea rows="2" class="textarea-input item-meta-input" data-item-idx="${idx}" data-item-id="${itemId}" data-item-field="text" placeholder="逐字台词">${escapeHtml(it.text || "")}</textarea>
        <div class="perf-sub-label">说话表演（意图、情绪变化、语速停顿、眼神与手势动作）</div>
        <textarea rows="2" class="textarea-input perf-only-input" data-item-idx="${idx}" data-item-id="${itemId}" data-perf-field="speaking_performance" placeholder="例：急着自证，开头抢答，说到金额时放慢半拍，盯着对方看反应">${escapeHtml(it.speaking_performance || "")}</textarea>
        <div class="perf-card-head">
          <span class="perf-sub-label">同伴反应（听到哪句/词做什么，画内听者闭口）</span>
          <button type="button" class="btn btn-xs btn-add-cr" data-item-idx="${idx}">+ 添加同伴反应</button>
        </div>
        <div class="companion-list">${reactionsHtml || `<div class="hint-text">独处或无同伴反应可留空；反应在下一镜可点击「+ 添加同伴反应」并填写承接镜号。</div>`}</div>
      </div>`;
    })
    .join("");

  itemsWrap.querySelectorAll(".perf-only-input, .cr-input").forEach((el) => {
    el.addEventListener("input", () => schedulePerformanceSave(sh.id));
    el.addEventListener("change", () => schedulePerformanceSave(sh.id));
  });
  itemsWrap.querySelectorAll(".item-meta-input").forEach((el) => {
    const handler = () => {
      if (el.dataset.itemField === "voice_source") {
        const card = el.closest(".perf-card");
        const mvCb = card?.querySelector(`[data-item-field="mouth_visible"]`);
        const ownerInp = card?.querySelector(`[data-item-field="lip_sync_owner"]`);
        const spInp = card?.querySelector(`[data-item-field="speaker"]`);
        if (el.value === "画外") {
          if (mvCb) mvCb.checked = false;
          if (ownerInp) ownerInp.value = "无（画内闭口）";
        } else {
          if (mvCb) mvCb.checked = true;
          if (ownerInp && spInp) ownerInp.value = spInp.value.trim() || ownerInp.value;
        }
      }
      scheduleDialogueItemsMetaSave(sh.id);
    };
    el.addEventListener("input", handler);
    el.addEventListener("change", handler);
  });
  itemsWrap.querySelectorAll(".btn-add-cr").forEach((btn) => {
    btn.addEventListener("click", () => addCompanionReaction(sh.id, Number(btn.dataset.itemIdx)));
  });
  itemsWrap.querySelectorAll(".btn-del-cr").forEach((btn) => {
    btn.addEventListener("click", () => removeCompanionReaction(sh.id, Number(btn.dataset.itemIdx), Number(btn.dataset.crIdx)));
  });
  itemsWrap.querySelectorAll(".btn-del-item").forEach((btn) => {
    btn.addEventListener("click", () => removeDialogueItem(sh.id, Number(btn.dataset.itemIdx)));
  });
}

function ensureSelectOption(selectEl, val) {
  if (!val) return;
  const exists = Array.from(selectEl.options).some((o) => o.value === val);
  if (!exists) {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = val;
    selectEl.appendChild(opt);
  }
  selectEl.value = val;
}

function renderSupplements() {
  const seg = getCurrentSegment();
  const listEl = $("supplementsList");
  const badge = $("supBadgeCount");
  if (!seg) {
    listEl.innerHTML = "";
    badge.classList.add("hidden");
    return;
  }
  const list = seg.supplement_suggestions || [];
  const pendingCount = list.filter((s) => s.status === "pending").length;
  if (pendingCount > 0) {
    badge.textContent = String(pendingCount);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }

  if (!list.length) {
    listEl.innerHTML = `<div class="empty-state">暂无补镜建议。若本段含小说原文，可点击上方「AI 对照原文查漏补镜」。</div>`;
    return;
  }

  listEl.innerHTML = list
    .map((sup) => {
      const isUnmatched = sup.validation_status === "unmatched" || sup.quote_valid === false || sup.target_valid === false;
      const statusBadge =
        sup.status === "adopted"
          ? `<span class="badge badge-green">已采用插入</span>`
          : sup.status === "dismissed"
          ? `<span class="badge badge-muted">已忽略</span>`
          : isUnmatched
          ? `<span class="badge badge-red">⚠ 依据未核验</span>`
          : `<span class="badge badge-amber">待决定</span>`;
      const warnBox = isUnmatched
        ? `<div class="info-box mt-6" style="border-color:#ef4444;color:#fca5a5;">
            ⚠️ 落库校验未通过：${escapeHtml(sup.validation_warning || "引文或插入镜号无效")}（不能直接采纳，请先修正或拒绝）
          </div>`
        : "";
      const actionBtns =
        sup.status === "pending"
          ? `<div class="tool-row mt-8">
              <button class="btn btn-xs btn-primary btn-adopt-sup" data-sup-id="${sup.id}" ${isUnmatched ? "disabled title='依据或插入镜号未通过核验，请先修正'" : ""}>采用此补镜并插入</button>
              ${isUnmatched ? `<button class="btn btn-xs btn-ghost btn-fix-sup" data-sup-id="${sup.id}">修正引文/镜号</button>` : ""}
              <button class="btn btn-xs btn-ghost btn-dismiss-sup" data-sup-id="${sup.id}">${isUnmatched ? "拒绝并忽略" : "暂不需要"}</button>
            </div>`
          : "";
      const shootTarget = sup.shoot_target || sup.start_subject || "";
      const retBadge = sup.retention_mode ? `<span class="badge badge-muted">${escapeHtml(sup.retention_mode)}</span>` : "";
      const inSummary = (sup.in_frame_characters || []).length
        ? sup.in_frame_characters.map((c) => `${c.name}(${c.visible_range || c.screen_pos || "画内"})`).join("、")
        : "";
      const offSummary = (sup.off_frame_characters || []).length
        ? sup.off_frame_characters.map((c) => `${c.name}(${c.role_in_shot || "画外"})`).join("、")
        : "";
      return `<div class="sup-card">
        <div class="cand-shot-head">
          <div>
            <span class="badge badge-purple">编导建议 · ${escapeHtml(sup.category || "细节")}</span>
            <span class="badge badge-blue">${escapeHtml(sup.insert_position_label || "建议插入")}</span>
            <span class="badge badge-muted">推荐景别：${escapeHtml(sup.shot_size)}</span>
            ${retBadge}
          </div>
          ${statusBadge}
        </div>
        ${warnBox}
        <div class="sup-quote"><strong>依据原文：</strong>${escapeHtml(sup.source_quote || "无")}</div>
        ${shootTarget ? `<div><strong>拍摄对象：</strong>${escapeHtml(shootTarget)}${inSummary ? ` ｜ 画内：${escapeHtml(inSummary)}` : ""}${offSummary ? ` ｜ 画外：${escapeHtml(offSummary)}` : ""}</div>` : ""}
        <div><strong>建议画面：</strong>${escapeHtml(sup.visual_subject || "")}</div>
        ${sup.visible_change ? `<div class="hint-text"><strong>具体可见变化：</strong>${escapeHtml(sup.visible_change)}</div>` : ""}
        <div class="sup-gain"><strong>观众会多看懂：</strong>${escapeHtml(sup.audience_gain || "")}</div>
        <div class="hint-text">建议规格：${escapeHtml(sup.shot_size)} / ${escapeHtml(sup.angle)} / ${escapeHtml(sup.sound_type)} · 约 ${escapeHtml(sup.estimated_duration_sec ?? 1.0)} 秒（估算）</div>
        <div class="hint-text">切点：入：${escapeHtml(sup.cut_in || "")} ｜ 出：${escapeHtml(sup.cut_out || "")}</div>
        ${sup.voiceover_covered ? '<div class="hint-text"><strong>口播覆盖：</strong>承接前镜对白尾音 · 不另加时</div>' : ""}
        <div class="hint-text">理由：${escapeHtml(sup.reason || "")}</div>
        ${actionBtns}
      </div>`;
    })
    .join("");

  listEl.querySelectorAll(".btn-adopt-sup").forEach((btn) => {
    btn.addEventListener("click", () => adoptSupplement(btn.dataset.supId));
  });
  listEl.querySelectorAll(".btn-fix-sup").forEach((btn) => {
    btn.addEventListener("click", () => fixSupplementPrompt(btn.dataset.supId));
  });
  listEl.querySelectorAll(".btn-dismiss-sup").forEach((btn) => {
    btn.addEventListener("click", () => dismissSupplement(btn.dataset.supId));
  });
}

async function moveShot(idx, delta) {
  const seg = getCurrentSegment();
  if (!seg) return;
  const ids = seg.shots.map((s) => s.id);
  const nextIdx = idx + delta;
  if (nextIdx < 0 || nextIdx >= ids.length) return;
  const [item] = ids.splice(idx, 1);
  ids.splice(nextIdx, 0, item);
  try {
    const data = await api(`/api/segments/${seg.id}/shots/reorder`, {
      method: "PUT",
      body: JSON.stringify({ shot_ids: ids }),
    });
    replaceSegmentInTree(data.segment);
    markSaved();
    renderTree();
    renderCurrentShots();
    if ($("shotInspectorForm")?.dataset?.editingShotId) {
      const curSh = getCurrentShot();
      if (curSh) renderInspector();
    }
    if (data.coverage_warnings?.length) {
      showAlert("口播覆盖来源已变更，请重新核验", data.coverage_warnings.join("\n"));
    }
  } catch (e) {
    showAlert("调序失败", e.message);
  }
}

async function toggleWholeShotLock(shotId) {
  const seg = getCurrentSegment();
  const sh = (seg?.shots || []).find((s) => s.id === shotId);
  if (!sh) return;
  try {
    const data = await api(`/api/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify({ locked: !sh.locked }),
    });
    replaceSegmentInTree(data.segment);
    markSaved();
    renderTree();
    renderCurrentShots();
    renderInspector();
  } catch (e) {
    showAlert("锁定操作失败", e.message);
  }
}

async function deleteShot(shotId) {
  const seg = getCurrentSegment();
  if (!seg) return;
  try {
    const delRes = await api(`/api/shots/${shotId}`, { method: "DELETE" });
    const treeData = await api(`/api/projects/${state.activeProject.id}`);
    state.activeProject = treeData.project;
    const updatedSeg = getCurrentSegment();
    if (state.cursor.shotId === shotId) {
      state.cursor.shotId = updatedSeg?.shots?.[0]?.id || null;
      persistCursor();
    }
    markSaved();
    renderAll();
    if (delRes.coverage_warnings?.length) {
      showAlert("口播覆盖来源已删除，请确认是否重新关联", delRes.coverage_warnings.join("\n"));
    }
  } catch (e) {
    showAlert("删除镜头失败", e.message);
  }
}

async function adoptPlan(scheme, shotIndex) {
  await flushAllPendingShotSaves();
  const seg = getCurrentSegment();
  if (!seg) return;
  try {
    const payload = { scheme };
    if (shotIndex !== null) {
      payload.shot_index = shotIndex;
      if (state.cursor.shotId) payload.target_shot_id = state.cursor.shotId;
    }
    const data = await api(`/api/segments/${seg.id}/adopt-plan`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    replaceSegmentInTree(data.segment);
    if (!data.segment.shots.some((s) => s.id === state.cursor.shotId)) {
      state.cursor.shotId = data.segment.shots[0]?.id || null;
      persistCursor();
    }
    markSaved("已采用并自动保存");
    renderAll();
    if (data.recheck_warnings?.length) {
      showAlert("方案已采用（已保留构图，请重新核对）", data.recheck_warnings.join("\n"));
    } else {
      showAlert("已更新当前拍法", shotIndex === null ? `已采用整套方案 ${scheme}（锁定项已保留）。` : `已将方案 ${scheme} 的第 ${shotIndex + 1} 镜写入当前拍法。`, "info");
    }
  } catch (e) {
    showAlert("采用方案失败", e.message);
  }
}

async function adoptSupplement(supId) {
  const seg = getCurrentSegment();
  if (!seg) return;
  try {
    const data = await api(`/api/segments/${seg.id}/adopt-supplement`, {
      method: "POST",
      body: JSON.stringify({ suggestion_id: supId }),
    });
    replaceSegmentInTree(data.segment);
    state.cursor.shotId = data.shot.id;
    persistCursor();
    markSaved("已插入补镜并保存");
    renderAll();
  } catch (e) {
    showAlert("插入补镜失败", e.message);
  }
}

async function dismissSupplement(supId) {
  const seg = getCurrentSegment();
  if (!seg) return;
  try {
    const data = await api(`/api/segments/${seg.id}/dismiss-supplement`, {
      method: "POST",
      body: JSON.stringify({ suggestion_id: supId }),
    });
    replaceSegmentInTree(data.segment);
    renderSupplements();
  } catch (e) {
    showAlert("操作失败", e.message);
  }
}

async function insertShotAt(insertAt) {
  await flushAllPendingShotSaves();
  const seg = getCurrentSegment();
  if (!seg) return;
  const nextCode = `插${(seg.shots?.length || 0) + 1}`;
  try {
    const data = await api(`/api/segments/${seg.id}/shots`, {
      method: "POST",
      body: JSON.stringify({
        shot: { shot_code: nextCode, subject_action: "新插入镜头：请填写画面与动作" },
        insert_at: insertAt,
      }),
    });
    replaceSegmentInTree(data.segment);
    selectShot(data.shot.id, true);
  } catch (e) {
    showAlert("插入镜头失败", e.message);
  }
}

async function fixSupplementPrompt(supId) {
  const seg = getCurrentSegment();
  const sup = (seg?.supplement_suggestions || []).find((s) => s.id === supId);
  if (!sup) return;
  const newQuote = prompt("请输入本段原文中真实存在的依据原句：", sup.source_quote || "");
  if (newQuote === null) return;
  const newCode = prompt("请输入当前段落内有效插入镜号（或输入“开头”）：", sup.insert_after_shot_code || "");
  if (newCode === null) return;
  try {
    const data = await api(`/api/segments/${seg.id}/fix-supplement`, {
      method: "POST",
      body: JSON.stringify({ suggestion_id: supId, source_quote: newQuote, insert_after_shot_code: newCode }),
    });
    replaceSegmentInTree(data.segment);
    renderSupplements();
  } catch (e) {
    showAlert("修正补镜失败", e.message);
  }
}

function updateInspectorTimingReadout(sh) {
  const box = $("inspTimingReadout");
  if (!box || !sh) return;
  const seg = getCurrentSegment();
  const shots = seg?.shots || [sh];
  const { shotTimings } = computeSegmentTimingSummary(shots, getActiveTimingMode());
  const idx = shots.findIndex((s) => s.id === sh.id);
  const tm = idx >= 0 ? shotTimings[idx] : computeShotTimingLocal(sh, null, getActiveTimingMode());
  const emptyStr = tm.is_empty_shot && tm.voiceover_covered
    ? `口播覆盖(0.0秒)`
    : `${tm.independent_empty_sec.toFixed(1)} 秒`;
  const srcLabel = tm.has_measured_audio
    ? `实测音频 ${tm.measured_audio_sec.toFixed(1)} 秒（按实测排镜）`
    : tm.duration_source === "legacy"
    ? `旧版估算 ${tm.effective_duration_sec.toFixed(1)} 秒`
    : `公式估算 ${tm.effective_duration_sec.toFixed(1)} 秒`;
  const overWarn = !tm.has_measured_audio && tm.effective_duration_sec > 3.0 ? " · ⚠️ 超 3.0 秒建议拆分或调切点" : "";
  box.textContent = `口播 ${tm.spoken_char_count} 字 · 预计口播 ${tm.voiceover_sec.toFixed(1)} 秒 · 独立空镜 ${emptyStr} · 动作/停顿 ${tm.extra_action_sec.toFixed(1)} 秒 · 排镜：${srcLabel}${overWarn}`;
  const reviewBox = $("inspAudioReviewNotice");
  const reviewTxt = $("inspAudioReviewReasonText");
  if (reviewBox && reviewTxt) {
    if (sh.audio_review_needed) {
      reviewTxt.textContent = `⚠️ ${sh.audio_review_reason || "本镜台词已改动，实测音频需复核。"}`;
      reviewBox.classList.remove("hidden");
    } else {
      reviewBox.classList.add("hidden");
    }
  }
  if (document.activeElement !== $("inspDuration") && tm.duration_source !== "legacy") {
    $("inspDuration").value = tm.effective_duration_sec.toFixed(1);
  }
}

async function toggleVoiceoverCover(shotId) {
  await flushPendingShotSave(shotId);
  const seg = getCurrentSegment();
  const sh = (seg?.shots || []).find((s) => s.id === shotId);
  if (!sh) return;
  const nextCovered = !sh.voiceover_covered;
  try {
    const patch = { voiceover_covered: nextCovered };
    if (!sh.is_empty_shot && nextCovered) patch.is_empty_shot = true;
    const data = await api(`/api/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    replaceSegmentInTree(data.segment);
    markSaved();
    renderTree();
    renderCurrentShots();
    if ($("shotInspectorForm")?.dataset?.editingShotId === shotId) {
      renderInspector();
    }
  } catch (e) {
    showAlert("切换口播覆盖失败", e.message);
  }
}

async function openTimingPreviewModal() {
  if (!state.activeProject) return;
  try {
    await flushAllPendingShotSaves();
    const data = await api(`/api/projects/${state.activeProject.id}/timing-preview`);
    const pv = data.preview;
    const isLegacy = pv.current_timing_mode === "legacy";
    $("timingPreviewBadge").textContent = isLegacy ? "旧规则项目 · 待应用预览" : "当前已启用新版口播/空镜规则";
    $("timingPreviewSummary").innerHTML = `
      <div><strong>项目：</strong>${escapeHtml(pv.project_name)}（当前模式：${isLegacy ? "旧版估算" : "新版口播/空镜规则"}）</div>
      <div class="mt-6"><strong>全项目总时长对比：</strong>当前合计 <strong>${Number(pv.current_project_total_sec).toFixed(1)} 秒</strong> → 按新规则计算 <strong>${Number(pv.preview_project_total_sec).toFixed(1)} 秒</strong></div>
    `;
    $("timingPreviewBody").innerHTML = (pv.segments || []).map((seg) => {
      const s = seg.preview_summary || {};
      const rows = (seg.shots || []).map((r) => `<tr>
        <td>镜 ${escapeHtml(r.shot_code)}</td>
        <td>${escapeHtml(r.subject_action || "-")}</td>
        <td>${r.spoken_char_count} 字 / ${Number(r.voiceover_sec).toFixed(1)} 秒</td>
        <td>${r.is_empty_shot ? (r.voiceover_covered ? "口播覆盖 (0.0s)" : `独立空镜 (${Number(r.independent_empty_sec).toFixed(1)}s)`) : (r.extra_action_sec > 0 ? `动作/停顿 (${Number(r.extra_action_sec).toFixed(1)}s)` : "-")}</td>
        <td>${Number(r.current_duration_sec).toFixed(1)} 秒</td>
        <td><strong>${Number(r.preview_duration_sec).toFixed(1)} 秒</strong></td>
        <td>${r.locked_duration ? "🔒 已锁定（保留原时长）" : (r.has_measured_audio ? "实测优先" : "可更新")}</td>
      </tr>`).join("");
      return `<div class="timing-preview-seg">
        <div><strong>${escapeHtml(seg.ep_number)} · ${escapeHtml(seg.seg_code)}｜${escapeHtml(seg.title)}</strong>：当前 ${Number(seg.current_total_sec).toFixed(1)} 秒 → 新规则 <strong>${Number(seg.preview_total_sec).toFixed(1)} 秒</strong>（口播 ${Number(s.voiceover_sec || 0).toFixed(1)}s · 独立空镜 ${Number(s.empty_shot_sec || 0).toFixed(1)}s · 额外动作 ${Number(s.extra_action_sec || 0).toFixed(1)}s）</div>
        <table class="timing-preview-table">
          <thead><tr><th>镜号</th><th>画面摘要</th><th>口播</th><th>空镜/覆盖/动作</th><th>原时长</th><th>新规则</th><th>处理方式</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
    }).join("");
    $("btnApplyTimingRule").disabled = !isLegacy;
    $("btnApplyTimingRule").textContent = isLegacy ? "确认应用新规则（保留锁定与原文）" : "当前项目已应用新规则";
    $("timingPreviewModal").classList.remove("hidden");
  } catch (e) {
    showAlert("加载时长预览失败", e.message);
  }
}

async function applyTimingRuleToProject() {
  if (!state.activeProject) return;
  try {
    const data = await api(`/api/projects/${state.activeProject.id}/apply-timing-rule`, {
      method: "POST",
      body: "{}",
    });
    state.activeProject = data.project;
    const plist = await api("/api/projects");
    state.projects = plist.projects;
    $("timingPreviewModal").classList.add("hidden");
    markSaved("已应用口播与空镜新时长规则");
    renderAll();
    showAlert("已应用新时长规则", "未锁定的口播与空镜已按新规则更新时长；已锁定镜头/字段、手改对白与顺序已全部保留。", "info");
  } catch (e) {
    showAlert("应用新时长规则失败", e.message);
  }
}

function captureShotFieldValue(fieldName) {
  const form = $("shotInspectorForm");
  const el = form?.querySelector(`[data-shot-field="${fieldName}"]`);
  if (!el) return undefined;
  if (el.type === "checkbox") return Boolean(el.checked);
  if (fieldName === "shot_code") return el.value.trim() || "01";
  if (fieldName === "measured_audio_sec") {
    const s = String(el.value || "").trim();
    return s === "" ? null : Math.max(0, Number(s));
  }
  if (["estimated_duration_sec", "empty_shot_sec", "extra_action_sec"].includes(fieldName)) {
    return Math.max(0, Number(el.value || 0));
  }
  return el.value;
}

function collectDialoguePerfFromDom(shotId) {
  const sh = findShotByIdInProject(shotId);
  const existing = sh?.dialogue_items || [];
  const wrap = $("inspDialogueItemsWrap");
  const cards = Array.from(wrap.querySelectorAll(".perf-card"));
  const expectedVersion = wrap.dataset.dialogueVersion || sh?.dialogue_version || "";
  if (cards.length === 0 && existing.length > 0) {
    return {
      expected_dialogue_version: expectedVersion,
      items: existing.map((orig) => ({
        id: orig.id || "",
        speaking_performance: orig.speaking_performance || "",
        companion_reactions: orig.companion_reactions || [],
      })),
    };
  }
  return {
    expected_dialogue_version: expectedVersion,
    items: cards.map((card, idx) => {
      const itemId = card.dataset.itemId || existing[idx]?.id || "";
      const perfEl = card.querySelector(".perf-only-input");
      const crRows = Array.from(card.querySelectorAll(".companion-row"));
      const reactions = crRows.map((row) => ({
        companion: row.querySelector(`[data-cr-field="companion"]`)?.value || "",
        carryover_shot: row.querySelector(`[data-cr-field="carryover_shot"]`)?.value || "",
        reaction: row.querySelector(`[data-cr-field="reaction"]`)?.value || "",
      }));
      return {
        id: itemId,
        speaking_performance: perfEl ? perfEl.value : (existing[idx]?.speaking_performance || ""),
        companion_reactions: reactions,
      };
    }),
  };
}

function collectFullDialogueItemsFromDom(shotId) {
  const sh = findShotByIdInProject(shotId);
  const existing = sh?.dialogue_items || [];
  const { items: perfList } = collectDialoguePerfFromDom(shotId);
  const wrap = $("inspDialogueItemsWrap");
  const cards = Array.from(wrap.querySelectorAll(".perf-card"));
  return cards.map((card, idx) => {
    const mvEl = card.querySelector(`[data-item-field="mouth_visible"]`);
    const cntEl = card.querySelector(`[data-item-field="counts_for_timing"]`);
    return {
      id: card.dataset.itemId || existing[idx]?.id || "",
      speaker: card.querySelector(`[data-item-field="speaker"]`)?.value || "",
      sound_type: card.querySelector(`[data-item-field="sound_type"]`)?.value || "画内对白",
      voice_source: card.querySelector(`[data-item-field="voice_source"]`)?.value || "画内",
      mouth_visible: mvEl ? Boolean(mvEl.checked) : true,
      lip_sync_owner: card.querySelector(`[data-item-field="lip_sync_owner"]`)?.value || "",
      counts_for_timing: cntEl ? Boolean(cntEl.checked) : true,
      text: card.querySelector(`[data-item-field="text"]`)?.value || "",
      speaking_performance: perfList[idx]?.speaking_performance || "",
      companion_reactions: perfList[idx]?.companion_reactions || [],
    };
  });
}

async function commitShotPerformance(shotId, perfPayload) {
  state.shotSavesInFlight++;
  const items = Array.isArray(perfPayload) ? perfPayload : (perfPayload?.items || []);
  const expectedVersion = Array.isArray(perfPayload) ? undefined : perfPayload?.expected_dialogue_version;
  try {
    const body = { dialogue_items: items };
    if (expectedVersion) body.expected_dialogue_version = expectedVersion;
    const data = await api(`/api/shots/${shotId}/performance`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
    replaceSegmentInTree(data.segment);
    if (data.shot?.dialogue_version && $("shotInspectorForm")?.dataset?.editingShotId === shotId) {
      const wrap = $("inspDialogueItemsWrap");
      wrap.dataset.dialogueVersion = data.shot.dialogue_version;
      const cards = wrap.querySelectorAll(".perf-card");
      (data.shot.dialogue_items || []).forEach((it, idx) => {
        if (cards[idx] && it.id && !cards[idx].dataset.itemId) {
          cards[idx].dataset.itemId = it.id;
        }
      });
    }
    markSaved();
    renderTree();
    renderCurrentShots();
  } catch (e) {
    if (e.status === 409 || e.code === "stale_dialogue_version") {
      $("autosaveBadge").textContent = "对白已变更（请刷新）";
      showAlert("请刷新后再保存表演说明", e.message);
    } else {
      $("autosaveBadge").textContent = "表演保存失败";
      showAlert("保存表演说明失败", e.message);
    }
  } finally {
    state.shotSavesInFlight--;
  }
}

function schedulePerformanceSave(shotId) {
  if (!shotId) return;
  const perfPayload = collectDialoguePerfFromDom(shotId);
  const sh = findShotByIdInProject(shotId);
  if (sh && Array.isArray(sh.dialogue_items)) {
    const byId = new Map(perfPayload.items.filter((x) => x.id).map((x) => [x.id, x]));
    sh.dialogue_items.forEach((it, idx) => {
      const matched = (it.id && byId.get(it.id)) || perfPayload.items[idx];
      if (matched) {
        it.speaking_performance = matched.speaking_performance;
        it.companion_reactions = matched.companion_reactions;
      }
    });
  }
  const existing = state.pendingPerfSaves.get(shotId);
  if (existing) clearTimeout(existing.timer);
  $("autosaveBadge").textContent = "保存表演中…";
  const timer = setTimeout(() => {
    const cur = state.pendingPerfSaves.get(shotId);
    if (!cur) return;
    state.pendingPerfSaves.delete(shotId);
    commitShotPerformance(shotId, cur.perfPayload);
  }, 240);
  state.pendingPerfSaves.set(shotId, { timer, perfPayload });
}

function scheduleDialogueItemsMetaSave(shotId) {
  if (!shotId) return;
  const items = collectFullDialogueItemsFromDom(shotId);
  const sh = findShotByIdInProject(shotId);
  if (sh) {
    sh.dialogue_items = items;
    updateInspectorTimingReadout(sh);
    updateInspectorCompositionIssues(sh);
    renderCurrentShots();
  }
  const existing = state.pendingSaves.get(shotId);
  if (existing) clearTimeout(existing.timer);
  const patch = { ...(existing?.patch || {}), dialogue_items: items };
  $("autosaveBadge").textContent = "保存中…";
  const timer = setTimeout(() => {
    const cur = state.pendingSaves.get(shotId);
    if (!cur) return;
    state.pendingSaves.delete(shotId);
    commitShotPatch(shotId, cur.patch);
  }, 240);
  state.pendingSaves.set(shotId, { timer, patch });
}

function addCompanionReaction(shotId, itemIdx) {
  const sh = findShotByIdInProject(shotId);
  if (!sh || !sh.dialogue_items?.[itemIdx]) return;
  const { items: perf } = collectDialoguePerfFromDom(shotId);
  sh.dialogue_items.forEach((it, idx) => {
    if (perf[idx]) {
      it.speaking_performance = perf[idx].speaking_performance;
      it.companion_reactions = perf[idx].companion_reactions;
    }
  });
  sh.dialogue_items[itemIdx].companion_reactions.push({ companion: "", reaction: "", carryover_shot: "" });
  renderInspector();
}

async function removeCompanionReaction(shotId, itemIdx, crIdx) {
  await flushPendingShotSave(shotId);
  const sh = findShotByIdInProject(shotId);
  if (!sh || !sh.dialogue_items?.[itemIdx]) return;
  const perfPayload = collectDialoguePerfFromDom(shotId);
  if (perfPayload.items[itemIdx]?.companion_reactions) {
    perfPayload.items[itemIdx].companion_reactions.splice(crIdx, 1);
    sh.dialogue_items[itemIdx].companion_reactions = perfPayload.items[itemIdx].companion_reactions;
  }
  await commitShotPerformance(shotId, perfPayload);
  renderInspector();
}

async function removeDialogueItem(shotId, itemIdx) {
  await flushPendingShotSave(shotId);
  const items = collectFullDialogueItemsFromDom(shotId);
  items.splice(itemIdx, 1);
  await commitShotPatch(shotId, { dialogue_items: items });
  renderInspector();
}

function addDialogueItem(shotId) {
  const sh = findShotByIdInProject(shotId);
  if (!sh) return;
  const items = (sh.dialogue_items || []).length > 0
    ? collectFullDialogueItemsFromDom(shotId)
    : ($("inspDialogueText").value.trim()
        ? [{ speaker: $("inspSpeaker").value.trim(), sound_type: $("inspSoundType").value, text: $("inspDialogueText").value.trim(), speaking_performance: "", companion_reactions: [] }]
        : []);
  items.push({ speaker: "", sound_type: "画内对白", text: "", speaking_performance: "", companion_reactions: [] });
  sh.dialogue_items = items;
  renderInspector();
}

async function carryOverLightingFromPrevShot() {
  const sh = getCurrentShot();
  if (!sh) return;
  const flatShots = [];
  for (const ep of state.activeProject?.episodes || []) {
    for (const seg of ep.segments || []) {
      for (const s of seg.shots || []) {
        flatShots.push(s);
      }
    }
  }
  const idx = flatShots.findIndex((s) => s.id === sh.id);
  if (idx <= 0) {
    showAlert("无法带入", "当前已是第一镜，没有上一镜可带入灯光。", "info");
    return;
  }
  const prevLighting = (flatShots[idx - 1].lighting || "").trim();
  if (!prevLighting) {
    showAlert("上一镜暂无灯光", "上一镜的灯光字段为空，请先填写或直接在本镜填写。", "info");
    return;
  }
  if (sh.locked || (sh.locked_fields || []).includes("lighting")) {
    showAlert("灯光已锁定", "当前镜头（或灯光字段）已锁定，如需覆盖请先解锁。");
    return;
  }
  $("inspLighting").value = prevLighting;
  scheduleShotPatch("lighting");
  await flushPendingShotSave(sh.id);
  showAlert("已带入上一镜灯光", "已沿用上一镜光源关系，可在本镜微调受光与阴影侧。", "info");
}

async function commitShotPatch(shotId, patch) {
  state.shotSavesInFlight++;
  try {
    const data = await api(`/api/shots/${shotId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    replaceSegmentInTree(data.segment);
    if (data.shot?.dialogue_version && $("shotInspectorForm")?.dataset?.editingShotId === shotId) {
      const wrap = $("inspDialogueItemsWrap");
      wrap.dataset.dialogueVersion = data.shot.dialogue_version;
      const cards = wrap.querySelectorAll(".perf-card");
      (data.shot.dialogue_items || []).forEach((it, idx) => {
        if (cards[idx] && it.id && !cards[idx].dataset.itemId) {
          cards[idx].dataset.itemId = it.id;
        }
      });
    }
    markSaved();
    renderTree();
    renderCurrentShots();
    if ($("shotInspectorForm")?.dataset?.editingShotId === shotId && !state.pendingSaves.has(shotId)) {
      $("inspShotLabel").textContent = `镜 ${data.shot.shot_code}`;
      updateInspectorTimingReadout(data.shot);
      updateInspectorCompositionIssues(data.shot);
    }
    if (data.coverage_warnings?.length) {
      showAlert("口播覆盖来源已变更，请重新核验", data.coverage_warnings.join("\n"));
    }
  } catch (e) {
    $("autosaveBadge").textContent = "自动保存失败";
    showAlert("自动保存失败", e.message);
  } finally {
    state.shotSavesInFlight--;
  }
}

async function flushPendingShotSave(shotId) {
  const entry = state.pendingSaves.get(shotId);
  if (entry) {
    clearTimeout(entry.timer);
    state.pendingSaves.delete(shotId);
    await commitShotPatch(shotId, entry.patch);
  }
  const perfEntry = state.pendingPerfSaves.get(shotId);
  if (perfEntry) {
    clearTimeout(perfEntry.timer);
    state.pendingPerfSaves.delete(shotId);
    await commitShotPerformance(shotId, perfEntry.perfPayload);
  }
}

async function flushAllPendingShotSaves() {
  const keys = Array.from(new Set([...state.pendingSaves.keys(), ...state.pendingPerfSaves.keys()]));
  for (const id of keys) {
    await flushPendingShotSave(id);
  }
}

function scheduleShotPatch(eventOrField) {
  const form = $("shotInspectorForm");
  const shotId = form?.dataset?.editingShotId;
  if (!shotId) return;

  const fieldName = typeof eventOrField === "string"
    ? eventOrField
    : eventOrField?.target?.dataset?.shotField;
  if (!fieldName) return;

  const val = captureShotFieldValue(fieldName);
  if (val === undefined) return;

  // Capture ONLY the changed field synchronously at edit event time, bound strictly to shotId
  const existing = state.pendingSaves.get(shotId);
  const patch = { ...(existing?.patch || {}), [fieldName]: val };
  const seg = getCurrentSegment();
  const localShot = (seg?.shots || []).find((s) => s.id === shotId);
  if (localShot) {
    localShot[fieldName] = val;
    if (fieldName === "dialogue_text" && Array.isArray(localShot.dialogue_items) && localShot.dialogue_items.length <= 1) {
      if (!String(val || "").trim()) {
        localShot.dialogue_items = [];
      } else if (localShot.dialogue_items.length === 1) {
        localShot.dialogue_items[0].text = val;
      } else {
        localShot.dialogue_items = [{ speaker: localShot.dialogue_speaker || "", text: val, sound_type: localShot.sound_type || "画内对白" }];
      }
    }
    if (fieldName === "is_empty_shot" && val && (!localShot.empty_shot_sec || Number(localShot.empty_shot_sec) === 0)) {
      localShot.empty_shot_sec = 1.0;
      $("inspEmptyShotSec").value = 1.0;
    }
    if (["dialogue_text", "is_empty_shot", "voiceover_covered", "empty_shot_sec", "extra_action_sec", "measured_audio_sec", "estimated_duration_sec"].includes(fieldName)) {
      updateInspectorTimingReadout(localShot);
      renderCurrentShots();
    }
    if (["foreground_status", "entry_mode"].includes(fieldName)) {
      if (fieldName === "foreground_status" && val === "none") {
        localShot.foreground_characters = [];
      }
      renderCompositionEditor(localShot);
      renderCurrentShots();
    }
    if (["shot_size", "start_shot_size", "end_shot_size", "subject_action"].includes(fieldName)) {
      renderCurrentShots();
    }
    if (fieldName === "reference_usage") {
      updateInspectorCompositionIssues(localShot);
    }
  }

  if (existing) clearTimeout(existing.timer);
  $("autosaveBadge").textContent = "保存中…";

  const timer = setTimeout(() => {
    const cur = state.pendingSaves.get(shotId);
    if (!cur) return;
    state.pendingSaves.delete(shotId);
    commitShotPatch(shotId, cur.patch);
  }, 240);

  state.pendingSaves.set(shotId, { timer, patch });
}

async function toggleFieldLock(fieldName) {
  const sh = getCurrentShot();
  if (!sh) return;
  await flushPendingShotSave(sh.id);
  const latest = findShotByIdInProject(sh.id) || sh;
  const set = new Set(latest.locked_fields || []);
  if (set.has(fieldName)) set.delete(fieldName);
  else set.add(fieldName);
  try {
    const data = await api(`/api/shots/${latest.id}`, {
      method: "PATCH",
      body: JSON.stringify({ locked_fields: Array.from(set) }),
    });
    replaceSegmentInTree(data.segment);
    markSaved();
    renderCurrentShots();
    renderInspector();
    renderTree();
  } catch (e) {
    showAlert("字段锁定失败", e.message);
  }
}

async function runSearch(query) {
  state.searchQuery = query;
  const box = $("searchResults");
  const clearBtn = $("btnClearSearch");
  if (!query.trim() || !state.activeProject) {
    box.classList.add("hidden");
    clearBtn.classList.add("hidden");
    renderCenterPane();
    return;
  }
  clearBtn.classList.remove("hidden");
  try {
    const data = await api(`/api/projects/${state.activeProject.id}/search?q=${encodeURIComponent(query.trim())}`);
    const hits = data.hits || [];
    box.classList.remove("hidden");
    if (!hits.length) {
      box.innerHTML = `<div class="hint-text" style="padding:6px;">未找到包含“${escapeHtml(query)}”的台词或原文。</div>`;
      return;
    }
    box.innerHTML = hits
      .map(
        (h) => `<div class="search-hit" data-ep="${h.episode_id}" data-seg="${h.segment_id}" data-shot="${h.shot_id || ""}">
          <div class="search-hit-meta">
            <span>${escapeHtml(h.ep_number)} · ${escapeHtml(h.seg_code)} ${h.shot_code ? "· 镜" + escapeHtml(h.shot_code) : ""}</span>
            <span>${escapeHtml(h.match_type)}</span>
          </div>
          <div class="search-hit-snippet">${escapeHtml(h.snippet)}</div>
        </div>`
      )
      .join("");
    box.querySelectorAll(".search-hit").forEach((el) => {
      el.addEventListener("click", () => {
        selectSegment(el.dataset.ep, el.dataset.seg, el.dataset.shot || null);
      });
    });
    renderCenterPane();
  } catch (e) {
    showAlert("搜索失败", e.message);
  }
}

function bindEvents() {
  $("btnCloseAlert").addEventListener("click", hideAlert);
  $("btnTimingPreview").addEventListener("click", openTimingPreviewModal);
  $("btnApplyTimingRule").addEventListener("click", applyTimingRuleToProject);

  $("projectSelect").addEventListener("change", (e) => switchProject(e.target.value));

  $("btnNewProject").addEventListener("click", async () => {
    const name = prompt("请输入新漫剧项目名称：", "新漫剧分镜项目");
    if (!name) return;
    try {
      const data = await api("/api/projects", { method: "POST", body: JSON.stringify({ name }) });
      state.activeProject = data.project;
      state.cursor = data.cursor;
      const plist = await api("/api/projects");
      state.projects = plist.projects;
      renderAll();
    } catch (e) {
      showAlert("新建项目失败", e.message);
    }
  });

  $("btnResetDemo").addEventListener("click", async () => {
    try {
      const data = await api("/api/projects/demo/reset", { method: "POST", body: "{}" });
      state.activeProject = data.project;
      state.cursor = data.cursor;
      const plist = await api("/api/projects");
      state.projects = plist.projects;
      renderAll();
      showAlert("已恢复内置演示项目", "已重置为《雨夜茶馆》内置演示状态。", "info");
    } catch (e) {
      showAlert("重置演示失败", e.message);
    }
  });

  $("btnAddEpisode").addEventListener("click", async () => {
    if (!state.activeProject) return;
    const epNumber = prompt("输入集号（如 第2集）：", `第${(state.activeProject.episodes?.length || 0) + 1}集`);
    if (!epNumber) return;
    try {
      const data = await api("/api/episodes", {
        method: "POST",
        body: JSON.stringify({ project_id: state.activeProject.id, ep_number: epNumber }),
      });
      state.activeProject = data.project;
      state.cursor.episodeId = data.episode_id;
      state.cursor.segmentId = data.segment_id;
      state.cursor.shotId = data.shot_id;
      persistCursor();
      renderAll();
    } catch (e) {
      showAlert("新增集失败", e.message);
    }
  });

  $("btnAddSegment").addEventListener("click", async () => {
    const ep = getCurrentEpisode();
    if (!ep) return;
    const title = prompt("输入新段落名称：", "新场次");
    if (title === null) return;
    try {
      const segCode = `第${(ep.segments?.length || 0) + 1}段`;
      const data = await api("/api/segments", {
        method: "POST",
        body: JSON.stringify({ episode_id: ep.id, seg_code: segCode, title }),
      });
      ep.segments.push(data.segment);
      selectSegment(ep.id, data.segment.id, data.shot_id);
    } catch (e) {
      showAlert("新增段落失败", e.message);
    }
  });

  $("btnAddShot").addEventListener("click", async () => {
    await flushAllPendingShotSaves();
    const seg = getCurrentSegment();
    if (!seg) return;
    const nextCode = String((seg.shots?.length || 0) + 1).padStart(2, "0");
    try {
      const data = await api(`/api/segments/${seg.id}/shots`, {
        method: "POST",
        body: JSON.stringify({ shot_code: nextCode, subject_action: "新镜头：请填写画面与动作" }),
      });
      replaceSegmentInTree(data.segment);
      selectShot(data.shot.id, true);
    } catch (e) {
      showAlert("新增镜头失败", e.message);
    }
  });

  $("btnAddEmptyShot").addEventListener("click", async () => {
    await flushAllPendingShotSaves();
    const seg = getCurrentSegment();
    if (!seg) return;
    const nextCode = String((seg.shots?.length || 0) + 1).padStart(2, "0");
    try {
      const data = await api(`/api/segments/${seg.id}/shots`, {
        method: "POST",
        body: JSON.stringify({
          shot_code: nextCode,
          shot_size: "空镜",
          sound_type: "同期声/无对白",
          subject_action: "独立空镜：请填写环境、道具或氛围画面",
          is_empty_shot: true,
          voiceover_covered: false,
          empty_shot_sec: 1.0,
          extra_action_sec: 0.0,
        }),
      });
      replaceSegmentInTree(data.segment);
      selectShot(data.shot.id, true);
    } catch (e) {
      showAlert("新增空镜失败", e.message);
    }
  });

  $("segPlanStatusSelect").addEventListener("change", async (e) => {
    const seg = getCurrentSegment();
    if (!seg) return;
    try {
      const data = await api(`/api/segments/${seg.id}`, {
        method: "PATCH",
        body: JSON.stringify({ plan_status: e.target.value }),
      });
      replaceSegmentInTree(data.segment);
      markSaved();
      renderTree();
    } catch (err) {
      showAlert("更新状态失败", err.message);
    }
  });

  // Source text inline edit & original backup toggle
  $("btnToggleOriginalSource")?.addEventListener("click", () => {
    state.showOriginalSourceBackup = !state.showOriginalSourceBackup;
    renderCenterPane();
  });
  $("btnToggleEditSource").addEventListener("click", () => {
    $("sourceEditWrap").classList.toggle("hidden");
  });
  $("btnCancelSourceText").addEventListener("click", () => {
    $("sourceEditWrap").classList.add("hidden");
  });
  $("btnSaveSourceText").addEventListener("click", async () => {
    const seg = getCurrentSegment();
    if (!seg) return;
    const newText = $("sourceTextEditor").value;
    try {
      const data = await api(`/api/segments/${seg.id}`, {
        method: "PATCH",
        body: JSON.stringify({ source_text: newText, reextract_dialogue: true }),
      });
      replaceSegmentInTree(data.segment);
      state.dialogueDraft = null;
      $("sourceEditWrap").classList.add("hidden");
      markSaved();
      renderCenterPane();
      renderInspector();
      directorStrategy.invalidate(seg.id);
    } catch (e) {
      showAlert("保存原文失败", e.message);
    }
  });

  // Search
  let searchTimer = null;
  $("searchInput").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => runSearch(e.target.value), 180);
  });
  $("btnClearSearch").addEventListener("click", () => {
    $("searchInput").value = "";
    runSearch("");
  });

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });

  // Inspector autosave (only direct static form controls; dynamic dialogue/perf/composition arrays attach their own handlers)
  const form = $("shotInspectorForm");
  form.querySelectorAll("input, textarea, select").forEach((el) => {
    if (el.closest("#inspDialogueItemsWrap") || el.classList.contains("comp-input")) return;
    el.addEventListener("input", scheduleShotPatch);
    el.addEventListener("change", scheduleShotPatch);
  });
  form.querySelectorAll(".field-lock-btn").forEach((btn) => {
    btn.addEventListener("click", () => toggleFieldLock(btn.dataset.field));
  });
  const addCompRow = async (fieldName, templateObj, extraPatch = {}) => {
    const sh = getCurrentShot();
    if (!sh) return;
    await flushPendingShotSave(sh.id);
    const cur = findShotByIdInProject(sh.id) || sh;
    cur[fieldName] = [...(cur[fieldName] || []), templateObj];
    Object.assign(cur, extraPatch);
    renderCompositionEditor(cur);
    renderCurrentShots();
  };
  $("btnAddInFrameChar").addEventListener("click", () =>
    addCompRow("in_frame_characters", { name: "", stance: "", screen_pos: "", visible_range: "" })
  );
  $("btnAddOffFrameChar").addEventListener("click", () =>
    addCompRow("off_frame_characters", { name: "", role_in_shot: "" })
  );
  $("btnAddForegroundChar").addEventListener("click", () =>
    addCompRow("foreground_characters", { name: "", body_part: "", screen_edge: "", frame_share: "" }, { foreground_status: "specified" })
  );
  $("btnAddEyeline").addEventListener("click", () =>
    addCompRow("eyelines", { character: "", target: "", screen_direction: "" })
  );
  $("btnAddTimelineBeat").addEventListener("click", () =>
    addCompRow("timeline_beats", { time_mark: "", character: "", visibility: "", event: "" })
  );
  $("btnConfirmCompRecheck").addEventListener("click", async () => {
    const sh = getCurrentShot();
    if (!sh) return;
    await commitShotPatch(sh.id, { composition_recheck_needed: false, composition_recheck_reason: "" });
    renderInspector();
  });
  $("btnConfirmAudioReview")?.addEventListener("click", async () => {
    const sh = getCurrentShot();
    if (!sh) return;
    await commitShotPatch(sh.id, { audio_review_needed: false, audio_review_reason: "" });
    renderCurrentShots();
    renderSegmentTimingFooter();
    renderInspector();
  });
  $("btnCarryOverLighting").addEventListener("click", carryOverLightingFromPrevShot);
  $("btnAddDialogueItem").addEventListener("click", () => {
    const sh = getCurrentShot();
    if (sh) addDialogueItem(sh.id);
  });
  document.querySelectorAll(".focus-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("inspFocusDepth").value = btn.dataset.text || "";
      scheduleShotPatch("focus_depth");
    });
  });

  // Generate plans (AI & Offline)
  async function handleGeneratePlans(offline) {
    const seg = getCurrentSegment();
    if (!seg) return;
    const btn = offline ? $("btnOfflineGeneratePlans") : $("btnAiGeneratePlans");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = offline ? "生成中…" : "AI 正在搭配两套拍法…";
    try {
      const data = await api("/api/ai/generate-plans", {
        method: "POST",
        body: JSON.stringify({
          project_id: state.activeProject?.id,
          segment_id: seg.id,
          offline,
          director_hint: $("directorHintInput").value.trim(),
          ...directorStrategy.planParams(seg.id),
        }),
      });
      replaceSegmentInTree(data.segment);
      markSaved("候选方案已保存");
      renderCandidatePlans();
      activateTab("plans");
      hideAlert();
    } catch (e) {
      showAlert(
        "自动搭配调用失败（已有分镜和拍法仍可正常编辑）",
        e.message + (e.detail ? ` [${e.detail}]` : "")
      );
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  }

  $("btnAiGeneratePlans").addEventListener("click", () => handleGeneratePlans(false));
  $("btnOfflineGeneratePlans").addEventListener("click", () => handleGeneratePlans(true));
  directorStrategy.bind();
  storyboardAudit.bind();

  // Check supplements

  const checkSupplements = async (btn, offline) => {
    const seg = getCurrentSegment();
    if (!seg) return;
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = offline ? "正在扫描原文线索…" : "AI 正在对照原文查漏…";
    const hint = ($("supplementHintInput")?.value || $("directorHintInput")?.value || "").trim();
    try {
      const data = await api("/api/ai/check-supplements", {
        method: "POST",
        body: JSON.stringify({
          project_id: state.activeProject?.id,
          segment_id: seg.id,
          offline,
          director_hint: hint,
        }),
      });
      replaceSegmentInTree(data.segment);
      renderSupplements();
      activateTab("supplements");
      hideAlert();
    } catch (e) {
      showAlert(
        "查漏补镜调用失败（已有分镜和拍法仍可正常编辑）",
        e.message + (e.detail ? ` [${e.detail}]` : "")
      );
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  };
  $("btnAiCheckSupplements").addEventListener("click", (event) => checkSupplements(event.currentTarget, false));
  $("btnLocalCheckSupplements").addEventListener("click", (event) => checkSupplements(event.currentTarget, true));

  // Modals close
  document.querySelectorAll(".modal-close").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
  });

  // Import Modal
  $("btnOpenImport").addEventListener("click", () => {
    $("importModal").classList.remove("hidden");
  });
  $("importMode").addEventListener("change", (e) => {
    const isBoard = e.target.value === "storyboard";
    $("importNovelAttachWrap").classList.toggle("hidden", !isBoard);
    $("importAiOptionWrap").classList.toggle("hidden", isBoard);
  });
  $("importFileInput").addEventListener("change", (e) => readFileIntoTextarea(e, $("importMainText"), $("importProjectName")));
  $("importNovelFileInput").addEventListener("change", (e) => readFileIntoTextarea(e, $("importNovelAttachText")));

  $("btnSubmitImport").addEventListener("click", async () => {
    const btn = $("btnSubmitImport");
    const oldText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "导入处理中…";
    try {
      const data = await api("/api/import", {
        method: "POST",
        body: JSON.stringify({
          mode: $("importMode").value,
          project_name: $("importProjectName").value.trim(),
          text: $("importMainText").value,
          novel_source_text: $("importNovelAttachText").value,
          use_ai: $("importUseAi").checked && $("importMode").value === "novel",
        }),
      });
      state.activeProject = data.project;
      state.cursor = data.cursor;
      const plist = await api("/api/projects");
      state.projects = plist.projects;
      $("importModal").classList.add("hidden");
      renderAll();
      showAlert("导入成功", `已导入项目「${data.project.name}」并自动保存。`, "info");
    } catch (e) {
      showAlert("导入失败", e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = oldText;
    }
  });

  // Export Modal
  $("btnOpenExport").addEventListener("click", async () => {
    if (!state.activeProject) return;
    const scope = $("exportScopeSelect");
    scope.innerHTML = `<option value="all">导出整部项目</option>`;
    for (const ep of state.activeProject.episodes || []) {
      const opt = document.createElement("option");
      opt.value = ep.id;
      opt.textContent = `仅导出 ${ep.ep_number} ${ep.title || ""}`;
      scope.appendChild(opt);
    }
    $("exportModal").classList.remove("hidden");
    await refreshExportPreview();
  });
  $("exportScopeSelect").addEventListener("change", refreshExportPreview);
  $("btnCopyExportMd").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("exportPreviewText").value);
    showAlert("已复制", "Markdown 拍摄分镜单已复制到剪贴板。", "info");
  });
  $("btnDownloadExportMd").addEventListener("click", () => {
    const content = $("exportPreviewText").value;
    const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${state.activeProject?.name || "漫剧"}_拍摄分镜单.md`;
    a.click();
    URL.revokeObjectURL(url);
  });

  // LLM Config Modal
  $("btnModelConfig").addEventListener("click", async () => {
    $("llmModal").classList.remove("hidden");
    $("llmTestResult").classList.add("hidden");
    await refreshLlmModal();
  });
  $("cfgProvider").addEventListener("change", (e) => {
    const prov = e.target.value;
    if (prov === "deepseek") {
      $("cfgBaseUrl").value = "https://api.deepseek.com/v1";
      $("cfgModel").value = "deepseek-flash";
      $("cfgKeyEnv").value = "DEEPSEEK_API_KEY";
    } else if (prov === "openai") {
      $("cfgBaseUrl").value = "https://api.openai.com/v1";
      $("cfgModel").value = "gpt-4o-mini";
      $("cfgKeyEnv").value = "OPENAI_API_KEY";
    } else {
      $("cfgKeyEnv").value = "WORKBENCH_LLM_API_KEY";
    }
  });
  $("btnSaveLlmConfig").addEventListener("click", async () => {
    try {
      const payload = {
        provider: $("cfgProvider").value,
        base_url: $("cfgBaseUrl").value.trim(),
        model: $("cfgModel").value.trim(),
        api_key_env: $("cfgKeyEnv").value.trim(),
      };
      const newKey = $("cfgApiKeyInput").value.trim();
      if (newKey) payload.api_key = newKey;
      const data = await api("/api/llm/config", { method: "POST", body: JSON.stringify(payload) });
      state.llmStatus = data.config;
      $("cfgApiKeyInput").value = "";
      renderTopbar();
      await refreshLlmModal();
      showAlert("模型配置已保存", "密钥仅保存在服务端，不会回显到前端。", "info");
    } catch (e) {
      showAlert("保存模型配置失败", e.message);
    }
  });
  $("btnTestLlm").addEventListener("click", async () => {
    const out = $("llmTestResult");
    out.classList.remove("hidden");
    out.innerHTML = `<div class="info-box">正在发起真实接口连通测试…</div>`;
    try {
      const res = await api("/api/llm/test", { method: "POST", body: "{}" });
      out.innerHTML = `<div class="info-box" style="border-color:#22c55e;">✅ 连通成功！模型：${escapeHtml(res.meta?.model)} · 耗时 ${res.meta?.elapsed_ms} ms</div>`;
    } catch (e) {
      out.innerHTML = `<div class="info-box" style="border-color:#ef4444;">❌ 连通失败：${escapeHtml(e.message)}</div>`;
    }
  });

  // Camera Move Picker Modal
  $("btnOpenCameraMoveModal").addEventListener("click", openCameraMoveModal);
  $("btnCmSwitchToCurrent").addEventListener("click", () => {
    const cur = getCurrentShot();
    if (cur) bindCameraMoveModalToShot(cur);
  });
  $("btnRegenCameraMove").addEventListener("click", () => {
    state.cmState.previewDirty = false;
    regenerateCameraMovePrompt();
  });
  $("cmPromptPreview").addEventListener("input", () => {
    state.cmState.previewDirty = true;
  });
  $("cmConflictConfirm").addEventListener("change", updateCameraMoveApplyState);
  [
    "cmSubject", "cmForeground", "cmStartFrame", "cmTrigger", "cmSpeed",
    "cmPathDesc", "cmFocusFrom", "cmFocusTo", "cmPovOwner", "cmFollowSide",
    "cmEndFrame", "cmDollyDir",
  ].forEach((id) => {
    const el = $(id);
    el.addEventListener("input", () => {
      if (!state.cmState.previewDirty) regenerateCameraMovePrompt();
    });
    el.addEventListener("change", () => {
      if (!state.cmState.previewDirty) regenerateCameraMovePrompt();
    });
  });

  $("btnCopyCameraMove").addEventListener("click", async () => {
    const txt = $("cmPromptPreview").value;
    if (!txt.trim()) return;
    try {
      await navigator.clipboard.writeText(txt);
    } catch (_) {
      $("cmPromptPreview").select();
      document.execCommand("copy");
    }
    showAlert("已复制运镜提示词", "可直接在生成工具或提示词文档中粘贴使用。", "info");
  });

  $("btnApplyCameraMove").addEventListener("click", applyCameraMoveToTargetShot);
}

function findShotByIdInProject(shotId) {
  for (const ep of state.activeProject?.episodes || []) {
    for (const seg of ep.segments || []) {
      const hit = (seg.shots || []).find((s) => s.id === shotId);
      if (hit) return hit;
    }
  }
  return null;
}

async function openCameraMoveModal() {
  const cur = getCurrentShot();
  if (!cur) return;
  flushPendingShotSave(cur.id);
  if (!state.cameraMovesLibrary.length) {
    try {
      const cmData = await api("/api/camera-moves");
      state.cameraMovesLibrary = cmData.library || [];
    } catch (e) {
      showAlert("加载运镜库失败", e.message);
      return;
    }
  }
  bindCameraMoveModalToShot(cur);
  $("cameraMoveModal").classList.remove("hidden");
}

function bindCameraMoveModalToShot(sh) {
  state.cmState.targetShotId = sh.id;
  state.cmState.originalCameraMove = sh.camera_move || "";
  state.cmState.primaryId = null;
  state.cmState.modifierIds = [];
  state.cmState.hasConflict = false;
  state.cmState.previewDirty = false;

  $("cmTargetBadge").textContent = `目标镜头：镜 ${sh.shot_code}`;
  $("cmOriginalText").textContent = sh.camera_move || "（当前为空）";
  const cmDialogueWrap = $("cmDialogueRefWrap");
  const cmDialogueEl = $("cmDialogueRef");
  if (cmDialogueWrap && cmDialogueEl) {
    const dlText = (sh.dialogue_text || "").trim();
    if (dlText) {
      cmDialogueEl.textContent = `${sh.dialogue_speaker ? sh.dialogue_speaker + "：" : ""}${sh.dialogue_text}`;
      cmDialogueWrap.classList.remove("hidden");
    } else {
      cmDialogueEl.textContent = "";
      cmDialogueWrap.classList.add("hidden");
    }
  }
  $("cmConflictConfirm").checked = false;
  $("cmConflictBox").classList.add("hidden");

  // Extract subject/start/trigger/end from shot, leaving missing values blank
  let subj = (sh.dialogue_speaker || "").trim();
  const act = (sh.subject_action || "").trim();
  if (!subj && act) {
    const m = act.match(/^([A-Za-z0-9\u4e00-\u9fa5]{1,4}?)(?:站在|坐在|停步|持|握|低头|面向|单人|正面|侧面|近景|特写|，|：)/);
    if (m && !["当前", "新镜", "画面", "镜头"].includes(m[1])) subj = m[1];
  }
  const camPos = ["平视正机位", "按导入描述核定机位", "常规轴线机位"].includes(sh.camera_position) ? "" : (sh.camera_position || "");
  const startFrame = camPos && sh.angle ? `${camPos}（${sh.angle}）` : camPos;
  const trigger = ["承接上一镜", "段落开场切入"].includes(sh.cut_in) ? "" : (sh.cut_in || "");
  const endFrame = sh.shot_size && subj ? `${subj}${sh.shot_size}` : (sh.shot_size || "");

  $("cmSubject").value = subj;
  $("cmForeground").value = "";
  $("cmStartFrame").value = startFrame;
  $("cmTrigger").value = trigger;
  $("cmSpeed").value = "缓慢";
  $("cmPathDesc").value = "";
  $("cmFocusFrom").value = "";
  $("cmFocusTo").value = "";
  $("cmPovOwner").value = subj;
  $("cmFollowSide").value = "";
  $("cmEndFrame").value = endFrame;
  $("cmDollyDir").value = "向前推进同时反向拉广角";
  $("cmPromptPreview").value = sh.camera_move || "";

  renderCameraMoveLibrary();
  syncCameraMoveModalTargetNotice();
  updateCameraMoveApplyState();
}

function syncCameraMoveModalTargetNotice() {
  const modal = $("cameraMoveModal");
  if (!modal || modal.classList.contains("hidden")) return;
  const targetId = state.cmState.targetShotId;
  const curId = state.cursor.shotId;
  const notice = $("cmSwitchNotice");
  if (targetId && curId && targetId !== curId) {
    const curSh = findShotByIdInProject(curId);
    const tgtSh = findShotByIdInProject(targetId);
    $("cmSwitchNoticeText").textContent = `后台当前已切到「镜 ${curSh?.shot_code || curId}」，本选择器仍严格绑定打开时选中的「镜 ${tgtSh?.shot_code || targetId}」。`;
    notice.classList.remove("hidden");
  } else {
    notice.classList.add("hidden");
  }
}

function renderCameraMoveLibrary() {
  const container = $("cmLibraryContainer");
  const groups = ["基础运动", "拍摄方式和视角", "焦点、焦距和时间", "连续拍摄"];
  const { primaryId, modifierIds } = state.cmState;
  const modSet = new Set(modifierIds);

  container.innerHTML = groups
    .map((grp) => {
      const items = state.cameraMovesLibrary.filter((it) => it.group === grp);
      const cardsHtml = items
        .map((it) => {
          const isSel = grp === "基础运动" ? primaryId === it.id : modSet.has(it.id);
          return `<button type="button" class="cm-card ${isSel ? "selected" : ""}" data-id="${it.id}" data-group="${grp}">
            <div class="cm-card-name">${escapeHtml(it.name)}</div>
            <div class="cm-card-desc">${escapeHtml(it.description)}</div>
            <div class="cm-card-use">适用：${escapeHtml(it.use_case)}</div>
          </button>`;
        })
        .join("");
      return `<div class="cm-group">
        <div class="cm-group-title">${escapeHtml(grp)}${grp === "基础运动" ? "（单选主运动）" : "（可叠加）"}</div>
        <div class="cm-grid">${cardsHtml}</div>
      </div>`;
    })
    .join("");

  container.querySelectorAll(".cm-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.id;
      const grp = btn.dataset.group;
      if (grp === "基础运动") {
        state.cmState.primaryId = state.cmState.primaryId === id ? null : id;
      } else {
        const idx = state.cmState.modifierIds.indexOf(id);
        if (idx >= 0) state.cmState.modifierIds.splice(idx, 1);
        else state.cmState.modifierIds.push(id);
      }
      state.cmState.previewDirty = false;
      $("cmConflictConfirm").checked = false;
      renderCameraMoveLibrary();
      regenerateCameraMovePrompt();
    });
  });
}

async function regenerateCameraMovePrompt() {
  const { primaryId, modifierIds, targetShotId } = state.cmState;
  const seq = (state.cmState.genSeq = (state.cmState.genSeq || 0) + 1);
  if (!primaryId && modifierIds.length === 0) {
    state.cmState.hasConflict = false;
    $("cmConflictBox").classList.add("hidden");
    $("cmPromptPreview").value = state.cmState.originalCameraMove || "";
    updateCameraMoveApplyState();
    return;
  }
  try {
    const res = await api("/api/camera-moves/generate", {
      method: "POST",
      body: JSON.stringify({
        shot_id: targetShotId,
        primary_id: primaryId,
        modifier_ids: modifierIds,
        params: {
          subject: $("cmSubject").value,
          foreground: $("cmForeground").value,
          start_frame: $("cmStartFrame").value,
          trigger_moment: $("cmTrigger").value,
          speed: $("cmSpeed").value,
          path_desc: $("cmPathDesc").value,
          focus_from: $("cmFocusFrom").value,
          focus_to: $("cmFocusTo").value,
          pov_owner: $("cmPovOwner").value,
          follow_side: $("cmFollowSide").value,
          end_frame: $("cmEndFrame").value,
          dolly_direction: $("cmDollyDir").value,
        },
      }),
    });
    if (seq !== state.cmState.genSeq) return;
    $("cmPromptPreview").value = res.prompt || "";
    const conflicts = res.conflicts || { has_conflict: false, messages: [] };
    state.cmState.hasConflict = Boolean(conflicts.has_conflict);
    if (conflicts.has_conflict) {
      $("cmConflictText").innerHTML = conflicts.messages.map((m) => `<div>⚠️ ${escapeHtml(m)}</div>`).join("");
      $("cmConflictBox").classList.remove("hidden");
    } else {
      $("cmConflictBox").classList.add("hidden");
    }
    updateCameraMoveApplyState();
  } catch (e) {
    showAlert("生成运镜提示词失败", e.message);
  }
}

function updateCameraMoveApplyState() {
  const targetSh = findShotByIdInProject(state.cmState.targetShotId);
  const isLocked = Boolean(
    targetSh && (targetSh.locked || (targetSh.locked_fields || []).includes("camera_move"))
  );
  const lockBadge = $("cmLockBadge");
  const lockNotice = $("cmLockNotice");
  const applyBtn = $("btnApplyCameraMove");

  if (isLocked) {
    lockBadge.classList.remove("hidden");
    lockNotice.classList.remove("hidden");
    lockNotice.textContent = targetSh.locked
      ? "🔒 当前镜头已整镜锁定：仅可预览与复制提示词；如需填回覆盖请先解锁。"
      : "🔒 当前镜头的「运镜」字段已锁定：仅可预览与复制提示词；如需填回覆盖请先解锁该字段。";
    applyBtn.disabled = true;
    return;
  }
  lockBadge.classList.add("hidden");
  lockNotice.classList.add("hidden");

  if (state.cmState.hasConflict && !$("cmConflictConfirm").checked) {
    applyBtn.disabled = true;
  } else {
    applyBtn.disabled = false;
  }
}

async function applyCameraMoveToTargetShot() {
  const targetId = state.cmState.targetShotId;
  if (!targetId) return;
  if (state.cmState.hasConflict && !$("cmConflictConfirm").checked) {
    showAlert("请确认拍法冲突", "当前运镜组合存在物理或风格冲突，请先勾选确认或调整选项。");
    return;
  }
  const newMove = $("cmPromptPreview").value.trim();
  if (!newMove) {
    showAlert("提示词为空", "请先选择运镜或输入运镜提示词再填回。");
    return;
  }

  try {
    // Discard any queued debounce for targetId so it cannot overwrite the newly chosen move
    const queued = state.pendingSaves.get(targetId);
    if (queued) {
      clearTimeout(queued.timer);
      state.pendingSaves.delete(targetId);
    }
    const data = await api(`/api/shots/${targetId}`, {
      method: "PATCH",
      body: JSON.stringify({ camera_move: newMove, respect_lock: true }),
    });
    replaceSegmentInTree(data.segment);
    if ($("shotInspectorForm")?.dataset?.editingShotId === targetId) {
      $("inspCameraMove").value = data.shot.camera_move;
    }
    $("cameraMoveModal").classList.add("hidden");
    markSaved("运镜已填回并保存");
    renderTree();
    renderCurrentShots();
    renderInspector();
  } catch (e) {
    showAlert("填回运镜失败", e.message);
  }
}

async function refreshExportPreview() {
  if (!state.activeProject) return;
  const epId = $("exportScopeSelect").value;
  const qs = epId && epId !== "all" ? `?episode_id=${encodeURIComponent(epId)}` : "";
  try {
    const data = await api(`/api/projects/${state.activeProject.id}/export${qs}`);
    $("exportPreviewText").value = data.markdown || "";
  } catch (e) {
    showAlert("生成导出预览失败", e.message);
  }
}

async function refreshLlmModal() {
  try {
    const data = await api("/api/llm/config");
    const cfg = data.config;
    state.llmStatus = cfg;
    ensureSelectOption($("cfgProvider"), cfg.provider || "deepseek");
    $("cfgBaseUrl").value = cfg.base_url || "";
    $("cfgModel").value = cfg.model || "";
    $("cfgKeyEnv").value = cfg.api_key_env || "";
    $("llmConfigBanner").innerHTML = cfg.configured
      ? `✅ 当前已在服务端检测到密钥（来源：<code>${escapeHtml(cfg.key_source)}</code>）。「小说改分镜」「查漏补镜」「自动搭配」可用。`
      : `⚠️ 当前未检测到有效 API 密钥。导入、手选、保存、续做和导出仍可正常使用；如需启用 AI 功能，请设置服务端环境变量 <code>${escapeHtml(cfg.api_key_env)}</code> 或在下方写入本地配置。`;
  } catch (e) {
    showAlert("读取模型配置失败", e.message);
  }
}

function readFileIntoTextarea(event, textareaEl, projectNameEl = null) {
  const file = event.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    textareaEl.value = String(reader.result || "");
    if (projectNameEl && !projectNameEl.value.trim()) {
      projectNameEl.value = file.name.replace(/\.(txt|md|markdown)$/i, "");
    }
  };
  reader.readAsText(file, "utf-8");
}

window.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  loadInitialState();
});
