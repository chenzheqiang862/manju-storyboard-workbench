import re
import uuid

try:
    from .framing_rules import build_offline_supplements
    from .timing import compute_segment_timing_summary, count_spoken_chars, infer_legacy_empty_shot
    from .composition import check_cross_segment_shot_size_continuity, foreground_display_label, is_shot_composition_unconfirmed, resolve_shot_visibility, validate_shot_composition
except ImportError:
    from backend.framing_rules import build_offline_supplements
    from backend.timing import compute_segment_timing_summary, count_spoken_chars, infer_legacy_empty_shot
    from backend.composition import check_cross_segment_shot_size_continuity, foreground_display_label, is_shot_composition_unconfirmed, resolve_shot_visibility, validate_shot_composition


EPISODE_RE = re.compile(r"^\s*(?:#{1,2}\s*)?(第\s*[0-9一二三四五六七八九十百零两—\-]+\s*集[^\n]*)\s*$")
SEG_HEADING_RE = re.compile(r"^\s*(?:#{2,3}\s+(.+?)|(第\s*[0-9一二三四五六七八九十百零两]+\s*[场段幕][^\n]*))\s*$")
TABLE_ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
NUMBERED_SHOT_RE = re.compile(
    r"^\s*(\d+)[\.\、]\s*(?:\*\*([^*：:]+)\*\*[：:]\s*|((?:旧底稿)?原\s*[0-9—\-]+[^：:]*)[：:]\s*)?(.*)$"
)
SHOT_PREFIX_RE = re.compile(
    r"^\s*(?:SHOT\s*|镜\s*|#)?([0-9]+(?:[—\-/／][0-9]+)?(?:\s*补镜)?)\s*[｜|：:]\s*(.+)$",
    re.IGNORECASE,
)

# Match speaker + optional OS/内心 + colon + quoted or unquoted line
SPEAKER_QUOTED_RE = re.compile(
    r"([A-Za-z0-9\u4e00-\u9fa5]{1,12}?)\s*(OS|内心独白|内心|画外)?\s*[：:]\s*[“\"「『]([^”\"」』]+)[”\"」』]",
    re.IGNORECASE,
)
STANDALONE_QUOTE_RE = re.compile(r"[“\"「『]([^”\"」』]{2,})[”\"」』]")
ANY_QUOTE_SPAN_RE = re.compile(r"([“「『])([^”」』]+?)([”」』])")

NON_SHOT_HEADING_KEYWORDS = (
    "前情", "知情范围", "现场位置", "制作与待核", "待核", "参考基线", "参考与", "版本索引", "提示词写法", "范例"
)

CAMERA_VERB_PREFIXES = ("切回", "切到", "转回", "回到", "移到", "移向", "给到", "拍回")
DIRECTION_VERB_PREFIXES = (
    "直视", "盯着", "紧盯", "凝视", "看向", "望向", "面向", "转向", "对着", "朝向",
    "接过", "压低", "放轻", "收回", "克制", "平静", "气恨", "站稳", "站直", "照读",
)
SKIP_BEFORE_QUOTE_RE = re.compile(r"(?:擅加|只说|勿念|不要加|不能加|并非说|独立的|笼统说|原对白)\s*$")
SKIP_AFTER_QUOTE_RE = re.compile(r"^\s*(?:补录|三个字|两个字|四个字|已被明确否定|被明确否定|已否定|已拍)")
META_BEFORE_QUOTE_RE = re.compile(r"(?:保留|删去|去掉)\s*$")

LEADING_MODIFIER_RE = re.compile(
    r"^(?:后来另加|旧底稿|对应交付稿|作者提议|作者|最新|另有|此时|随后|这里|先是|门外|室内|原本|当前)+"
)
TRAILING_ASSET_RE = re.compile(r"(?:图\d+|单人|正面|侧面|略侧|的|本人)+$")
NON_SPEAKER_TOKENS = {
    "OS", "os", "轻", "重", "稳", "慢", "快", "先", "后", "再", "笔", "笔悬停",
    "伤肩稳", "安排上车", "原句", "提议原句", "交付稿", "作者提议原句",
    "对应交付稿", "交付字句", "对白", "台词", "语音", "：", ":",
}

ENV_KEYWORDS = ["雨", "风", "夜", "光", "灯", "影", "墙", "门", "窗", "街", "桌", "椅", "冷", "暗", "雾", "声", "响", "底噪", "钟"]
SOUND_KEYWORDS = ["声", "响", "滴", "啪", "铃", "脚步", "喘", "呼吸", "静", "沉默", "没作声", "低声", "耳语", "震"]
PROP_KEYWORDS = ["手机", "钥匙", "抹布", "茶", "壶", "笔", "纸", "刀", "剑", "玉", "符", "匣", "袋", "鞋", "领带", "衣", "袖口", "门"]
SILENCE_ACTION_KEYWORDS = ["顿", "停", "沉默", "没说话", "不抬头", "闭口", "收紧", "喉结", "扫", "垂眼", "注视", "指尖", "滑进", "护住", "抖"]


def _short_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _split_chinese_sentences(text: str) -> list[str]:
    """Split text into sentences/lines without breaking inside Chinese/ASCII quotes."""
    sentences = []
    buf = []
    quote_depth = 0
    open_q = set("“「『")
    close_q = set("”」』")
    end_punct = set("。！？")
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in open_q:
            quote_depth += 1
            buf.append(ch)
        elif ch in close_q:
            quote_depth = max(0, quote_depth - 1)
            buf.append(ch)
            # If previous char was end punctuation and we just closed the quote, check if line ends or next isn't continuation
            if len(buf) >= 2 and buf[-2] in end_punct and quote_depth == 0:
                s = "".join(buf).strip()
                if s:
                    sentences.append(s)
                buf = []
        elif ch == "\n":
            quote_depth = 0
            s = "".join(buf).strip()
            if s:
                sentences.append(s)
            buf = []
        elif ch in end_punct and quote_depth == 0:
            buf.append(ch)
            # Include immediate closing quote if it follows right after punctuation
            if i + 1 < n and text[i + 1] in close_q:
                i += 1
                buf.append(text[i])
            s = "".join(buf).strip()
            if s:
                sentences.append(s)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        sentences.append(tail)
    return sentences


def _strip_speaker_modifiers(tok: str) -> str:
    s = tok.strip()
    s = LEADING_MODIFIER_RE.sub("", s).strip()
    s = TRAILING_ASSET_RE.sub("", s).strip()
    return s


def _extract_subject_from_clause(clause: str, known_speakers: set[str] | None = None) -> str:
    c = LEADING_MODIFIER_RE.sub("", clause.strip()).strip()
    if not c or any(c.startswith(dv) for dv in DIRECTION_VERB_PREFIXES):
        return ""
    for cv in CAMERA_VERB_PREFIXES:
        if c.startswith(cv) and len(c) > len(cv):
            cand = re.match(r"^([A-Za-z0-9\u4e00-\u9fa5]{1,3})", c[len(cv):].strip())
            if cand and cand.group(1) not in NON_SPEAKER_TOKENS:
                return cand.group(1)
    if known_speakers:
        for ks in sorted(known_speakers, key=len, reverse=True):
            if ks and c.startswith(ks):
                # Avoid false match if ks is followed by another char forming a different word unless it's a known action/particle
                rest = c[len(ks):]
                if not rest or rest[0] in "，,；;：:的在站坐蹲向对朝从用握扶摸抖滑抬转看等按只微略正侧单近中特紧胸头左羽右嘴眼冷气笑说低声":
                    return ks
    m = re.match(
        r"^([A-Za-z0-9\u4e00-\u9fa5]{1,3}?)(?:略侧|正面|侧面|背影|单人|近景|中景|特写|紧近景|全景|胸像|头颈|左肩|右肩|左手|右手|写字|停步|图\d+|站|坐|蹲|向|对|朝|在|从|用|握|扶|摸|抖|滑|抬|转|看|等|按|只露|只微|脸色|神色|语气|声线|目光|开口|低声|冷声|轻声|克制|说|道|问|喊)",
        c,
    )
    if m:
        cand = _strip_speaker_modifiers(m.group(1))
        bad_starts = ("贴", "坐", "嘴", "下颌", "只", "手", "眼", "眉", "头", "脸", "肩", "脚", "鞋", "裙", "气", "无", "先", "后", "再")
        if (
            cand
            and cand not in NON_SPEAKER_TOKENS
            and not cand.startswith(bad_starts)
            and cand not in ("作者", "最新", "对应", "交付", "另有", "这", "那", "其", "左手", "右手", "伤肩", "门外", "声音", "先", "后", "再", "笔悬停", "这里", "此时")
        ):
            return cand
    return ""


def _collect_known_speakers(text: str) -> set[str]:
    """Collect short unambiguous speakers from explicit 'Name：' or 'Name单人/近景/正面/略侧' cues."""
    known = set()
    for m in re.finditer(r"(?:^|[\n。；;，,\s|])([A-Za-z0-9\u4e00-\u9fa5]{1,3}?)(?:\s*(?:OS|内心))?[：:]\s*[“「『]", text):
        cand = _strip_speaker_modifiers(m.group(1))
        if (
            1 <= len(cand) <= 3
            and cand not in NON_SPEAKER_TOKENS
            and not any(cand.startswith(dv) for dv in DIRECTION_VERB_PREFIXES)
            and not cand.startswith(("贴", "坐", "嘴", "下颌", "只", "手", "气", "写", "悬", "按", "声", "停", "先", "后", "再"))
        ):
            known.add(cand)
    for m in re.finditer(r"(?:^|[\n。；;，,\s|])([A-Za-z0-9\u4e00-\u9fa5]{1,3}?)(?:单人|正面|略侧|侧面|站直|站定|从桌上)", text):
        cand = _strip_speaker_modifiers(m.group(1))
        if 1 <= len(cand) <= 3 and cand not in NON_SPEAKER_TOKENS and not cand.startswith(("贴", "坐", "嘴", "只", "这", "那", "先", "后", "再")):
            known.add(cand)
    return known


def _clean_speaker_name(full_text: str, match_start: int, raw_speaker: str, known_speakers: set[str] | None = None) -> str:
    """Resolve concise character name even when storyboard includes blocking, modifiers, or '直视陆'."""
    sp = _strip_speaker_modifiers(raw_speaker)
    for cv in CAMERA_VERB_PREFIXES:
        if sp.startswith(cv) and len(sp) > len(cv):
            return _strip_speaker_modifiers(sp[len(cv):])

    action_or_cam = [
        "正面", "侧面", "略侧", "背影", "单人", "近景", "中景", "特写", "全景", "紧近景", "胸像",
        "站", "坐", "蹲", "走", "停", "停步", "看", "转", "抬", "开口", "低声", "冷声", "声线", "微移",
        "轻声", "语气", "克制", "说", "道", "问", "喊", "接", "补充", "微笑", "照读", "字句",
        "直视", "盯着", "看向", "望向", "面向", "闭口", "平静", "占上风", "无可奈何", "原句", "交付稿",
        "左肩", "右肩", "左手", "右手", "摸", "抖", "滑", "扶", "整理", "安排", "权衡", "伤肩", "替换", "悬停", "写字",
        "贴", "嘴", "下颌", "只", "只露", "出画", "从桌", "跃上",
    ]
    if (
        1 <= len(sp) <= 3
        and sp not in NON_SPEAKER_TOKENS
        and not any(tok in sp for tok in action_or_cam)
        and not any(sp.startswith(dv) for dv in DIRECTION_VERB_PREFIXES)
    ):
        return sp

    # Walk backward across sentences in the same shot/line, checking clauses from left to right (subject first) then right to left
    line_start = full_text.rfind("\n", 0, match_start) + 1
    local_window = full_text[line_start:match_start].strip()
    sents = [s.strip() for s in re.split(r"[。！？\n”]+", local_window) if s.strip()]
    for sent in reversed(sents):
        clauses = [c.strip() for c in re.split(r"[，,；;]", sent) if c.strip()]
        # Prefer right-most known speaker in this sentence (e.g. "……拍客人。客人……" or "……；店员滑下椅子……")
        for clause in reversed(clauses):
            found = _extract_subject_from_clause(clause, known_speakers)
            if found:
                return found

    cand = _strip_speaker_modifiers(re.split(r"[说道问喊低开接抬看站坐转，,]", sp)[0])
    if cand in NON_SPEAKER_TOKENS or any(tok in cand for tok in action_or_cam):
        return ""
    return cand


def extract_dialogue_lines(
    text: str,
    known_speakers: set[str] | None = None,
    deduplicate: bool = False,
) -> list[dict]:
    """Extract verbatim speaker + dialogue lines sequentially, supporting consecutive quotes, duplicates & multi-speaker shots."""
    if known_speakers is None:
        known_speakers = _collect_known_speakers(text)
    lines = []
    seen = set()
    cur_speaker = ""
    cur_type = "画内对白"
    last_quote_end = -1
    occ_counts: dict[str, int] = {}

    for m in ANY_QUOTE_SPAN_RE.finditer(text):
        q_start, q_end = m.start(), m.end()
        quote = m.group(2)
        before_all = text[:q_start]
        after_all = text[q_end:]

        # Skip meta editing annotations / negated phrases
        if SKIP_BEFORE_QUOTE_RE.search(before_all) or SKIP_AFTER_QUOTE_RE.search(after_all):
            continue
        if META_BEFORE_QUOTE_RE.search(before_all) and any(quote in prev["text"] for prev in lines):
            continue
        if re.search(r"替换原来[^。；\n]{0,20}说\s*$", before_all):
            continue

        gap = text[last_quote_end:q_start] if last_quote_end != -1 else before_all
        is_consecutive = last_quote_end != -1 and re.fullmatch(r"[\s，,、。]*", gap) is not None

        clause_start = max(
            before_all.rfind("\n"),
            before_all.rfind("。"),
            before_all.rfind("！"),
            before_all.rfind("？"),
            before_all.rfind("”"),
        ) + 1
        local_prefix = text[clause_start:q_start].strip()

        os_in_prefix = re.search(r"(?:^|[，,\s])(?:OS|内心独白|内心)\s*[：:]\s*$", local_prefix, re.IGNORECASE)
        os_in_suffix = re.match(r"^\s*(?:供后期[^。；\n]*OS|以闭口内心声)", after_all, re.IGNORECASE)
        hw_in_prefix = re.search(r"画外\s*[：:]\s*$", local_prefix)

        if is_consecutive and cur_speaker:
            speaker = cur_speaker
            stype = cur_type
        else:
            colon_m = re.search(r"([^，,。；\n：:]{1,20}?)\s*(?:OS|内心独白|内心|画外)?\s*[：:]\s*$", local_prefix, re.IGNORECASE)
            if colon_m:
                raw_sp = colon_m.group(1).strip()
                cleaned_mod = _strip_speaker_modifiers(raw_sp)
                if not cleaned_mod or raw_sp in NON_SPEAKER_TOKENS or cleaned_mod in NON_SPEAKER_TOKENS:
                    speaker = _clean_speaker_name(text, q_start, local_prefix, known_speakers) or cur_speaker
                else:
                    speaker = _clean_speaker_name(text, q_start, raw_sp, known_speakers) or cur_speaker
            elif re.search(r"(?:说|照读|低声|问|答)\s*$", local_prefix):
                speaker = _clean_speaker_name(text, q_start, local_prefix, known_speakers) or cur_speaker
            else:
                speaker = _clean_speaker_name(text, q_start, local_prefix, known_speakers) or cur_speaker or "待确认说话人"

            if os_in_prefix or os_in_suffix:
                stype = "内心独白(OS)"
            elif hw_in_prefix:
                stype = "画外延续"
            else:
                stype = "画内对白"

        if speaker in NON_SPEAKER_TOKENS or not speaker:
            speaker = cur_speaker or "待确认说话人"

        cur_speaker = speaker
        cur_type = stype
        last_quote_end = q_end

        key = (speaker, quote, stype)
        if deduplicate and key in seen:
            continue
        seen.add(key)
        occ = occ_counts.get(quote, 0)
        occ_counts[quote] = occ + 1
        lines.append({
            "id": _short_id("dl"),
            "speaker": speaker,
            "text": quote,
            "type": stype,
            "occurrence_index": occ,
            "note": "",
        })
    return lines


def estimate_duration_by_text(text: str, base_action_sec: float = 1.0) -> float:
    """Estimate voiceover duration by spoken_chars / 6.0 (30 chars = 5.0 sec), or empty/action fallback."""
    chars = count_spoken_chars(text or "")
    if chars == 0:
        return round(float(base_action_sec), 1)
    return round(chars / 6.0, 1)


def _classify_non_dialogue_sentence(sent: str) -> str | None:
    if any(k in sent for k in SILENCE_ACTION_KEYWORDS):
        return "沉默反应" if any(x in sent for x in ["沉默", "没说话", "不抬头", "闭口", "没作声", "喉结"]) else "小动作"
    if any(k in sent for k in PROP_KEYWORDS):
        return "道具"
    if any(k in sent for k in SOUND_KEYWORDS):
        return "声音"
    if any(k in sent for k in ENV_KEYWORDS):
        return "环境"
    return None


def _build_offline_supplements(source_text: str, shots: list[dict]) -> list[dict]:
    """Scan original novel text for unfilmed environment/sound/prop/action/silence cues with framing rules."""
    return build_offline_supplements({"source_text": source_text, "shots": shots})


def parse_novel_text(raw_text: str, default_ep_title: str = "第1集") -> list[dict]:
    """Parse Chinese novel text into Episode -> Segment -> preliminary Shots & Supplements."""
    text = (raw_text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    lines = text.split("\n")
    episodes: list[dict] = []
    cur_ep = {"ep_number": default_ep_title, "title": "", "raw_blocks": []}

    for line in lines:
        ep_m = EPISODE_RE.match(line)
        if ep_m:
            if cur_ep["raw_blocks"]:
                episodes.append(cur_ep)
            ep_label = ep_m.group(1).strip()
            parts = re.split(r"[｜|：:\s]+", ep_label, maxsplit=1)
            cur_ep = {
                "ep_number": parts[0],
                "title": parts[1] if len(parts) > 1 else "",
                "raw_blocks": [],
            }
        else:
            cur_ep["raw_blocks"].append(line)
    if cur_ep["raw_blocks"] or not episodes:
        episodes.append(cur_ep)

    parsed_episodes = []
    for ep in episodes:
        ep_text = "\n".join(ep["raw_blocks"]).strip()
        if not ep_text:
            continue
        # Split into segments by explicit headings or blank-line groups (~5 lines per segment)
        seg_chunks = []
        cur_title = ""
        cur_lines = []
        for line in ep_text.split("\n"):
            sm = SEG_HEADING_RE.match(line)
            if sm and not SPEAKER_QUOTED_RE.search(line):
                if "\n".join(cur_lines).strip():
                    seg_chunks.append((cur_title, "\n".join(cur_lines).strip()))
                cur_title = (sm.group(1) or sm.group(2) or "").strip()
                cur_lines = []
            else:
                cur_lines.append(line)
        if "\n".join(cur_lines).strip():
            seg_chunks.append((cur_title, "\n".join(cur_lines).strip()))

        # If only 1 huge chunk with blank lines and > 650 chars, split by paragraph groups
        final_chunks = []
        for title, chunk in seg_chunks:
            paras = [p.strip() for p in re.split(r"\n\s*\n", chunk) if p.strip()]
            if len(paras) > 4 and len(chunk) > 600:
                for idx in range(0, len(paras), 3):
                    sub = "\n\n".join(paras[idx:idx + 3])
                    sub_title = f"{title}（{idx // 3 + 1}）" if title else ""
                    final_chunks.append((sub_title, sub))
            else:
                final_chunks.append((title, chunk))

        segments = []
        shot_counter = 1
        for s_idx, (seg_title, seg_text) in enumerate(final_chunks, start=1):
            d_lines = extract_dialogue_lines(seg_text)
            dl_cursor = 0
            sentences = _split_chinese_sentences(seg_text)
            shots = []
            # Keep at most 1 opening scene-establishing shot if the first sentence is non-dialogue;
            # leave remaining environment/sound/prop/micro-action/silence cues for supplement_suggestions so user decides!
            used_opening_env = False
            for idx_sent, sent in enumerate(sentences):
                dm = SPEAKER_QUOTED_RE.search(sent)
                if dm:
                    speaker = _clean_speaker_name(sent, dm.start(), dm.group(1))
                    mode = (dm.group(2) or "").strip().upper()
                    stype = "内心独白(OS)" if mode in ("OS", "内心独白", "内心") else "画内对白"
                    quote = dm.group(3)
                    matched_dl = None
                    for dl_i in range(dl_cursor, len(d_lines)):
                        if d_lines[dl_i].get("text") == quote:
                            matched_dl = d_lines[dl_i]
                            dl_cursor = dl_i + 1
                            break
                    prefix_action = sent[:dm.start()].strip()
                    shots.append({
                        "shot_code": f"{shot_counter:02d}",
                        "source_origin": "novel_adapted",
                        "is_director_suggestion": False,
                        "source_quote": sent,
                        "subject_action": f"{speaker}：{prefix_action or '面向对手站定'}，说出台词。",
                        "shot_size": "中近景",
                        "camera_position": f"{speaker}单人轴线机位",
                        "angle": "平视",
                        "camera_move": "固定机位，人物处于画面重心",
                        "sound_type": stype,
                        "dialogue_speaker": speaker,
                        "dialogue_text": quote,
                        "dialogue_items": [
                            {
                                "line_id": matched_dl["id"] if matched_dl else "",
                                "speaker": speaker,
                                "text": quote,
                                "sound_type": stype,
                            }
                        ],
                        "audio_bridge": "本镜说完硬切",
                        "cut_in": "开口前微动作起切入",
                        "cut_out": "句末落字停顿0.3秒切出",
                        "estimated_duration_sec": estimate_duration_by_text(quote),
                        "director_note": "由小说对白句初步拆出，可通过右侧自动搭配生成两套拍法。",
                    })
                    shot_counter += 1
                elif idx_sent == 0 and not used_opening_env:
                    cat = _classify_non_dialogue_sentence(sent) or "环境"
                    used_opening_env = True
                    is_empty_open = cat in ("环境", "道具", "声音")
                    shots.append({
                        "shot_code": f"{shot_counter:02d}",
                        "source_origin": "novel_adapted",
                        "is_director_suggestion": False,
                        "source_quote": sent,
                        "subject_action": f"开场{cat}建立：{sent}",
                        "shot_size": "空镜" if is_empty_open else "中景",
                        "camera_position": "主空间建立机位",
                        "angle": "平视",
                        "camera_move": "从环境主元素起机，缓推入人物所在位置",
                        "sound_type": "同期声/无对白",
                        "dialogue_speaker": "",
                        "dialogue_text": "",
                        "audio_bridge": "环境同期声入戏",
                        "cut_in": "段落开场切入",
                        "cut_out": "空间与氛围建立完成切出",
                        "is_empty_shot": is_empty_open,
                        "empty_shot_sec": 1.0,
                        "extra_action_sec": 0.0 if is_empty_open else 1.5,
                        "estimated_duration_sec": 1.0 if is_empty_open else 1.5,
                        "director_note": "由小说开场环境/氛围拆出，其余细节已列入「查漏补镜」供决定是否采用。",
                    })
                    shot_counter += 1

            if not shots:
                shots.append({
                    "shot_code": f"{shot_counter:02d}",
                    "source_origin": "novel_adapted",
                    "is_director_suggestion": False,
                    "source_quote": seg_text[:120],
                    "subject_action": seg_text[:120],
                    "shot_size": "空镜",
                    "camera_position": "主场景轴线",
                    "angle": "平视",
                    "camera_move": "固定机位",
                    "sound_type": "同期声/无对白",
                    "dialogue_speaker": "",
                    "dialogue_text": "",
                    "audio_bridge": "环境声",
                    "cut_in": "段落开始",
                    "cut_out": "段落结束",
                    "is_empty_shot": True,
                    "empty_shot_sec": 1.0,
                    "extra_action_sec": 0.0,
                    "estimated_duration_sec": 1.0,
                    "director_note": "初步段落镜头",
                })
                shot_counter += 1

            supplements = _build_offline_supplements(seg_text, shots)
            segments.append({
                "seg_code": f"第{s_idx}段",
                "title": seg_title or f"场次片段 {s_idx}",
                "source_text": seg_text,
                "dialogue_lines": d_lines,
                "action_notes": "；".join(
                    sh["source_quote"] for sh in shots if sh["sound_type"] == "同期声/无对白"
                ),
                "shots": shots,
                "supplement_suggestions": supplements,
            })

        parsed_episodes.append({
            "ep_number": ep["ep_number"],
            "title": ep["title"],
            "segments": segments,
        })
    return parsed_episodes


def _parse_shot_body(shot_code: str, body: str, known_speakers: set[str] | None = None) -> dict:
    """Extract per-sentence speakers, verbatim dialogue items, shot size, angle, sound type from an imported shot."""
    d_lines = extract_dialogue_lines(body, known_speakers=known_speakers, deduplicate=True)
    dialogue_items = [
        {
            "speaker": dl.get("speaker") or "",
            "text": dl.get("text") or "",
            "sound_type": dl.get("type") or "画内对白",
        }
        for dl in d_lines
    ]
    speakers = []
    for it in dialogue_items:
        if it["speaker"] and it["speaker"] not in speakers:
            speakers.append(it["speaker"])
    speaker = " / ".join(speakers)
    if len(speakers) > 1:
        dialogue_text = "\n".join(
            f"{it['speaker']}：{it['text']}" if it["speaker"] else it["text"]
            for it in dialogue_items
        )
    else:
        dialogue_text = "".join(it["text"] for it in dialogue_items)

    types = []
    for it in dialogue_items:
        if it["sound_type"] and it["sound_type"] not in types:
            types.append(it["sound_type"])
    sound_type = types[0] if len(types) == 1 else ("混合" if len(types) > 1 else "同期声/无对白")
    if not dialogue_items and any(k in body for k in ["OS", "内心"]):
        sound_type = "内心独白(OS)"

    shot_size = "中近景"
    for sz in ["大特写", "特写", "紧近景", "中近景", "近景", "中景", "全景", "中远景", "大远景", "远景", "主观"]:
        if sz in body:
            shot_size = sz
            break

    angle = "平视"
    for ag in ["顶视", "俯视", "仰视", "过肩", "侧面", "正面"]:
        if ag in body:
            angle = "平视" if ag == "正面" else ag
            break

    camera_move = "固定机位"
    if any(k in body for k in ["逆时针", "顺时针", "移到", "慢摇", "推", "拉", "甩", "横移", "跟随"]):
        camera_move = "含镜头运动（请核对起-经-落描述）：" + body[:80]

    spoken_chars = sum(count_spoken_chars(it.get("text") or "") for it in dialogue_items)
    if spoken_chars > 0:
        is_empty = False
        extra_sec = 0.0
        est_sec = round(spoken_chars / 6.0, 1)
    else:
        is_empty = infer_legacy_empty_shot({"shot_size": shot_size, "subject_action": body})
        extra_sec = 0.0 if is_empty else 1.5
        est_sec = 1.0 if is_empty else 1.5

    return {
        "shot_code": shot_code.strip(),
        "source_origin": "imported",
        "is_director_suggestion": False,
        "source_quote": "",
        "subject_action": body.strip(),
        "shot_size": shot_size,
        "camera_position": "按导入描述核定机位",
        "angle": angle,
        "camera_move": camera_move,
        "sound_type": sound_type,
        "dialogue_speaker": speaker,
        "dialogue_text": dialogue_text,
        "dialogue_items": dialogue_items,
        "audio_bridge": "以切点为准",
        "cut_in": "承接上一镜",
        "cut_out": "硬切下一镜",
        "is_empty_shot": is_empty,
        "voiceover_covered": False,
        "empty_shot_sec": 1.0,
        "extra_action_sec": extra_sec,
        "estimated_duration_sec": est_sec,
        "director_note": "从现有分镜文本导入，可手动微调镜号/说话人或执行自动搭配。",
    }


def _is_non_shot_heading(heading: str) -> bool:
    return any(kw in heading for kw in NON_SHOT_HEADING_KEYWORDS)


def parse_existing_storyboard(
    raw_storyboard: str,
    novel_source_text: str = "",
    default_ep_title: str = "第1集",
) -> list[dict]:
    """Parse existing Chinese storyboard (Markdown tables, numbered lists, SHOT lines) into Episode->Segment->Shot."""
    text = (raw_storyboard or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    novel_clean = (novel_source_text or "").replace("\r\n", "\n").strip()
    known_speakers = _collect_known_speakers(text)
    lines = text.split("\n")

    episodes = []
    cur_ep = {"ep_number": default_ep_title, "title": "", "segments": []}
    cur_seg = None
    in_meta_section = False
    has_seen_any_heading = False
    background_notes: list[str] = []

    def ensure_seg(title: str = "导入分镜段"):
        nonlocal cur_seg
        if cur_seg is None:
            cur_seg = {
                "seg_code": f"第{len(cur_ep['segments']) + 1}段",
                "title": title,
                "shots": [],
                "raw_lines": [],
            }

    for line in lines:
        s = line.strip()
        if not s:
            continue
        # Skip markdown table header separator
        if re.match(r"^\|[\s\-:|]+\|$", s):
            continue

        # Top-level document title (# 《...》...)
        if s.startswith("# ") and not EPISODE_RE.match(s):
            has_seen_any_heading = True
            background_notes.append(s.lstrip("# ").strip())
            continue

        ep_m = EPISODE_RE.match(s)
        if ep_m:
            in_meta_section = False
            has_seen_any_heading = True
            if cur_seg and cur_seg["shots"]:
                cur_ep["segments"].append(cur_seg)
                cur_seg = None
            if cur_ep["segments"]:
                episodes.append(cur_ep)
            ep_label = ep_m.group(1).strip()
            parts = re.split(r"[｜|：:\s]+", ep_label, maxsplit=1)
            cur_ep = {"ep_number": parts[0], "title": parts[1] if len(parts) > 1 else "", "segments": []}
            continue

        # Section heading (e.g. ## 前情..., ## 本集｜..., ## 切黑后可续..., ## 制作与待核)
        if s.startswith("##") or SEG_HEADING_RE.match(s):
            has_seen_any_heading = True
            heading = re.sub(r"^#{1,4}\s*", "", s).strip()
            if cur_seg and cur_seg["shots"]:
                cur_ep["segments"].append(cur_seg)
                cur_seg = None
            if _is_non_shot_heading(heading):
                in_meta_section = True
                background_notes.append(f"【{heading}】")
                continue
            in_meta_section = False
            cur_seg = {
                "seg_code": f"第{len(cur_ep['segments']) + 1}段",
                "title": heading,
                "shots": [],
                "raw_lines": [],
            }
            continue

        if in_meta_section:
            background_notes.append(s)
            continue

        # Markdown table row: | 镜号 | 描述 |
        tm = TABLE_ROW_RE.match(s)
        if tm:
            cells = [c.strip() for c in tm.group(1).split("|")]
            if len(cells) >= 2:
                if cells[0] in ("镜号", "编号", "Shot", "批次"):
                    continue
                ensure_seg()
                shot_code = cells[0]
                body = " ".join(c for c in cells[1:] if c)
                cur_seg["shots"].append(_parse_shot_body(shot_code, body, known_speakers=known_speakers))
                cur_seg["raw_lines"].append(s)
                continue

        # Numbered item: 1. 旧底稿原 22—24：... or 3. **最新门外...**：...
        nm = NUMBERED_SHOT_RE.match(s)
        if nm:
            ensure_seg()
            shot_code = (nm.group(3) or nm.group(1)).strip()
            body = nm.group(4).strip()
            cur_seg["shots"].append(_parse_shot_body(shot_code, body, known_speakers=known_speakers))
            cur_seg["raw_lines"].append(s)
            continue

        # Explicit SHOT / 镜 prefix
        sm = SHOT_PREFIX_RE.match(s)
        if sm:
            ensure_seg()
            cur_seg["shots"].append(_parse_shot_body(sm.group(1), sm.group(2)))
            cur_seg["raw_lines"].append(s)
            continue

        # Skip bullet notes or intro prose before any shot segment so background notes don't become fake shots
        if s.startswith("- ") or s.startswith("* ") or (has_seen_any_heading and cur_seg is None):
            background_notes.append(s)
            continue

        # Fallback: only create a shot from raw prose if user pasted bare lines with explicit shot/dialogue cues
        if SPEAKER_QUOTED_RE.search(s):
            ensure_seg()
            cur_seg["raw_lines"].append(s)
            idx = len(cur_seg["shots"]) + 1
            cur_seg["shots"].append(_parse_shot_body(f"{idx:02d}", s))
        else:
            background_notes.append(s)

    if cur_seg and cur_seg["shots"]:
        cur_ep["segments"].append(cur_seg)
    if cur_ep["segments"]:
        episodes.append(cur_ep)

    # If file had only plain lines without tables/numbers/markers, fall back to paragraph shots
    if not episodes and background_notes:
        fallback_shots = []
        for idx, b in enumerate(background_notes, start=1):
            if b.startswith("【"):
                continue
            fallback_shots.append(_parse_shot_body(f"{idx:02d}", b))
        if fallback_shots:
            episodes = [{
                "ep_number": default_ep_title,
                "title": "",
                "segments": [{
                    "seg_code": "第1段",
                    "title": "导入分镜段",
                    "shots": fallback_shots,
                    "raw_lines": list(background_notes),
                }],
            }]
            background_notes = []

    bg_text = "\n".join(background_notes).strip()
    all_segs = [seg for ep in episodes for seg in ep["segments"]]
    for seg in all_segs:
        seg_shots = seg["shots"]
        seg_lines = []
        occ_counts = {}
        for sh in seg_shots:
            for it in (sh.get("dialogue_items") or []):
                sp = str(it.get("speaker") or "").strip()
                txt = str(it.get("text") or "")
                st = str(it.get("sound_type") or sh.get("sound_type") or "画内对白").strip()
                if not txt.strip():
                    continue
                lid = _short_id("dl")
                it["line_id"] = lid
                occ = occ_counts.get(txt, 0)
                occ_counts[txt] = occ + 1
                seg_lines.append({
                    "id": lid,
                    "speaker": sp,
                    "text": txt,
                    "type": st,
                    "occurrence_index": occ,
                    "note": "",
                })
        seg["dialogue_lines"] = seg_lines
        if novel_clean:
            seg["source_text"] = novel_clean
            seg["supplement_suggestions"] = _build_offline_supplements(seg["source_text"], seg_shots)
        else:
            seg["source_text"] = "\n".join(seg.get("raw_lines") or [sh["subject_action"] for sh in seg_shots])
            seg["supplement_suggestions"] = []
        seg["action_notes"] = bg_text
        seg.pop("raw_lines", None)

    return episodes


def export_project_markdown(project_tree: dict, episode_id: str | None = None) -> str:
    """Export selected shots in exact playback order as a shoot-ready Markdown storyboard."""
    timing_mode = project_tree.get("timing_mode") or "legacy"
    rule_hint = (
        "新规则（口播=实际念出字数÷6；独立空镜默认1.0秒；口播覆盖不另加时；有实测音频按实测排镜）"
        if timing_mode == "v2"
        else "旧版估算时长（可在工作台预览并应用新时长规则）"
    )
    lines = [
        f"# 《{project_tree['name']}》拍摄分镜单",
        "",
        f"> 导出说明：以下严格按当前「集 → 段 → 实际镜头顺序」排列；未标注实测音频的镜头时长均为**估算**。时长规则：{rule_hint}。",
        "",
    ]
    episodes = project_tree.get("episodes") or []
    if episode_id:
        episodes = [ep for ep in episodes if ep["id"] == episode_id]

    for ep in episodes:
        ep_head = f"## {ep['ep_number']}" + (f"｜{ep['title']}" if ep.get("title") else "")
        lines.append(ep_head)
        lines.append("")
        ep_boundary_warnings = check_cross_segment_shot_size_continuity([ep])
        for seg in ep.get("segments") or []:
            head_warns = [w for w in ep_boundary_warnings if w.get("next_segment_id") == seg.get("id")]
            for hw in head_warns:
                lines.append(f"> ⚠️ **{hw['label']}**：{hw['message']}")
                lines.append("")
            status_map = {"selected": "已选定拍法", "draft": "草稿", "unselected": "未选拍法"}
            status_label = status_map.get(seg.get("plan_status"), "未选拍法")
            seg_head = f"### {seg['seg_code']}" + (f"｜{seg['title']}" if seg.get("title") else "") + f"（{status_label}）"
            lines.append(seg_head)
            lines.append("")
            shots = seg.get("shots") or []
            if not shots:
                lines.append("_本段暂无镜头_")
                lines.append("")
                continue
            seg_timings, summary = compute_segment_timing_summary(shots, timing_mode=timing_mode)
            lines.append("| 顺序 | 镜号 | 来源/标记 | 画面主体与动作 | 景别/机位/角度 | 运镜（起→经→落） | 灯光 | 主体与焦点 | 人物构图与视线 | 切入方式/时间节点 | 声音、口型与表演 | 切入 / 切出 | 口播/空镜/排镜时长 | 参考图用途 |")
            lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
            for idx, (sh, tm) in enumerate(zip(shots, seg_timings), start=1):
                origin_badge = "编导建议" if sh.get("is_director_suggestion") else ("导入" if sh.get("source_origin") == "imported" else "原分镜")
                if sh.get("locked"):
                    origin_badge += " / 已锁定"
                if tm.get("voiceover_covered"):
                    origin_badge += " / 口播覆盖空镜" if tm.get("is_empty_shot") else " / 口播覆盖反应镜"
                elif tm.get("is_empty_shot"):
                    origin_badge += " / 独立空镜"
                size_lbl = sh.get("shot_size", "")
                if sh.get("start_shot_size") or sh.get("end_shot_size"):
                    s_sz = sh.get("start_shot_size") or size_lbl
                    e_sz = sh.get("end_shot_size") or size_lbl
                    size_lbl = f"{size_lbl}（起:{s_sz}→落:{e_sz}）"
                cam_spec = f"{size_lbl} / {sh.get('camera_position','')} / {sh.get('angle','')}"
                if sh.get("audience_gain"):
                    gain = sh["audience_gain"].replace("|", "｜").replace("\n", " ")
                    cam_spec += f"<br>【观众会多看懂】{gain}"
                if sh.get("director_note"):
                    note = sh["director_note"].replace("|", "｜").replace("\n", " ")
                    cam_spec += f"<br>【景别与拍摄用意】{note}"
                sound_spec = sh.get("sound_type", "")
                if sh.get("audio_bridge"):
                    sound_spec += f"（{sh['audio_bridge']}）"

                def _fmt_item_block(it: dict) -> str:
                    sp_lbl = it.get("speaker") or "未知"
                    st_lbl = it.get("sound_type") or sh.get("sound_type") or "画内对白"
                    vs_lbl = it.get("voice_source") or ("画外" if st_lbl in ("画外延续", "内心独白(OS)") else "画内")
                    mv_lbl = "嘴可见" if it.get("mouth_visible", vs_lbl == "画内") else "嘴不可见"
                    owner_lbl = it.get("lip_sync_owner") or (sp_lbl if mv_lbl == "嘴可见" else "无（画内闭口）")
                    timing_tag = "｜延续同句不重计" if it.get("counts_for_timing") is False else ""
                    txt = (it.get("text") or "").replace("\n", " ").replace("|", "｜")
                    parts = [f"{sp_lbl}（{st_lbl}｜声音:{vs_lbl}｜{mv_lbl}｜口型:{owner_lbl}{timing_tag}）：“{txt}”"]
                    perf = (it.get("speaking_performance") or "").replace("\n", " ").replace("|", "｜")
                    if perf:
                        parts.append(f"【说话表演】{perf}")
                    for cr in it.get("companion_reactions") or []:
                        comp = (cr.get("companion") or "同伴").replace("|", "｜")
                        react = (cr.get("reaction") or "").replace("\n", " ").replace("|", "｜")
                        carry = (cr.get("carryover_shot") or "").strip()
                        carry_s = f"（承接：镜{carry}）" if carry else ""
                        parts.append(f"【同伴反应·{comp}】{react}{carry_s}")
                    return "<br>".join(parts)

                items = sh.get("dialogue_items") or []
                if items:
                    speakers_uniq = []
                    for it in items:
                        sp = (it.get("speaker") or "").strip()
                        if sp and sp not in speakers_uniq:
                            speakers_uniq.append(sp)
                    speaker = " / ".join(speakers_uniq) if speakers_uniq else "-"
                    dialogue = f"声音：{sound_spec}<br>说话人：{speaker}<br>" + "<br>".join(_fmt_item_block(it) for it in items)
                else:
                    speaker = sh.get("dialogue_speaker") or "-"
                    d_raw = (sh.get("dialogue_text") or "（无对白）").replace("\n", " ").replace("|", "｜")
                    dialogue = f"声音：{sound_spec}<br>说话人：{speaker}<br>{d_raw}"

                unconfirmed = is_shot_composition_unconfirmed(sh)
                opening, _, moving, _ = resolve_shot_visibility(sh)
                in_chars = [
                    c for c in sh.get("in_frame_characters") or []
                    if c.get("name") not in moving or opening[c["name"]]
                ]
                off_chars = [
                    c for c in sh.get("off_frame_characters") or []
                    if c.get("name") not in moving or not opening[c["name"]]
                ]
                eyelines = sh.get("eyelines") or []
                in_str = (
                    "；".join(
                        f"{c.get('name','?')}({c.get('stance','-')}/{c.get('screen_pos','-')}/{c.get('visible_range','-')})"
                        for c in in_chars
                    )
                    if in_chars
                    else "待确认"
                )
                off_str = (
                    "；".join(f"{c.get('name','?')}({c.get('role_in_shot','-')})" for c in off_chars)
                    if off_chars
                    else ("待确认" if unconfirmed else "无")
                )
                fg_str = foreground_display_label(sh)
                eye_str = (
                    "；".join(
                        f"{e.get('character','?')}→{e.get('target','-')}（{e.get('screen_direction','-')}）"
                        for e in eyelines
                    )
                    if eyelines
                    else "待确认"
                )
                comp_issues = validate_shot_composition(sh)
                comp_warn = ""
                if comp_issues:
                    comp_warn = "<br>【构图校验】" + "；".join(i["message"] for i in comp_issues)
                subject = sh.get("start_subject") or ""
                end_subject = sh.get("end_subject") or ""
                subject_line = f"主要拍谁：{subject or '待确认'}<br>" if subject or end_subject else ""
                if end_subject:
                    subject_line += f"落幅主体：{end_subject}<br>"
                comp_cell = f"{subject_line}画内：{in_str}<br>画外：{off_str}<br>前景：{fg_str}<br>视线：{eye_str}{comp_warn}".replace("|", "｜")

                entry_mode_lbl = "承接同一连续镜头" if sh.get("entry_mode") == "continuous" else "硬切（首帧即用本镜构图）"
                beats = sh.get("timeline_beats") or []
                beat_lines = []
                for beat in beats:
                    action = {"enter": "入画", "exit": "出画"}.get(beat.get("visibility"), "")
                    description = " ".join(filter(None, (beat.get("character"), action, beat.get("event"))))
                    beat_lines.append(f"[{beat.get('time_mark','')}] {description}")
                beats_str = "<br>".join(beat_lines)
                if moving:
                    first_frame = "、".join(
                        f"{name}{'在画内' if opening[name] else '在画外'}" for name in sorted(moving)
                    )
                    beats_str = f"首帧：{first_frame}<br>{beats_str}"
                entry_cell = (f"{entry_mode_lbl}" + (f"<br>{beats_str}" if beats_str else "")).replace("|", "｜")

                cuts = f"入：{sh.get('cut_in') or '-'}<br>出：{sh.get('cut_out') or '-'}"
                empty_desc = (
                    f"口播覆盖（承接镜{tm.get('covered_by_shot_code') or '上镜'}，0.0秒）"
                    if tm.get("voiceover_covered")
                    else f"独立空镜 {tm['independent_empty_sec']:.1f} 秒"
                )
                extra_desc = f"<br>动作/停顿 {tm['extra_action_sec']:.1f} 秒" if tm["extra_action_sec_raw"] > 0 else ""
                sched_desc = (
                    f"**实测音频 {tm['measured_audio_sec']:.1f} 秒**" + ("（⚠️待复核）" if sh.get("audio_review_needed") else "")
                    if tm.get("has_measured_audio")
                    else f"约 {tm['effective_duration_sec']:.1f} 秒（估算）"
                )
                dur = f"口播 {tm['spoken_char_count']} 字 / 预计 {tm['voiceover_sec']:.1f} 秒<br>{empty_desc}{extra_desc}<br>排镜：{sched_desc}"
                ref_cell = (sh.get("reference_usage") or "待确认（按本轮素材指定身份/场景/机位/道具参考与音色；多余人/肩背裁掉或更换）").replace("\n", " ").replace("|", "｜")
                subj = (sh.get("subject_action") or "").replace("\n", " ").replace("|", "｜")
                move = (sh.get("camera_move") or "").replace("\n", " ").replace("|", "｜")
                lighting = (sh.get("lighting") or "-").replace("\n", " ").replace("|", "｜")
                focus_depth = (sh.get("focus_depth") or "-").replace("\n", " ").replace("|", "｜")
                lines.append(
                    f"| {idx} | {sh.get('shot_code','')} | {origin_badge} | {subj} | {cam_spec} | {move} | {lighting} | {focus_depth} | {comp_cell} | {entry_cell} | {dialogue} | {cuts} | {dur} | {ref_cell} |"
                )
            lines.append("")
            meas_part = f" ｜ 实测音频 {summary['measured_audio_sec']:.1f} 秒（{summary['measured_shot_count']} 镜）" if summary["measured_shot_count"] > 0 else ""
            lines.append(
                f"- **段落时长汇总**：口播字数 {summary['spoken_char_count']} 字 ｜ 预计口播 {summary['voiceover_sec']:.1f} 秒 ｜ 独立空镜 {summary['empty_shot_sec']:.1f} 秒（{summary['empty_shot_count']} 镜，口播覆盖 {summary['covered_empty_shot_count']} 镜） ｜ 额外动作/停顿 {summary['extra_action_sec']:.1f} 秒{meas_part} ｜ **段落总时长：{summary['total_duration_sec']:.1f} 秒**"
            )
            lines.append("")
    return "\n".join(lines)
