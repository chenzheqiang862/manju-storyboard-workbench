"""Read-only storyboard review. Rule findings and model hypotheses stay separate."""
import json
import re
from collections import Counter

from .composition import (check_cross_segment_shot_size_continuity,
                          is_shot_composition_unconfirmed, normalize_timeline_beats,
                          resolve_shot_visibility, validate_shot_composition)
from .dialogue_sync import resolve_dialogue_line_targets
from .director_strategy import parse_duration, timed_sections
from .parser import extract_dialogue_lines
from .timing import compute_segment_timing_summary, count_spoken_chars


def _text(value):
    return str(value or "").strip()


def _compact(value):
    return re.sub(r"\s+", "", _text(value))


def _quote(text, match, radius=24):
    return text[max(0, match.start()-radius):min(len(text), match.end()+radius)]


def _finding(kind, severity, category, title, message, suggestion, shot=None, evidence=None):
    return {"code": kind, "severity": severity, "category": category, "title": title,
            "message": message, "suggestion": suggestion, "shot_id": (shot or {}).get("id"),
            "shot_code": (shot or {}).get("shot_code"), "locked": bool((shot or {}).get("locked")),
            "locked_fields": (shot or {}).get("locked_fields") or [], "evidence": evidence or []}


def audit_segment(segment, *, previous=None, following=None, duration=None):
    """Find demonstrable inconsistencies and label weaker textual cues as review items."""
    if duration is not None:
        duration = parse_duration(duration)
    source = _text(segment.get("source_text"))
    sections = timed_sections(source)
    source_duration = sections[-1]["end"] if sections else None
    target = duration if duration is not None else source_duration
    shots = segment.get("shots") or []
    timings, summary = compute_segment_timing_summary(shots, timing_mode=segment.get("timing_mode", "legacy"))
    findings = []
    def add(*args, **kw):
        findings.append(_finding(*args, **kw))

    def source_ev(quote):
        return [{"label": "原文", "quote": quote}]

    def shot_ev(shot, quote):
        return [{"label": f"镜{shot.get('shot_code', '')}", "quote": quote}]

    if not source and not shots:
        add("empty_segment", "review", "完整性", "段落尚未建立", "当前没有原文或镜头。", "导入剧本或新增镜头后再审查。")
    elif not shots or not any(_text(s.get("subject_action")) or _text(s.get("dialogue_text")) or s.get("dialogue_items") for s in shots):
        add("no_shots", "review", "完整性", "尚无可审查的实际分镜", "仅能审查剧本文字，不能核验镜头执行。", "先生成或导入分镜，再执行完整审查。")

    if target is not None and source_duration is not None and abs(target-source_duration) > 0.05:
        add("source_target_mismatch", "warning", "时长", "原文时间轴与目标不一致",
            f"原文明确时间轴为 {source_duration:g} 秒，目标为 {target:g} 秒。", "确认采用哪个时长；不要自动压缩原台词或改变断点。")
    voice_min = sum(t["measured_audio_sec_raw"] if t["has_measured_audio"] else t["voiceover_sec_raw"] for t in timings)
    if target is not None:
        if voice_min > target + 0.05:
            add("voice_over_target", "warning", "时长", "对白预算超过整段目标",
                f"实测音频或口播估算合计 {voice_min:.1f} 秒，目标仅 {target:g} 秒。", "保留定稿台词，延长时长、拆段或核对实测音频；不要强行加速。")
        elif summary["total_duration_sec_raw"] > target + 0.05:
            add("segment_over_target", "warning", "时长", "镜头总时长超出目标",
                f"当前规则估时 {summary['total_duration_sec']:.1f} 秒，目标 {target:g} 秒。", "检查独立空镜、动作留白与剪辑覆盖；不要直接删减锁定项。")

    for section in sections:
        lines = [dl for dl in extract_dialogue_lines(section["source_text"]) if dl.get("speaker") and dl.get("text")]
        spoken = sum(count_spoken_chars(dl["text"], strip_speaker_prefix=False) for dl in lines) / 6
        length = section["end"] - section["start"]
        if spoken > length + 0.05:
            add("source_phase_voice_over", "warning", "时长", "原文时间段内的对白可能装不下",
                f"{section['title']}（{section['start']:g}–{section['end']:g} 秒）识别到约 {spoken:.1f} 秒对白，时间段仅 {length:g} 秒。",
                "核对是否存在备选台词、跨镜延续或配音实测；必要时延长该段，不吞词。",
                evidence=[{"label": "原文识别对白", "quote": _text(dl["text"])} for dl in lines[:4]])

    prior = None
    for shot, t in zip(shots, timings):
        label = f"镜{shot.get('shot_code', '')}"
        actual = t["effective_duration_sec_raw"]
        voice = t["measured_audio_sec_raw"] if t["has_measured_audio"] else t["voiceover_sec_raw"]
        if voice > actual + 0.05:
            add("voice_over_shot", "warning", "时长", "单镜对白可能装不下",
                f"{label} 可用时长 {actual:.1f} 秒，音频或口播估算 {voice:.1f} 秒。", "增加镜头时长，或明确跨镜续句和声音覆盖。", shot)
        if _text(shot.get("subject_action")) and actual <= 0.05 and not t["voiceover_covered"]:
            add("zero_action_time", "warning", "时长", "画面动作没有分配时长", f"{label} 有画面动作但规则估时为 0 秒。", "补填独立动作/停顿时间，或指定有效的声音覆盖关系。", shot, shot_ev(shot, shot["subject_action"]))
        if shot.get("coverage_warning"):
            add("audio_coverage", "warning", "声音", "声画覆盖待核对", _text(shot["coverage_warning"]), "检查声音来源镜号、实际覆盖区间和续句关系。", shot)
        if shot.get("audio_review_needed"):
            add("audio_recheck", "review", "声音", "声音衔接需复核", _text(shot.get("audio_review_reason")) or "原有声音状态需要复核。", "重新核对画内/画外声、口型及切点。", shot)
        for beat in normalize_timeline_beats(shot.get("timeline_beats")):
            m = re.fullmatch(r"(?:第\s*)?(\d+(?:\.\d+)?)\s*(?:秒|s)?", beat["time_mark"])
            if m and float(m[1]) > actual + 0.05 and not t["voiceover_covered"]:
                add("beat_outside_shot", "warning", "时长", "动作节点超出镜头时长", f"{label} 第 {m[1]} 秒的节点超出当前 {actual:.1f} 秒时长。", "调整节点或镜头时长；保留真实动作次序。", shot, shot_ev(shot, f"{beat['time_mark']} {beat['event']}"))
        for issue in validate_shot_composition(shot):
            add(issue["code"], "error" if issue["level"] == "error" else "warning", "构图与声音", "构图 / 口型冲突", issue["message"], "在单镜精修中核对画内、画外、前景、台词与节点。", shot)
        if shot.get("composition_recheck_needed"):
            add("composition_recheck", "review", "构图与声音", "换机位后构图需确认", _text(shot.get("composition_recheck_reason")) or "构图已变更。", "从固定世界站位重新推导画面左右、遮挡、视线与受光面。", shot)
        # A continuous join is the only case where visibility must persist without a cut.
        if prior and shot.get("entry_mode") == "continuous":
            _, end, _, a_issues = resolve_shot_visibility(prior)
            start, _, _, b_issues = resolve_shot_visibility(shot)
            if not a_issues and not b_issues:
                for name in sorted(end.keys() & start.keys()):
                    if end[name] != start[name]:
                        add("continuous_visibility_jump", "warning", "连续性", "连续镜头衔接状态冲突",
                            f"上一镜末尾与本镜开头对「{name}」的可见状态相反。", "核对是否确有遮挡、进出画过程或需要改为硬切。", shot)
        prior = shot

    # Use stable dialogue bindings; continuations do not count as repeated spoken text.
    for line in segment.get("dialogue_lines") or []:
        original = _text(line.get("text"))
        if not original or not line.get("id"):
            continue
        resolved = resolve_dialogue_line_targets(segment, line["id"])
        refs = resolved.get("refs") or []
        if resolved.get("binding_status") != "resolved" or not refs:
            add("dialogue_unresolved", "review", "台词", "定稿台词未确认关联", f"「{line.get('speaker', '')}：{original}」尚未明确绑定到镜头。", "核对是否漏掉台词，或为跨镜/重复台词明确关联镜号。", evidence=[{"label": "定稿台词", "quote": original}])
        else:
            spoken = [r for r in refs if r.get("mode") != "continuation" and r.get("item")]
            rendered = "".join(_text(r["item"].get("text")) for r in spoken)
            wrong_speaker = any(_text(line.get("speaker")) and _text(r["item"].get("speaker")) and _text(r["item"].get("speaker")) != _text(line.get("speaker")) for r in spoken)
            if _compact(rendered) != _compact(original) or wrong_speaker:
                add("dialogue_mismatch", "warning", "台词", "镜头台词与定稿不一致", "已关联镜头的口播内容或说话人与定稿台词不一致。", "核对拆句、续句与说话人，采用前保留逐字台词。", (refs[0] or {}).get("shot"), [{"label": "定稿台词", "quote": original}, {"label": "镜头口播", "quote": rendered or "（未计入口播）"}])

    neighbors = [s for s in (previous, segment, following) if s is not None]
    for warning in check_cross_segment_shot_size_continuity([{"segments": neighbors}]):
        if segment.get("id") not in (warning["prev_segment_id"], warning["next_segment_id"]):
            continue
        sid = warning["next_shot_id"] if segment.get("id") == warning["next_segment_id"] else warning["prev_shot_id"]
        shot = next((s for s in shots if s.get("id") == sid), None)
        add("boundary_repeat", "review", "连续性", "跨段同主体同景别", warning["message"], "确认有意重复还是需要变化构图/切点；保持原台词。", shot)
    if previous and previous.get("shots") and shots and shots[0].get("entry_mode") == "continuous":
        _, end, _, a = resolve_shot_visibility(previous["shots"][-1])
        start, _, _, b = resolve_shot_visibility(shots[0])
        if not a and not b:
            for name in sorted(end.keys() & start.keys()):
                if end[name] != start[name]:
                    add("cross_segment_visibility_jump", "warning", "连续性", "跨段连续镜头可见状态冲突", f"上一段尾镜与本段首镜中「{name}」可见状态不一致。", "明确遮挡或进出画过程，或改为切镜。", shots[0])

    # Text cues are hypotheses, not assertions about story semantics.
    protected = re.search(r"挡在.{0,14}(?:身前|前面)|护在.{0,14}身后|护住", source)
    injured = re.search(r"中箭|中剑|中刀|受伤|倒下|栽倒|渗血|衣襟.{0,8}(?:晕红|暗红)", source[protected.end():]) if protected else None
    if protected and injured:
        gap = source[protected.end():protected.end()+injured.start()]
        if not re.search(r"侧后|盲区|空隙|斜落|漏过|转身|绕过|破防|从.{0,8}(?:侧面|上方|背后)", gap):
            add("protect_injury_cue", "review", "动作因果", "保护与受伤之间的因果待确认", "原文出现保护动作，之后出现受伤/倒下线索；规则无法确认受伤对象与防护关系。", "若被保护者受伤，交代防护失效的可见原因，再拍反应；若并无矛盾则保留。", evidence=source_ev(_quote(source, protected))+source_ev(_quote(source[protected.end():], injured)))
    earlier = re.search(r"倒地|倒下|死亡|咽气|扑倒|战死", source)
    later = re.search(r"醒来|睁开双眼|睁眼|惊醒", source[earlier.end():]) if earlier else None
    if earlier and later and not re.search(r"一切开始之前|[数几一二三四五六七八九十\d]+(?:年|月|天|日|小时)前|倒叙|时间断层|字幕.{0,16}之前", source[earlier.end():earlier.end()+later.start()]):
        add("time_reset_cue", "review", "叙事", "时间跳转可能被误读", "倒下/死亡线索之后出现醒来线索，未识别明确时间标志。可能是同一时间、倒叙或其他剧情。", "如为倒叙，明确时间断层、字幕与表演；如为连续剧情则忽略。", evidence=source_ev(_quote(source, earlier))+source_ev(_quote(source[earlier.end():], later)))
    unconfirmed = [s for s in shots if is_shot_composition_unconfirmed(s) and not s.get("is_empty_shot")]
    if unconfirmed:
        add("composition_unknown", "review", "连续性", "部分镜头缺少构图确认", f"{len(unconfirmed)} 个非空镜尚无明确画内/画外、视线或其他构图记录。", "在单镜精修补充人物站位、可见范围及视线；不把缺失信息视为穿帮。", unconfirmed[0])

    findings.sort(key=lambda f: {"error": 0, "warning": 1, "review": 2}[f["severity"]])
    count = Counter(f["severity"] for f in findings)
    return {"mode": "local", "segment_id": segment.get("id"), "findings": findings,
            "counts": {k: count[k] for k in ("error", "warning", "review")},
            "timing": {"target": target, "source_duration": source_duration, "estimated": summary["total_duration_sec"],
                       "voice_min": round(voice_min, 1), "shot_count": len(shots), "measured_shots": summary["measured_shot_count"]},
            "limitations": "规则检查明确字段与部分文字线索；无法证明剧情、空间、道具或成片连续性正确。审查不修改原文、台词、锁定镜头或数据库。"}


_AI_FIELDS = ("subject_action", "source_quote", "shot_size", "camera_position", "camera_move", "lighting", "focus_depth", "start_subject", "end_subject", "cut_in", "cut_out", "entry_mode", "reference_usage", "director_note", "in_frame_characters", "off_frame_characters", "eyelines", "timeline_beats", "dialogue_items", "audio_bridge", "timing", "locked", "locked_fields")


def model_review_context(segment, previous=None, following=None):
    """Only provide the selected segment and the immediate boundary shots, with evidence IDs."""
    evidence = {"source": {"label": "本段原文", "text": _text(segment.get("source_text"))}}
    def shot_text(s):
        return "\n".join(f"{k}: {json.dumps(s[k], ensure_ascii=False) if isinstance(s[k], (dict, list)) else s[k]}" for k in _AI_FIELDS if s.get(k))
    for s in segment.get("shots") or []:
        evidence[f"shot:{s['id']}"] = {"label": f"镜{s.get('shot_code', '')}", "text": shot_text(s)}
    for key, neighbor, last in (("previous", previous, True), ("following", following, False)):
        if neighbor and neighbor.get("shots"):
            s = neighbor["shots"][-1 if last else 0]
            evidence[key] = {"label": "上一段尾镜" if last else "下一段首镜", "text": shot_text(s)}
    return evidence


def validate_model_findings(raw, segment, evidence):
    """A model's opinions must cite verbatim evidence; no automatic errors or edits."""
    shot_map = {s["id"]: s for s in segment.get("shots") or []}
    allowed = {"动作因果", "连续性", "叙事", "构图与声音", "时长", "台词"}
    result = []
    seen = set()
    if not isinstance(raw, list):
        return result
    for row in raw[:20]:
        if not isinstance(row, dict) or not isinstance(row.get("category"), str) or row.get("category") not in allowed:
            continue
        if not all(isinstance(row.get(k), str) and row[k].strip() for k in ("title", "message", "suggestion")):
            continue
        shot_id = row.get("shot_id")
        if shot_id is not None and (not isinstance(shot_id, str) or shot_id not in shot_map):
            continue
        refs = row.get("evidence")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
            continue
        verified = []
        for ref in refs:
            if not isinstance(ref, dict):
                break
            key, quote = ref.get("key"), ref.get("quote")
            if not isinstance(key, str) or key not in evidence or not isinstance(quote, str) or len(quote.strip()) < 2 or len(quote) > 250 or quote not in evidence[key]["text"]:
                break
            verified.append({"label": evidence[key]["label"], "quote": quote})
        if len(verified) != len(refs):
            continue
        key = (row["category"], row["title"], shot_id)
        if key in seen:
            continue
        seen.add(key)
        result.append(_finding("model_review", "review", row["category"], row["title"][:100], row["message"][:500], row["suggestion"][:500], shot_map.get(shot_id), verified))
        if len(result) == 8:
            break
    return result
