import re
from typing import Any


def normalize_in_frame_characters(raw: Any) -> list[dict]:
    out = []
    if not isinstance(raw, list):
        return out
    seen_names: set[str] = set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        stance = str(it.get("stance") or "").strip()
        screen_pos = str(it.get("screen_pos") or "").strip()
        visible_range = str(it.get("visible_range") or "").strip()
        if not (name or stance or screen_pos or visible_range):
            continue
        # Each character listed at most once when named
        if name and name in seen_names:
            continue
        if name:
            seen_names.add(name)
        out.append({
            "name": name,
            "stance": stance,
            "screen_pos": screen_pos,
            "visible_range": visible_range,
        })
    return out


def normalize_off_frame_characters(raw: Any) -> list[dict]:
    out = []
    if not isinstance(raw, list):
        return out
    seen_names: set[str] = set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        role_in_shot = str(it.get("role_in_shot") or "").strip()
        if not (name or role_in_shot):
            continue
        if name and name in seen_names:
            continue
        if name:
            seen_names.add(name)
        out.append({
            "name": name,
            "role_in_shot": role_in_shot,
        })
    return out


def normalize_foreground_characters(raw: Any) -> list[dict]:
    out = []
    if not isinstance(raw, list):
        return out
    for it in raw:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        body_part = str(it.get("body_part") or "").strip()
        screen_edge = str(it.get("screen_edge") or "").strip()
        frame_share = str(it.get("frame_share") or "").strip()
        if not (name or body_part or screen_edge or frame_share):
            continue
        out.append({
            "name": name,
            "body_part": body_part,
            "screen_edge": screen_edge,
            "frame_share": frame_share,
        })
    return out


def normalize_eyelines(raw: Any) -> list[dict]:
    out = []
    if not isinstance(raw, list):
        return out
    for it in raw:
        if not isinstance(it, dict):
            continue
        character = str(it.get("character") or "").strip()
        target = str(it.get("target") or "").strip()
        screen_direction = str(it.get("screen_direction") or "").strip()
        if not (character or target or screen_direction):
            continue
        out.append({
            "character": character,
            "target": target,
            "screen_direction": screen_direction,
        })
    return out


def normalize_timeline_beats(raw: Any) -> list[dict]:
    out = []
    if not isinstance(raw, list):
        return out
    for it in raw:
        if not isinstance(it, dict):
            continue
        time_mark = str(it.get("time_mark") or "").strip()
        event = str(it.get("event") or "").strip()
        character = str(it.get("character") or "").strip()
        visibility = str(it.get("visibility") or "").strip()
        if not (time_mark or event or character or visibility):
            continue
        beat = {"time_mark": time_mark, "event": event}
        if character or visibility:
            beat.update(character=character, visibility=visibility)
        out.append(beat)
    return out


def resolve_shot_visibility(shot: dict) -> tuple[dict, dict, set, list]:
    """Resolve opening and closing visibility from explicit in-shot transitions."""
    in_names = {c["name"] for c in normalize_in_frame_characters(shot.get("in_frame_characters")) if c["name"]}
    off_names = {c["name"] for c in normalize_off_frame_characters(shot.get("off_frame_characters")) if c["name"]}
    overlap = in_names & off_names
    start = {name: True for name in in_names}
    start.update({name: False for name in off_names - in_names})
    end = start.copy()
    issues = []
    transitions: dict[str, list[tuple[float, str]]] = {}
    incomplete = set()

    for beat in normalize_timeline_beats(shot.get("timeline_beats")):
        name = beat.get("character", "")
        action = beat.get("visibility", "")
        if not (name or action):
            continue
        mark = beat["time_mark"]
        matched = re.fullmatch(r"(?:第\s*)?([0-9]+(?:\.[0-9]+)?)\s*(?:秒|s)?", mark)
        sec = float(matched[1]) if matched else 0
        if not name or action not in {"enter", "exit"} or not 0 < sec < float("inf"):
            if name:
                incomplete.add(name)
            issues.append({
                "level": "error",
                "code": "invalid_visibility_event",
                "message": f"进出画节点「{mark or '未填时间'}」请填角色、秒数（如 2.5）并选择入画或出画。",
            })
            continue
        transitions.setdefault(name, []).append((sec, action))

    moving = set()
    for name, steps in transitions.items():
        if name in incomplete:
            continue
        steps.sort()
        initial = start[name] if name in start and name not in overlap else steps[0][1] == "exit"
        visible = initial
        last_second = 0.0
        for sec, action in steps:
            entering = action == "enter"
            if sec == last_second or visible == entering:
                issues.append({
                    "level": "error",
                    "code": "invalid_visibility_sequence",
                    "message": f"「{name}」在第 {sec:g} 秒的进出画与前一状态冲突，请核对首帧位置和节点顺序。",
                })
                break
            visible = entering
            last_second = sec
        else:
            start[name] = initial
            end[name] = visible
            moving.add(name)

    for name in sorted(overlap - moving):
        issues.append({
            "level": "error",
            "code": "both_in_and_off_frame",
            "message": f"「{name}」同时列在画内和画外。请确认首帧位置，并用进出画节点注明哪一秒改变状态。",
        })
    return start, end, moving, issues


def is_shot_composition_unconfirmed(shot: dict) -> bool:
    """True when none of the composition fields have been explicitly confirmed/filled (legacy/old shots)."""
    in_chars = shot.get("in_frame_characters") or []
    off_chars = shot.get("off_frame_characters") or []
    fg_status = str(shot.get("foreground_status") or "unconfirmed")
    fg_chars = shot.get("foreground_characters") or []
    eyelines = shot.get("eyelines") or []
    beats = shot.get("timeline_beats") or []
    ref = str(shot.get("reference_usage") or "").strip()
    return (
        len(in_chars) == 0
        and len(off_chars) == 0
        and fg_status == "unconfirmed"
        and len(fg_chars) == 0
        and len(eyelines) == 0
        and len(beats) == 0
        and not ref
    )


def foreground_display_label(shot: dict) -> str:
    status = str(shot.get("foreground_status") or "unconfirmed")
    chars = shot.get("foreground_characters") or []
    if status == "none":
        return "无前景人物"
    if status == "specified" and chars:
        parts = []
        for c in chars:
            seg = [c.get("name") or "角色"]
            details = [x for x in (c.get("body_part"), c.get("screen_edge"), c.get("frame_share")) if x]
            if details:
                seg.append(f"（{' · '.join(details)}）")
            parts.append("".join(seg))
        return "；".join(parts)
    if chars:
        return "；".join(
            f"{c.get('name') or '角色'}（{' · '.join(x for x in (c.get('body_part'), c.get('screen_edge'), c.get('frame_share')) if x)}）"
            for c in chars
        )
    return "待确认"


def validate_shot_composition(shot: dict) -> list[dict]:
    """Validate same-shot in-frame vs off-frame conflicts, foreground visible_range consistency, lip-sync ownership & reaction visibility."""
    start_visibility, _, moving, issues = resolve_shot_visibility(shot)
    in_chars = normalize_in_frame_characters(shot.get("in_frame_characters"))
    fg_status = str(shot.get("foreground_status") or "unconfirmed")
    fg_chars = normalize_foreground_characters(shot.get("foreground_characters"))

    in_map = {c["name"]: c for c in in_chars if c.get("name") and start_visibility.get(c["name"])}
    seen_in_frame = {name for name, visible in start_visibility.items() if visible} | moving
    always_off_frame = {name for name, visible in start_visibility.items() if not visible} - moving

    # 2. Foreground partial body MUST also appear in in_frame_characters with matching visible_range
    if fg_status == "specified":
        for fg in fg_chars:
            fname = fg.get("name") or ""
            part = fg.get("body_part") or ""
            if not fname:
                continue
            in_entry = in_map.get(fname)
            if not in_entry:
                issues.append({
                    "level": "error",
                    "code": "foreground_not_in_frame",
                    "message": f"前景人物「{fname}」必须在「画内人物」中也列一次并写清可见范围（只露手、肩、背的角色同样列在画内）。",
                })
            else:
                vr = in_entry.get("visible_range") or ""
                if not vr:
                    issues.append({
                        "level": "error",
                        "code": "foreground_missing_visible_range",
                        "message": f"前景人物「{fname}」的身体局部「{part or '前景局部'}」需写入其「画内人物」可见范围（当前：未填写）。",
                    })
                elif part:
                    part_roots = [c for c in ("肩", "背", "手", "臂", "袖", "发", "头", "侧", "腰", "影", "膝", "脚") if c in part]
                    if part not in vr and not any(tok in vr for tok in part_roots):
                        issues.append({
                            "level": "error",
                            "code": "foreground_missing_visible_range",
                            "message": f"前景人物「{fname}」的身体局部「{part}」需写入其「画内人物」可见范围（当前：{vr}）。",
                        })

    # 3. Dialogue voice_source, mouth visibility & lip-sync ownership + companion visibility
    for dl in (shot.get("dialogue_items") or []):
        if not isinstance(dl, dict):
            continue
        sp = str(dl.get("speaker") or "").strip()
        st = str(dl.get("sound_type") or shot.get("sound_type") or "画内对白").strip()
        vs = str(dl.get("voice_source") or ("画外" if st in ("画外延续", "内心独白(OS)") else "画内")).strip()
        mouth_vis = dl.get("mouth_visible")
        if mouth_vis is None:
            mouth_vis = (vs == "画内")
        else:
            mouth_vis = bool(mouth_vis)
        owner = str(dl.get("lip_sync_owner") or "").strip()

        if vs == "画外":
            if mouth_vis:
                issues.append({
                    "level": "error",
                    "code": "offscreen_mouth_visible",
                    "message": f"「{sp or '说话人'}」声音来自画外，嘴应不可见，且画内人物保持闭口。",
                })
            if owner and not any(k in owner for k in ("无", "闭口", "画外")) and owner in seen_in_frame:
                issues.append({
                    "level": "error",
                    "code": "offscreen_wrong_lip_sync",
                    "message": f"画外对白由「{sp or '画外角色'}」发出，口型归属不能给画内角色「{owner}」。",
                })
            if sp in seen_in_frame and sp not in moving and st == "画外延续":
                issues.append({
                    "level": "warning",
                    "code": "offscreen_speaker_in_frame",
                    "message": f"「{sp}」被标为画外延续，但仍在「画内人物」列表中；若画内完全不可见请移至「画外人物」。",
                })
        else:
            if not mouth_vis:
                issues.append({
                    "level": "warning",
                    "code": "inframe_mouth_hidden",
                    "message": f"「{sp or '说话人'}」为画内声音但嘴不可见，请核对口型归属或是否改标为画外/背面发声。",
                })
            if sp in always_off_frame:
                issues.append({
                    "level": "error",
                    "code": "inframe_speaker_marked_offscreen",
                    "message": f"对白「{sp}」标为画内声音，但「{sp}」当前在「画外人物」中。",
                })
            if mouth_vis and sp and owner and owner != sp and not any(k in owner for k in ("无", "闭口")):
                issues.append({
                    "level": "error",
                    "code": "wrong_lip_sync_owner",
                    "message": f"嘴可见的画内对白由「{sp}」说出，口型归属（当前：{owner}）应给予实际说话人「{sp}」。",
                })

        for cr in (dl.get("companion_reactions") or []):
            if not isinstance(cr, dict):
                continue
            comp = str(cr.get("companion") or "").strip()
            carry = str(cr.get("carryover_shot") or "").strip()
            if comp in always_off_frame and not carry:
                issues.append({
                    "level": "error",
                    "code": "companion_reaction_off_frame",
                    "message": f"同伴「{comp}」在本镜为画外人物，不能安排本镜可见反应；请改为后续承接镜号或移出画内反应。",
                })

    return issues


def check_plan_composition_recheck(cur_shot: dict, cand_shot: dict) -> tuple[bool, str]:
    """Check if adopting candidate plan changed camera_position or shot_size on a shot with existing composition."""
    if not cur_shot or (
        is_shot_composition_unconfirmed(cur_shot)
        and not (cur_shot.get("start_subject") or cur_shot.get("end_subject"))
    ):
        return False, ""
    cur_pos = str(cur_shot.get("camera_position") or "").strip()
    cand_pos = str(cand_shot.get("camera_position") or "").strip()
    cur_size = str(cur_shot.get("shot_size") or "").strip()
    cand_size = str(cand_shot.get("shot_size") or "").strip()
    changed_parts = []
    if cand_pos and cand_pos != cur_pos:
        changed_parts.append(f"机位（{cur_pos or '-'} → {cand_pos}）")
    if cand_size and cand_size != cur_size:
        changed_parts.append(f"景别（{cur_size or '-'} → {cand_size}）")
    if not changed_parts:
        return False, ""
    return True, f"方案变更了{'与'.join(changed_parts)}，已按镜头 ID 保留原构图，请重新核对画内人物、前景、视线与景别。"


_CAM_OR_NOISE_RE = re.compile(
    r"^(?:(?:第[0-9一二三四五六七八九十]+段)?(?:尾镜|首镜|镜[0-9]+)[：:\s]*|"
    r"硬切|切回|切到|转回|单人|双人|正面|背面|侧面|过肩|俯视|顶视|仰视|平视|"
    r"大远景|中远景|远景|全景|中近景|中景|近景|特写|大特写|主观镜头|空镜|画面|镜头)+"
)
_OFFSCREEN_CLAUSE_RE = re.compile(
    r"(?:画外[^，。；\n]*|声音继续[^，。；\n]*|继续说话[^，。；\n]*|听(?:见|到)[^，。；\n]*|[A-Za-z0-9\u4e00-\u9fff]{1,6}的声音[^，。；\n]*)"
)
_SUBJECT_NAME_PATTERN = re.compile(
    r"([A-Za-z0-9\u4e00-\u9fff]{1,4}?)(?=(?:单人|双人|正面|背面|侧面|大远景|中远景|远景|全景|中近景|中景|近景|特写|大特写|站在|坐在|停步|立于|低头|抬头|转身|面向|正对|清晰|入画|看|望|听|走|推|，|。|$))"
)
_NON_SUBJECT_WORDS = {
    "硬切", "切回", "切到", "过肩", "单人", "双人", "正面", "背面", "侧面", "画面", "镜头", "走廊", "桌面",
    "房间", "审讯", "空气", "声音", "时间", "空镜", "全景", "中远景", "中景", "近景", "特写", "大特写", "大远景",
    "远景", "主观", "待填", "待补", "人物", "角色", "新镜", "继续", "门外", "画外", "背景", "前景",
    "尾镜", "首镜", "第1段", "第2段", "第3段",
}


def extract_visual_subject_names(shot: dict, *, at_end: bool = False) -> list[str]:
    """Use the declared subject first, with a conservative fallback for older shots."""
    if not shot:
        return []
    opening, closing, _, _ = resolve_shot_visibility(shot)
    visibility = closing if at_end else opening
    off_names = {name for name, visible in visibility.items() if not visible}
    start_subject = str(shot.get("start_subject") or "").strip()
    end_subject = str(shot.get("end_subject") or "").strip()
    subject = (end_subject or start_subject) if at_end else start_subject
    if subject:
        if subject in {"无", "无人", "空镜"}:
            return []
        return [name for name in re.split(r"\s*[、，,]\s*", subject) if name and name not in off_names]
    if shot.get("is_empty_shot") or shot.get("shot_size") == "空镜":
        return []

    in_chars = normalize_in_frame_characters(shot.get("in_frame_characters"))
    fg_names = {c["name"] for c in normalize_foreground_characters(shot.get("foreground_characters"))}
    if in_chars:
        candidates = []
        for c in in_chars:
            name = c["name"]
            if not name or name in fg_names or name in off_names:
                continue
            description = " ".join(c[key] for key in ("stance", "screen_pos", "visible_range"))
            if not any(marker in description for marker in ("后景", "背景", "虚化", "前景", "只露", "肩背")):
                candidates.append(name)
        return candidates if len(candidates) == 1 else []

    subj_raw = str(shot.get("subject_action") or "").strip()
    if subj_raw:
        # Remove offscreen voice clauses (e.g., "留在屋内的人的声音继续" when visual subject is 管家)
        cleaned = _OFFSCREEN_CLAUSE_RE.sub("", subj_raw).strip()
        cleaned = _CAM_OR_NOISE_RE.sub("", cleaned).strip()
        first_clause = re.split(r"[，,。；;\n：:]", cleaned)[0].strip()
        first_clause_no_prefix = _CAM_OR_NOISE_RE.sub("", first_clause).strip()
        found: list[str] = []
        for candidate_str in (first_clause_no_prefix, cleaned):
            for m in _SUBJECT_NAME_PATTERN.finditer(candidate_str):
                cand = _CAM_OR_NOISE_RE.sub("", m.group(1)).strip()
                if cand and cand not in _NON_SUBJECT_WORDS and cand not in off_names and cand not in found:
                    found.append(cand)
            if found:
                return found

    # Only fall back to dialogue_speaker if it is NOT offscreen voice and subject_action gave no name
    st = str(shot.get("sound_type") or "")
    sp = str(shot.get("dialogue_speaker") or "").strip()
    if sp and sp not in off_names and st not in ("画外延续", "内心独白(OS)", "同期声/无对白"):
        first_sp = re.split(r"[/／、\s]+", sp)[0].strip()
        if first_sp and first_sp not in off_names:
            return [first_sp]
    return []


def check_cross_segment_shot_size_continuity(episodes: list[dict]) -> list[dict]:
    """Check adjacent segments' actual tail shot -> next segment's head shot within each episode.
    On hard cuts (entry_mode != 'continuous'), if primary visual subject is the same character
    and prev tail end shot size == next head start shot size, report '跨段景别重复'."""
    warnings: list[dict] = []
    for ep in (episodes or []):
        segs = [s for s in (ep.get("segments") or []) if (s.get("shots") or [])]
        for idx in range(len(segs) - 1):
            seg_a = segs[idx]
            seg_b = segs[idx + 1]
            prev_tail = seg_a["shots"][-1]
            next_head = seg_b["shots"][0]

            # Case 3: A single continuous shot crossing the boundary -> skip!
            if str(next_head.get("entry_mode") or "cut") == "continuous":
                continue

            end_size = str(prev_tail.get("end_shot_size") or "").strip() or str(prev_tail.get("shot_size") or "").strip()
            start_size = str(next_head.get("start_shot_size") or "").strip() or str(next_head.get("shot_size") or "").strip()
            if not end_size or not start_size or end_size != start_size:
                continue

            subj_a = extract_visual_subject_names(prev_tail, at_end=True)
            subj_b = extract_visual_subject_names(next_head)
            common = [n for n in subj_a if n in subj_b]
            if not common:
                continue

            subject_label = "、".join(common)
            alt_size = "近景或特写" if end_size in ("中远景", "中景", "全景", "中近景") else "中景或中近景"
            ep_lbl = ep.get("ep_number") or ""
            warnings.append({
                "code": "cross_segment_shot_size_repeat",
                "label": "跨段景别重复",
                "episode_id": ep.get("id") or "",
                "ep_number": ep_lbl,
                "prev_segment_id": seg_a.get("id") or "",
                "prev_seg_code": seg_a.get("seg_code") or "",
                "prev_shot_id": prev_tail.get("id") or "",
                "prev_shot_code": prev_tail.get("shot_code") or "",
                "prev_end_shot_size": end_size,
                "next_segment_id": seg_b.get("id") or "",
                "next_seg_code": seg_b.get("seg_code") or "",
                "next_shot_id": next_head.get("id") or "",
                "next_shot_code": next_head.get("shot_code") or "",
                "next_start_shot_size": start_size,
                "subject": subject_label,
                "message": (
                    f"跨段景别重复：{ep_lbl + ' ' if ep_lbl else ''}{seg_a.get('seg_code','')} 尾镜（镜{prev_tail.get('shot_code','')}）"
                    f"与 {seg_b.get('seg_code','')} 首镜（镜{next_head.get('shot_code','')}）硬切衔接，"
                    f"画面主体均为「{subject_label}」，且落幅与起幅景别同为「{end_size}」。"
                    f"建议调整其中一镜的实际构图与景别（如改为{alt_size}），保留原对白、说话人和声音衔接。"
                ),
            })
    return warnings
