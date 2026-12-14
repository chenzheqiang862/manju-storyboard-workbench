import re

_CN_DIGITS = "零一二三四五六七八九"
_YEAR_DIGITS = "零一二三四五六七八九"
_CN_UNITS_SMALL = ["", "十", "百", "千"]
_CN_UNITS_BIG = ["", "万", "亿", "兆"]

# Performance/role annotations inside parentheses or brackets that are NOT spoken aloud
_BRACKET_META_RE = re.compile(r"【[^】]*】|\[[^\]]*\]")
_PAREN_META_RE = re.compile(
    r"[（(]\s*(?:OS|os|画外(?:延续)?|内心(?:独白)?|停顿|沉默|压低|低声|冷笑|轻笑|叹气|哽咽|电话音|混响|耳语|旁白|音效|BGM|音乐|画外音)[^）)]*[）)]"
)
_LINE_SPEAKER_PREFIX_RE = re.compile(
    r"^\s*[A-Za-z0-9\u4e00-\u9fff]{1,8}(?:\s*[（(](?:OS|os|画外|内心独白|内心)[）)])?\s*[：:]\s*"
)
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?=年)")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_SPOKEN_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z]")


def _int_section_to_cn(val: int, is_top_section: bool = True) -> str:
    """Convert 1..9999 integer to spoken Chinese."""
    if val == 0:
        return ""
    digits = [int(d) for d in f"{val:04d}"]
    parts: list[str] = []
    zero_pending = False
    started = False
    for idx, d in enumerate(digits):
        pos = 3 - idx  # 3=千, 2=百, 1=十, 0=个
        if d == 0:
            if started:
                zero_pending = True
            continue
        if zero_pending:
            parts.append("零")
            zero_pending = False
        started = True
        if pos == 1 and d == 1 and not parts and is_top_section:
            # 10..19 at leading position reads "十", "十五", NOT "一十五"
            parts.append("十")
        else:
            parts.append(_CN_DIGITS[d] + _CN_UNITS_SMALL[pos])
    return "".join(parts)


def int_to_chinese(n: int) -> str:
    """Convert a non-negative integer to natural Chinese reading (e.g. 20 -> 二十, 105 -> 一百零五)."""
    if n == 0:
        return "零"
    sections: list[int] = []
    rem = n
    while rem > 0:
        sections.append(rem % 10000)
        rem //= 10000

    out: list[str] = []
    need_zero_between = False
    top_idx = len(sections) - 1
    for idx in range(top_idx, -1, -1):
        sec = sections[idx]
        if sec == 0:
            if out:
                need_zero_between = True
            continue
        is_top = (idx == top_idx)
        if need_zero_between or (not is_top and sec < 1000 and out):
            out.append("零")
        need_zero_between = False
        out.append(_int_section_to_cn(sec, is_top_section=is_top) + _CN_UNITS_BIG[idx])
    return "".join(out)


def number_to_chinese(num_str: str, is_year: bool = False) -> str:
    """Convert an Arabic integer/decimal string to its spoken Chinese form."""
    s = (num_str or "").strip()
    if not s:
        return ""
    if is_year and s.isdigit():
        return "".join(_YEAR_DIGITS[int(ch)] for ch in s)
    if "." in s:
        int_part, frac_part = s.split(".", 1)
        int_cn = int_to_chinese(int(int_part)) if int_part.isdigit() else ""
        frac_cn = "".join(_CN_DIGITS[int(ch)] for ch in frac_part if ch.isdigit())
        if frac_cn:
            return f"{int_cn}点{frac_cn}" if int_cn else f"零点{frac_cn}"
        return int_cn
    if s.isdigit():
        return int_to_chinese(int(s))
    return s


def clean_text_for_spoken_count(raw_text: str, strip_speaker_prefix: bool = True) -> str:
    """Strip optional speaker prefixes, bracketed stage/performance notes, and expand spoken numbers without altering original text."""
    text = (raw_text or "").replace("\r\n", "\n").strip()
    if not text:
        return ""

    cleaned_lines = []
    for line in text.split("\n"):
        ln = line.strip()
        if strip_speaker_prefix:
            ln = _LINE_SPEAKER_PREFIX_RE.sub("", ln)
        ln = _BRACKET_META_RE.sub("", ln)
        ln = _PAREN_META_RE.sub("", ln)
        if ln.strip():
            cleaned_lines.append(ln.strip())
    joined = "".join(cleaned_lines)

    joined = _PCT_RE.sub(lambda m: f"百分之{number_to_chinese(m.group(1))}", joined)
    joined = _YEAR_RE.sub(lambda m: number_to_chinese(m.group(1), is_year=True), joined)
    joined = _NUM_RE.sub(lambda m: number_to_chinese(m.group(0)), joined)
    return "".join(_SPOKEN_TOKEN_RE.findall(joined))


def count_spoken_chars(raw_text: str, strip_speaker_prefix: bool = True) -> int:
    """Count actually spoken characters (e.g. '20万' -> '二十万' = 3 chars; ignores punctuation/spaces/role tags/notes)."""
    return len(clean_text_for_spoken_count(raw_text, strip_speaker_prefix=strip_speaker_prefix))


def count_shot_spoken_chars(shot: dict) -> int:
    """Count total spoken characters across a shot's dialogue_items (or dialogue_text).
    When an independent speaker field exists, preserve the full dialogue body (even colons inside spoken text).
    Items with counts_for_timing == False (continuing offscreen line already counted in an earlier shot) count 0."""
    items = shot.get("dialogue_items")
    if isinstance(items, list) and len(items) > 0:
        total = 0
        for it in items:
            if not isinstance(it, dict):
                continue
            if it.get("counts_for_timing") is False:
                continue
            has_sp = bool(str(it.get("speaker") or "").strip())
            total += count_spoken_chars(it.get("text") or "", strip_speaker_prefix=not has_sp)
        return total
    has_sp = bool(str(shot.get("dialogue_speaker") or "").strip())
    return count_spoken_chars(shot.get("dialogue_text") or "", strip_speaker_prefix=not has_sp)


def estimate_voiceover_seconds(raw_text: str) -> float:
    """Voiceover formula: spoken_chars / 6.0 (30 chars = 5.0 sec), unrounded float."""
    return count_spoken_chars(raw_text) / 6.0


def infer_legacy_empty_shot(shot: dict) -> bool:
    """Heuristic for previewing legacy projects without mutating them."""
    if shot.get("is_empty_shot") is True:
        return True
    if count_shot_spoken_chars(shot) > 0:
        return False
    size = str(shot.get("shot_size") or "")
    subj = str(shot.get("subject_action") or "")
    note = str(shot.get("director_note") or "")
    if size == "空镜":
        return True
    empty_cues = ("空镜", "环境", "外景", "全景建立", "开场建立", "氛围", "座钟", "雨夜", "走廊")
    return any(c in subj or c in note for c in empty_cues)


def compute_shot_timing(
    shot: dict,
    prev_dialogue_shot: dict | None = None,
    timing_mode: str = "v2",
    preview_v2: bool = False,
) -> dict:
    """Compute unrounded timing metrics for a single shot plus rounded 0.1s display fields."""
    spoken_chars = count_shot_spoken_chars(shot)
    voiceover_raw = spoken_chars / 6.0

    is_empty = bool(shot.get("is_empty_shot"))
    if preview_v2 and "is_empty_shot" not in shot:
        is_empty = infer_legacy_empty_shot(shot)
    elif preview_v2 and timing_mode == "legacy" and not is_empty:
        is_empty = infer_legacy_empty_shot(shot)

    voiceover_covered = bool(shot.get("voiceover_covered"))
    if (
        preview_v2
        and not voiceover_covered
        and spoken_chars == 0
        and prev_dialogue_shot is not None
        and str(shot.get("sound_type") or "") == "画外延续"
    ):
        voiceover_covered = True

    raw_empty_unit = shot.get("empty_shot_sec")
    empty_unit = float(raw_empty_unit) if raw_empty_unit is not None else 1.0
    if empty_unit < 0:
        empty_unit = 0.0

    # Independent empty shot adds 1.0s (default) unless covered by continuing voiceover
    independent_empty_raw = empty_unit if (is_empty and not voiceover_covered) else 0.0

    raw_extra = shot.get("extra_action_sec")
    extra_action_raw = max(0.0, float(raw_extra)) if raw_extra is not None else 0.0
    if preview_v2 and timing_mode == "legacy" and spoken_chars == 0 and not is_empty and extra_action_raw == 0.0:
        # Preserve silent character reaction/action timing from legacy shot if not an empty shot
        extra_action_raw = max(0.0, float(shot.get("estimated_duration_sec") or 0.0))

    raw_measured = shot.get("measured_audio_sec")
    has_measured = raw_measured is not None and str(raw_measured).strip() != "" and float(raw_measured) > 0
    measured_raw = float(raw_measured) if has_measured else None

    effective_mode = "v2" if preview_v2 else (timing_mode or "legacy")
    is_locked_dur = bool(shot.get("locked")) or ("estimated_duration_sec" in (shot.get("locked_fields") or []))
    if has_measured:
        # Measured audio replaces ONLY voiceover estimation; extra pause/action and independent empty shot add on top
        effective_raw = measured_raw + independent_empty_raw + extra_action_raw
        duration_source = "measured_audio"
    elif not preview_v2 and is_locked_dur and shot.get("legacy_duration_sec") is not None:
        effective_raw = max(0.0, float(shot.get("estimated_duration_sec") or 0.0))
        duration_source = "locked_preserved"
    elif effective_mode == "legacy":
        effective_raw = max(0.0, float(shot.get("estimated_duration_sec") or 0.0))
        duration_source = "legacy"
    else:
        effective_raw = voiceover_raw + independent_empty_raw + extra_action_raw
        duration_source = "v2_rule"

    covered_by_id = ""
    covered_by_code = ""
    if voiceover_covered:
        covered_by_id = str(shot.get("covered_by_shot_id") or "")
        if prev_dialogue_shot and (not covered_by_id or covered_by_id == prev_dialogue_shot.get("id")):
            covered_by_id = str(prev_dialogue_shot.get("id") or "")
            covered_by_code = str(prev_dialogue_shot.get("shot_code") or "")
        elif prev_dialogue_shot and not covered_by_code:
            covered_by_code = str(prev_dialogue_shot.get("shot_code") or "")

    return {
        "timing_mode": effective_mode,
        "spoken_char_count": spoken_chars,
        "voiceover_sec_raw": voiceover_raw,
        "voiceover_sec": round(voiceover_raw, 1),
        "is_empty_shot": is_empty,
        "voiceover_covered": voiceover_covered,
        "covered_by_shot_id": covered_by_id,
        "covered_by_shot_code": covered_by_code,
        "empty_shot_sec": round(empty_unit, 1),
        "independent_empty_sec_raw": independent_empty_raw,
        "independent_empty_sec": round(independent_empty_raw, 1),
        "extra_action_sec_raw": extra_action_raw,
        "extra_action_sec": round(extra_action_raw, 1),
        "has_measured_audio": has_measured,
        "measured_audio_sec_raw": measured_raw,
        "measured_audio_sec": round(measured_raw, 1) if has_measured else None,
        "effective_duration_sec_raw": effective_raw,
        "effective_duration_sec": round(effective_raw, 1),
        "duration_source": duration_source,
    }


def compute_segment_timing_summary(
    shots: list[dict],
    timing_mode: str = "v2",
    preview_v2: bool = False,
) -> tuple[list[dict], dict]:
    """Compute per-shot timings and exact unrounded segment totals, rounding to 0.1s only for display."""
    prev_dialogue: dict | None = None
    shot_timings: list[dict] = []

    total_chars = 0
    voiceover_sum_raw = 0.0
    empty_sum_raw = 0.0
    extra_sum_raw = 0.0
    measured_sum_raw = 0.0
    total_raw = 0.0
    measured_count = 0
    empty_count = 0
    covered_empty_count = 0

    for sh in (shots or []):
        t = compute_shot_timing(sh, prev_dialogue_shot=prev_dialogue, timing_mode=timing_mode, preview_v2=preview_v2)
        shot_timings.append(t)

        total_chars += t["spoken_char_count"]
        if t["spoken_char_count"] > 0:
            prev_dialogue = {"id": sh.get("id") or "", "shot_code": sh.get("shot_code") or ""}

        if t["is_empty_shot"]:
            if t["voiceover_covered"]:
                covered_empty_count += 1
            else:
                empty_count += 1

        if t["has_measured_audio"]:
            measured_count += 1
            measured_sum_raw += t["measured_audio_sec_raw"] or 0.0
            empty_sum_raw += t["independent_empty_sec_raw"]
            extra_sum_raw += t["extra_action_sec_raw"]
        elif t["duration_source"] == "v2_rule":
            voiceover_sum_raw += t["voiceover_sec_raw"]
            empty_sum_raw += t["independent_empty_sec_raw"]
            extra_sum_raw += t["extra_action_sec_raw"]

        total_raw += t["effective_duration_sec_raw"]

    summary = {
        "timing_mode": "v2" if preview_v2 else (timing_mode or "legacy"),
        "shot_count": len(shots or []),
        "spoken_char_count": total_chars,
        "voiceover_sec_raw": voiceover_sum_raw,
        "voiceover_sec": round(voiceover_sum_raw, 1),
        "empty_shot_sec_raw": empty_sum_raw,
        "empty_shot_sec": round(empty_sum_raw, 1),
        "extra_action_sec_raw": extra_sum_raw,
        "extra_action_sec": round(extra_sum_raw, 1),
        "measured_audio_sec_raw": measured_sum_raw,
        "measured_audio_sec": round(measured_sum_raw, 1),
        "measured_shot_count": measured_count,
        "empty_shot_count": empty_count,
        "covered_empty_shot_count": covered_empty_count,
        "total_duration_sec_raw": total_raw,
        "total_duration_sec": round(total_raw, 1),
    }
    return shot_timings, summary
