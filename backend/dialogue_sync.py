import hashlib
import re
import uuid
from typing import Any

try:
    from .parser import ANY_QUOTE_SPAN_RE, count_spoken_chars
    from .timing import compute_shot_timing
except ImportError:
    from backend.parser import ANY_QUOTE_SPAN_RE, count_spoken_chars
    from backend.timing import compute_shot_timing


_NORM_WS_RE = re.compile(r"\s+")
_SPLIT_PUNCT_CHARS = set("。！？；…，,、：:")


def _norm_ws(text: str) -> str:
    return _NORM_WS_RE.sub("", text or "")


def _short_dl_id() -> str:
    return f"dl_{uuid.uuid4().hex[:10]}"


def compute_line_occurrence_index(dialogue_lines: list[dict], target_idx: int) -> int:
    """Return 0-based occurrence index of target dialogue_lines[target_idx] among earlier lines with same quote text."""
    target = dialogue_lines[target_idx]
    t_text = str(target.get("text") or "")
    t_norm = _norm_ws(t_text)
    occ = 0
    for i in range(target_idx):
        prev = str(dialogue_lines[i].get("text") or "")
        if prev == t_text or (t_norm and _norm_ws(prev) == t_norm):
            occ += 1
    return occ


def replace_quote_in_source_text(
    source_text: str,
    old_text: str,
    new_text: str,
    occurrence_index: int = 0,
    speaker: str = "",
) -> tuple[str, bool]:
    """Replace ONLY the specified quoted occurrence in source_text, leaving narration and other occurrences intact."""
    if not source_text or not old_text:
        return source_text or "", False

    # 1. Exact quoted spans matching old_text
    exact_matches = [m for m in ANY_QUOTE_SPAN_RE.finditer(source_text) if m.group(2) == old_text]
    if exact_matches:
        idx = min(max(0, occurrence_index), len(exact_matches) - 1) if occurrence_index < len(exact_matches) else -1
        if idx >= 0:
            m = exact_matches[idx]
            return source_text[:m.start(2)] + new_text + source_text[m.end(2):], True

    # 2. Whitespace-normalized quoted spans matching old_text
    old_norm = _norm_ws(old_text)
    if old_norm:
        norm_matches = [m for m in ANY_QUOTE_SPAN_RE.finditer(source_text) if _norm_ws(m.group(2)) == old_norm]
        if norm_matches and occurrence_index < len(norm_matches):
            m = norm_matches[max(0, occurrence_index)]
            return source_text[:m.start(2)] + new_text + source_text[m.end(2):], True

    # 3. Direct non-delimited exact substring fallback
    positions = []
    start = 0
    while True:
        pos = source_text.find(old_text, start)
        if pos == -1:
            break
        positions.append(pos)
        start = pos + len(old_text)
    if positions and occurrence_index < len(positions):
        pos = positions[max(0, occurrence_index)]
        return source_text[:pos] + new_text + source_text[pos + len(old_text):], True

    return source_text, False


def ensure_segment_dialogue_bindings(segment: dict) -> tuple[list[dict], list[dict], bool]:
    """Ensure every line in segment['dialogue_lines'] has a stable id & occurrence_index,
    and unambiguously bound legacy shots get stamped with item['line_id'] when safe.
    Returns (lines, updated_shots_if_needed, changed)."""
    lines = [dict(dl) for dl in (segment.get("dialogue_lines") or []) if isinstance(dl, dict)]
    shots = [dict(sh) for sh in (segment.get("shots") or [])]
    changed = False

    # Pre-index existing line_id links across shots
    shots_by_line_id: dict[str, list[tuple[int, int]]] = {}
    for s_idx, sh in enumerate(shots):
        for i_idx, it in enumerate(sh.get("dialogue_items") or []):
            lid = str(it.get("line_id") or "").strip()
            if lid:
                shots_by_line_id.setdefault(lid, []).append((s_idx, i_idx))

    # Pre-index item_id uniqueness by (speaker, text) for deterministic legacy matching
    seen_ids: set[str] = set()
    for idx, dl in enumerate(lines):
        if not str(dl.get("id") or "").strip():
            # Try to reuse the matching shot item's stable id if there is a unique 1-to-1 match
            sp = str(dl.get("speaker") or "").strip()
            txt = str(dl.get("text") or "")
            same_text_lines = sum(
                1 for other in lines
                if str(other.get("text") or "") == txt and (not sp or str(other.get("speaker") or "").strip() == sp)
            )
            matched_item_id = ""
            if same_text_lines == 1:
                cands = [
                    it.get("id")
                    for sh in shots
                    for it in (sh.get("dialogue_items") or [])
                    if str(it.get("text") or "") == txt and (not sp or str(it.get("speaker") or "").strip() == sp)
                ]
                if len(cands) == 1 and cands[0] and cands[0] not in seen_ids:
                    matched_item_id = cands[0]
            if matched_item_id:
                dl["id"] = matched_item_id
            else:
                seed = f"{segment.get('id', '')}:{idx}:{sp}:{txt}"
                cand_id = "dl_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]
                while cand_id in seen_ids:
                    cand_id = _short_dl_id()
                dl["id"] = cand_id
            changed = True
        seen_ids.add(str(dl["id"]))
        occ = compute_line_occurrence_index(lines, idx)
        if dl.get("occurrence_index") != occ:
            dl["occurrence_index"] = occ
            changed = True

    return lines, shots, changed


def _suggest_split_texts(new_text: str, old_parts: list[str]) -> list[str]:
    """Propose split allocations across sequential parts of a multi-shot line, preserving boundaries/punctuation."""
    n_parts = len(old_parts)
    if n_parts <= 0:
        return []
    if n_parts == 1:
        return [new_text]

    total_new = len(new_text)
    total_old = sum(len(p) for p in old_parts)
    if total_new == 0:
        return ["" for _ in range(n_parts)]

    # If the user inserted/edited strictly inside one part while prefix/suffix stayed aligned,
    # try matching existing prefixes/suffixes first; otherwise split proportionally near punctuation.
    cuts: list[int] = [0]
    for k in range(1, n_parts):
        prev_cum = sum(len(p) for p in old_parts[:k])
        target_pos = round(prev_cum * total_new / total_old) if total_old > 0 else round(k * total_new / n_parts)
        min_pos = cuts[-1] + (1 if total_new - cuts[-1] >= (n_parts - k + 1) else 0)
        max_pos = total_new - (n_parts - k)
        pos = max(min_pos, min(max_pos, target_pos)) if max_pos >= min_pos else min_pos

        # Snap to punctuation within +/- 3 chars when reasonable
        best_pos = pos
        for delta in (0, -1, 1, -2, 2, -3, 3):
            cand = pos + delta
            if min_pos <= cand <= max_pos and cand > 0 and new_text[cand - 1] in _SPLIT_PUNCT_CHARS:
                best_pos = cand
                break
        cuts.append(best_pos)
    cuts.append(total_new)
    return [new_text[cuts[i]:cuts[i + 1]] for i in range(n_parts)]


def _shot_brief(sh: dict) -> dict:
    return {
        "shot_id": sh.get("id") or "",
        "shot_code": sh.get("shot_code") or "",
        "dialogue_speaker": sh.get("dialogue_speaker") or "",
        "dialogue_text": sh.get("dialogue_text") or "",
        "subject_action": sh.get("subject_action") or "",
        "locked": bool(sh.get("locked")),
        "locked_fields": list(sh.get("locked_fields") or []),
    }


def resolve_dialogue_line_targets(
    segment: dict,
    line_id: str,
    confirmed_shot_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Resolve exact shot dialogue_item bindings for line_id, detecting legacy ambiguities cleanly."""
    lines, shots, _ = ensure_segment_dialogue_bindings(segment)
    target_idx = next((i for i, dl in enumerate(lines) if dl.get("id") == line_id), -1)
    if target_idx == -1:
        raise ValueError(f"未找到台词条目：{line_id}")

    dl = lines[target_idx]
    sp = str(dl.get("speaker") or "").strip()
    old_text = str(dl.get("text") or "")
    old_norm = _norm_ws(old_text)
    occ = int(dl.get("occurrence_index") if dl.get("occurrence_index") is not None else compute_line_occurrence_index(lines, target_idx))

    # 1. Explicit line_id bindings across shots (primary canonical path!)
    explicit_refs: list[dict] = []
    for sh in shots:
        for it in (sh.get("dialogue_items") or []):
            if str(it.get("line_id") or "").strip() == line_id:
                explicit_refs.append({
                    "shot": sh,
                    "item": it,
                    "mode": "continuation" if it.get("counts_for_timing") is False else "part",
                })

    if explicit_refs:
        return {
            "line": dl,
            "line_index": target_idx,
            "occurrence_index": occ,
            "binding_status": "resolved",
            "binding_reason": "已通过稳定台词 ID 关联",
            "refs": explicit_refs,
            "candidate_shots": [_shot_brief(sh) for sh in shots],
        }

    # 2. If caller explicitly confirmed target shot ID(s) for an ambiguous/legacy line
    if confirmed_shot_ids is not None:
        confirmed_set = [sid for sid in confirmed_shot_ids if sid]
        shot_map = {sh["id"]: sh for sh in shots}
        manual_refs: list[dict] = []
        for sid in confirmed_set:
            sh = shot_map.get(sid)
            if not sh:
                continue
            items = sh.get("dialogue_items") or []
            matched_it = next(
                (
                    it for it in items
                    if (str(it.get("text") or "") == old_text or (old_norm and _norm_ws(it.get("text") or "") == old_norm))
                    and (not sp or str(it.get("speaker") or "").strip() == sp)
                ),
                None,
            )
            if not matched_it and items:
                matched_it = next((it for it in items if not sp or str(it.get("speaker") or "").strip() == sp), items[0])
            manual_refs.append({
                "shot": sh,
                "item": matched_it,
                "mode": "continuation" if (matched_it and matched_it.get("counts_for_timing") is False) else "part",
            })
        return {
            "line": dl,
            "line_index": target_idx,
            "occurrence_index": occ,
            "binding_status": "resolved",
            "binding_reason": "已由用户确认关联镜号",
            "refs": manual_refs,
            "candidate_shots": [_shot_brief(sh) for sh in shots],
        }

    # 3. Legacy heuristic lookup (for segments imported/created before line_id stamping)
    exact_item_refs: list[dict] = []
    for sh in shots:
        for it in (sh.get("dialogue_items") or []):
            it_sp = str(it.get("speaker") or "").strip()
            it_txt = str(it.get("text") or "")
            if sp and it_sp and it_sp != sp:
                continue
            if it_txt == old_text or (old_norm and _norm_ws(it_txt) == old_norm):
                exact_item_refs.append({
                    "shot": sh,
                    "item": it,
                    "mode": "continuation" if it.get("counts_for_timing") is False else "part",
                })

    # Count how many segment dialogue_lines share this same quote text (e.g. duplicate lines!)
    matching_line_indices = [
        i for i, other in enumerate(lines)
        if (str(other.get("text") or "") == old_text or (old_norm and _norm_ws(other.get("text") or "") == old_norm))
        and (not sp or not str(other.get("speaker") or "").strip() or str(other.get("speaker") or "").strip() == sp)
    ]

    if len(matching_line_indices) == 1 and len(exact_item_refs) == 1:
        # Clean 1-to-1 legacy match (e.g. 第2集 镜04)
        return {
            "line": dl,
            "line_index": target_idx,
            "occurrence_index": occ,
            "binding_status": "resolved",
            "binding_reason": "旧项目精确一对一匹配",
            "refs": exact_item_refs,
            "candidate_shots": [_shot_brief(sh) for sh in shots],
        }

    if len(exact_item_refs) > 1:
        # Either duplicate lines without line_id OR 1 line repeated/mirrored across multiple legacy shots -> require user confirmation!
        return {
            "line": dl,
            "line_index": target_idx,
            "occurrence_index": occ,
            "binding_status": "ambiguous",
            "binding_reason": f"旧项目存在 {len(exact_item_refs)} 处相同台词镜头（{[r['shot']['shot_code'] for r in exact_item_refs]}），请确认要同步的镜号后再保存。",
            "refs": exact_item_refs,
            "candidate_shots": [_shot_brief(sh) for sh in shots],
        }

    # Check contiguous multi-shot substring split for legacy segments without line_id
    split_candidates: list[dict] = []
    if old_norm:
        seq_parts = []
        accum = ""
        for sh in shots:
            for it in (sh.get("dialogue_items") or []):
                if it.get("counts_for_timing") is False:
                    continue
                it_sp = str(it.get("speaker") or "").strip()
                it_norm = _norm_ws(it.get("text") or "")
                if not it_norm or (sp and it_sp and it_sp != sp):
                    if seq_parts:
                        seq_parts = []
                        accum = ""
                    continue
                if it_norm in old_norm and old_norm.startswith(accum + it_norm):
                    seq_parts.append({"shot": sh, "item": it, "mode": "part"})
                    accum += it_norm
                    if accum == old_norm:
                        split_candidates = seq_parts
                        break
                else:
                    seq_parts = []
                    accum = ""
                    if it_norm in old_norm and old_norm.startswith(it_norm):
                        seq_parts = [{"shot": sh, "item": it, "mode": "part"}]
                        accum = it_norm
            if split_candidates:
                break

    if split_candidates:
        return {
            "line": dl,
            "line_index": target_idx,
            "occurrence_index": occ,
            "binding_status": "ambiguous",
            "binding_reason": f"检测到台词可能拆在多镜（{', '.join('镜' + r['shot']['shot_code'] for r in split_candidates)}），请确认对应镜号及切分方式。",
            "refs": split_candidates,
            "candidate_shots": [_shot_brief(sh) for sh in shots],
        }

    # 0 matches -> unlinked legacy line (let user pick shot(s) or confirm text-only sync)
    return {
        "line": dl,
        "line_index": target_idx,
        "occurrence_index": occ,
        "binding_status": "unlinked",
        "binding_reason": "未在现有镜头中找到完全一致的对白条目，请确认关联镜号（或确认仅更新台词与原文）。",
        "refs": [],
        "candidate_shots": [_shot_brief(sh) for sh in shots],
    }


def _shot_lock_reason(shot: dict) -> str:
    if shot.get("locked"):
        return f"镜{shot.get('shot_code', '')}已整镜锁定"
    lf = set(shot.get("locked_fields") or [])
    hit = [k for k in ("dialogue_text", "dialogue_items", "dialogue_speaker") if k in lf]
    if hit:
        return f"镜{shot.get('shot_code', '')}的对白字段已锁定"
    return ""


def build_dialogue_sync_preview(
    segment: dict,
    line_id: str,
    new_text: str | None = None,
    confirmed_shot_ids: list[str] | None = None,
    timing_mode: str = "v2",
) -> dict[str, Any]:
    """Build complete preview of affected shots, durations, >3s flags, measured audio review, locks & splits."""
    res = resolve_dialogue_line_targets(segment, line_id, confirmed_shot_ids=confirmed_shot_ids)
    dl = res["line"]
    old_text = str(dl.get("text") or "")
    proposed_text = old_text if new_text is None else str(new_text)
    refs = res["refs"]

    part_refs = [r for r in refs if r["mode"] == "part"]
    old_parts = [str((r["item"] or {}).get("text") or r["shot"].get("dialogue_text") or "") for r in part_refs]
    suggested_parts = _suggest_split_texts(proposed_text, old_parts) if part_refs else []

    part_idx = 0
    affected_shots: list[dict] = []
    lock_conflicts: list[str] = []
    over_3s_shots: list[dict] = []
    measured_review_shots: list[str] = []

    for r in refs:
        sh = r["shot"]
        it = r["item"]
        cur_item_text = str((it or {}).get("text") or sh.get("dialogue_text") or "")
        if r["mode"] == "continuation":
            next_item_text = proposed_text if cur_item_text == old_text else cur_item_text.replace(old_text, proposed_text)
        else:
            next_item_text = suggested_parts[part_idx] if part_idx < len(suggested_parts) else proposed_text
            part_idx += 1

        # Simulate timing recalculation with proposed text
        sim_shot = dict(sh)
        sim_items = [dict(x) for x in (sh.get("dialogue_items") or [])]
        target_item_id = (it or {}).get("id")
        if sim_items:
            updated_any = False
            for sx in sim_items:
                if (target_item_id and sx.get("id") == target_item_id) or (not target_item_id and not updated_any):
                    sx["text"] = next_item_text
                    updated_any = True
            if not updated_any:
                sim_items.append({"speaker": dl.get("speaker") or "", "text": next_item_text, "sound_type": dl.get("type") or "画内对白"})
            sim_shot["dialogue_items"] = sim_items
            sim_shot["dialogue_text"] = next_item_text if len(sim_items) == 1 else "\n".join(x.get("text", "") for x in sim_items)
        else:
            sim_shot["dialogue_speaker"] = dl.get("speaker") or ""
            sim_shot["dialogue_text"] = next_item_text
            sim_shot["dialogue_items"] = [{"speaker": dl.get("speaker") or "", "text": next_item_text, "sound_type": dl.get("type") or "画内对白"}]

        eff_mode = "v2" if not sh.get("measured_audio_sec") else timing_mode
        tm = compute_shot_timing(sim_shot, timing_mode=eff_mode)
        has_measured = tm["has_measured_audio"]
        if has_measured:
            measured_review_shots.append(str(sh.get("shot_code") or ""))

        lock_msg = _shot_lock_reason(sh)
        if lock_msg:
            lock_conflicts.append(lock_msg)

        over_3s = tm["effective_duration_sec_raw"] > 3.0 + 1e-9
        if over_3s:
            over_3s_shots.append({
                "shot_id": sh["id"],
                "shot_code": sh.get("shot_code") or "",
                "estimated_duration_sec": tm["effective_duration_sec"],
            })

        affected_shots.append({
            "shot_id": sh["id"],
            "shot_code": sh.get("shot_code") or "",
            "item_id": target_item_id or "",
            "speaker": str((it or {}).get("speaker") or sh.get("dialogue_speaker") or dl.get("speaker") or ""),
            "mode": r["mode"],
            "counts_for_timing": False if r["mode"] == "continuation" else True,
            "current_text": cur_item_text,
            "suggested_text": next_item_text,
            "spoken_char_count": tm["spoken_char_count"],
            "voiceover_sec": tm["voiceover_sec"],
            "effective_duration_sec": tm["effective_duration_sec"],
            "over_3s": over_3s,
            "has_measured_audio": has_measured,
            "measured_audio_sec": tm["measured_audio_sec"],
            "locked": bool(sh.get("locked")),
            "locked_dialogue": bool(lock_msg),
            "lock_reason": lock_msg,
            "dialogue_version": sh.get("dialogue_version") or "",
        })

    src_text = str(segment.get("source_text") or "")
    _, src_found = replace_quote_in_source_text(
        src_text, old_text, proposed_text, occurrence_index=res["occurrence_index"], speaker=dl.get("speaker") or ""
    )

    return {
        "line": dl,
        "line_id": dl["id"],
        "old_text": old_text,
        "new_text": proposed_text,
        "occurrence_index": res["occurrence_index"],
        "binding_status": res["binding_status"],
        "binding_reason": res["binding_reason"],
        "is_multi_shot_split": len(part_refs) > 1,
        "affected_shots": affected_shots,
        "candidate_shots": res["candidate_shots"],
        "source_quote_found": src_found,
        "lock_conflicts": lock_conflicts,
        "over_3s_shots": over_3s_shots,
        "measured_review_shots": measured_review_shots,
        "segment_updated_at": segment.get("updated_at") or "",
    }
