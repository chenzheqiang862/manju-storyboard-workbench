import re
import time
import uuid
from typing import Any


FRAMING_RULES_PROMPT_BLOCK = (
    "【景别与切点总纲】每一镜的景别建议必须回答三个问题：1）拍谁或拍哪里；2）观众要看清什么；3）在哪一刻切。\n"
    "请先通读本段原文、已有镜头构图及前后镜头上下文，判断这一拍的叙事重点，再严格按以下五条规则决定取景范围与切点：\n"
    "1. 要看清走位、距离、方向和动作结果时，用【全景】或【中远景】；走、跑、跳优先交代完整动作；"
    "只有当脚踩空、手松脱等局部变化必须让观众看清时，才建议切到该部位特写；若拍摄意图是表现人物被独自留下并兼顾门口合门，"
    "应留在房内给【中远景】同时看见留下的角色与合上的木门。\n"
    "2. 要同时看清动作和人物反应时，用【中景】或【中近景】。例如随手拿手机、闻到异味、抬头看人，"
    "都可以让动作和表情在同一镜内完成，不必盲目切特写。\n"
    "3. 一句话或新线索让人物的情绪或判断发生变化时，考虑给说话人或听者【近景】，重点是谁在这一刻发生了变化。\n"
    "4. 【特写】必须明确指出具体可见的变化（例如来电人的名字亮起、翻页的手从动到停、关门时门缝逐渐合拢）。"
    "普通拿东西（如随手拿手机）与关键线索出现（如屏幕亮起关键来电）应采用不同景别。\n"
    "5. 已有画面能交代动作和结果时，优先建议【留原镜】（retention_mode='留原镜'）；只有需要把观众注意力转向新信息时，"
    "才建议【换景别】或【新增一镜】。每条补镜必须有原文真实存在的 source_quote，且指定有效插入镜号。\n"
    "6. 声画与构图规则：听者反应或手部局部特写可覆盖在前镜延续的对白上（voiceover_covered=true），原对白只计算一次时长；"
    "只拍手部或局部时，in_frame_characters 只写明该可见局部，并将画外说话人列入 off_frame_characters，画外对白 mouth_visible=false。"
)


def _short_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _split_sentences_preserve_quotes(text: str) -> list[str]:
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    sentences: list[str] = []
    buf: list[str] = []
    qdepth = 0
    open_q = set("“「『")
    close_q = set("”」』")
    end_p = set("。！？")
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in open_q:
            qdepth += 1
            buf.append(ch)
        elif ch in close_q:
            qdepth = max(0, qdepth - 1)
            buf.append(ch)
            if len(buf) >= 2 and buf[-2] in end_p and qdepth == 0:
                s = "".join(buf).strip()
                if s:
                    sentences.append(s)
                buf = []
        elif ch == "\n":
            qdepth = 0
            s = "".join(buf).strip()
            if s:
                sentences.append(s)
            buf = []
        elif ch in end_p and qdepth == 0:
            buf.append(ch)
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


def _extract_primary_actor(text: str, known_names: list[str] | None = None) -> str:
    verb_pat = r"(?:翻页|苦着脸|局促|坐|站|走|跑|跳|拿|抓|看|盯|垂眼|抬眼|神情|神色|脸色|眼神|笑容|瞳孔|呆住|愣住|转身|合上|停|顿|踩空|松脱|闻到|开口|说道|说|问)"
    # Prefer a known name directly preceding the focal action/reaction verb
    for name in sorted((known_names or []), key=len, reverse=True):
        if name and re.search(re.escape(name) + r"[^，。；\n]{0,8}" + verb_pat, text):
            return name
    m = re.search(r"([A-Za-z0-9\u4e00-\u9fff]{1,4}?)" + verb_pat, text)
    if m:
        cand = m.group(1).strip()
        if cand and cand not in {"随后", "突然", "此时", "只见", "画面", "镜头", "走廊", "门外", "声音", "看到", "听到"}:
            return cand
    for name in (known_names or []):
        if name and name in text:
            return name
    return ""


def _collect_known_names(segment: dict) -> list[str]:
    names: list[str] = []
    for sh in (segment.get("shots") or []):
        for cand in (
            sh.get("start_subject"),
            sh.get("end_subject"),
            sh.get("dialogue_speaker"),
        ):
            for part in re.split(r"[/／、，,\s]+", str(cand or "")):
                p = part.strip()
                if p and p not in names and len(p) <= 4:
                    names.append(p)
        for c in (sh.get("in_frame_characters") or []) + (sh.get("off_frame_characters") or []):
            p = str(c.get("name") or "").strip()
            if p and p not in names and len(p) <= 4:
                names.append(p)
    for dl in (segment.get("dialogue_lines") or []):
        p = str(dl.get("speaker") or "").strip()
        if p and p not in names and len(p) <= 4:
            names.append(p)
    src = str(segment.get("source_text") or "")
    for common in ("店主", "客人", "管家", "掌柜"):
        if common in src and common not in names:
            names.append(common)
    return names


def classify_framing_decision(
    text: str,
    *,
    director_hint: str = "",
    action_notes: str = "",
    shot: dict | None = None,
    prev_shot: dict | None = None,
    known_names: list[str] | None = None,
) -> dict[str, Any]:
    """Answer the 3 core questions + 5 shot-size rules for a sentence or shot."""
    shot = shot or {}
    combined_hint = f"{director_hint} {action_notes}".strip()
    primary_subj = str(shot.get("subject_action") or "").strip()
    primary_focus = primary_subj or str(text or "").strip() or str(shot.get("source_quote") or "").strip()
    raw = " ".join(filter(None, [text, shot.get("source_quote"), primary_subj, combined_hint])).strip()
    local_text = " ".join(filter(None, [primary_focus, combined_hint if not primary_focus else ""])).strip()
    # Keep full text around for isolation/door cue detection alongside director_hint
    full_cue_text = " ".join(filter(None, [text, shot.get("source_quote"), primary_subj])).strip()
    actor = _extract_primary_actor(full_cue_text, known_names) or str(shot.get("start_subject") or shot.get("dialogue_speaker") or "").strip()

    def _find_other_speaker() -> str:
        if prev_shot and (prev_shot.get("dialogue_speaker") or "").strip():
            sp = str(prev_shot["dialogue_speaker"]).strip()
            if sp and sp != actor:
                return sp
        for n in (known_names or []):
            if n and n != actor:
                return n
        return "原说话人"

    # Rule 1a: Isolation / leaving behind when closing door
    has_door_exit = any(k in local_text for k in ("出门", "合门", "带上", "木门", "关门"))
    wants_isolated_inside = any(
        k in f"{local_text} {combined_hint}"
        for k in ("独自留下", "独自留在", "留在房内", "留在屋里", "被留", "孤立", "屋里只剩")
    )
    if has_door_exit and wants_isolated_inside:
        stay_name = next((n for n in (known_names or []) if n in f"{local_text} {combined_hint}" and n != "管家"), "") or "留在屋内的人"
        exit_name = "管家" if "管家" in f"{local_text} {known_names or []}" else (actor if actor != stay_name else "离开者")
        return {
            "shot_size": "中远景",
            "angle": "平视",
            "camera_position": "客房内侧后退中远景机位（同时囊括留座人物与门口木门）",
            "camera_move": "机位留在房内固定中远景，拍出前景/中景坐姿人物与远处出门合门全过程，门合实后停半拍。",
            "shoot_target": f"留在房内的{stay_name}与门口合上木门的{exit_name}",
            "visual_subject": f"留在房内拍{stay_name}坐在屋内，同时看见{exit_name}转身出门并合上厚重木门，门合实后{stay_name}被独自留在空旷室内。",
            "audience_gain": f"同时看清室内距离与合门结果，让观众一眼感受到门合拢后{stay_name}被独自留在房内的孤立与压迫。",
            "cut_in": f"{exit_name}起身走向门口时切入（或由起身中景自然拉开转入房内中远景）",
            "cut_out": f"厚重木门彻底合拢、室内只剩{stay_name}独自停留半拍后切出",
            "retention_mode": "换景别" if shot.get("shot_size") not in ("中远景", "全景") else "留原镜",
            "visible_change": "",
            "reason": "需要看清人与门之间的空间距离、走位方向及合门后的独留结果，故留在房内采用中远景而非仅拍门板特写。",
            "category": "环境",
            "is_empty_shot": False,
            "voiceover_covered": False,
            "extra_action_sec": 2.0,
            "start_subject": stay_name,
            "in_frame_characters": [
                {"name": stay_name, "stance": "独坐房内椅上", "screen_pos": "画面一侧中景位", "visible_range": "全身或大半身清晰坐姿"},
                {"name": exit_name, "stance": "步行至门边跨出门槛", "screen_pos": "另一侧远端门口", "visible_range": "背影或侧面跨门离开至合门消失"},
            ],
            "off_frame_characters": [],
            "foreground_status": "none",
            "eyelines": [{"character": stay_name, "target": "望向合上的木门方向", "screen_direction": "朝向门口一侧"}],
        }

    # Rule 4a: Fingertip pause / page-turning micro-action
    if any(k in local_text for k in ("指尖", "翻页", "微微一顿", "停在页边")):
        hand_owner = actor or ("管家" if "管家" in str(known_names or []) else "翻页者")
        off_sp = _find_other_speaker()
        prev_txt = str((prev_shot or {}).get("dialogue_text") or (prev_shot or {}).get("source_quote") or "")
        trigger_phrase = "「这就是最后的报价」" if "报价" in (prev_txt + raw) else "前一句关键报价/话音落点"
        return {
            "shot_size": "特写",
            "angle": "俯视",
            "camera_position": f"贴近{hand_owner}膝前/桌面薄册轴线的特写机位",
            "camera_move": "固定特写聚焦薄册页边与指尖，从纸页翻动顺势凝住停顿。",
            "shoot_target": f"{hand_owner}翻页的手部与指尖（画内只露指定手部）",
            "visual_subject": f"{hand_owner}翻页的手与指尖特写：纸页掀起一半，指尖从移动骤然按住页边停顿，其余身体不入画。",
            "audience_gain": f"看清指尖从动到停的具体可见变化，提前感知{hand_owner}听到关键信息后的警觉停顿。",
            "cut_in": f"{off_sp}说完{trigger_phrase}的一刻切入",
            "cut_out": f"指尖停顿半拍后切回（可由{off_sp}下一句在画外接上）",
            "retention_mode": "新增一镜",
            "visible_change": "指尖从翻动纸页变为按住页边骤然停住",
            "reason": "翻页指尖的微小停顿属于关键潜台词线索，特写必须交代指尖从动到停的可见变化；可覆盖在前镜尾音或下句画外对白上，不重复计口播时长。",
            "category": "小动作",
            "is_empty_shot": True,
            "voiceover_covered": bool(prev_shot and (prev_shot.get("dialogue_text") or "").strip()),
            "extra_action_sec": 0.0 if (prev_shot and (prev_shot.get("dialogue_text") or "").strip()) else 1.0,
            "start_subject": hand_owner,
            "in_frame_characters": [
                {"name": hand_owner, "stance": "坐于桌侧翻看薄册", "screen_pos": "画面中下方", "visible_range": "只露翻页手部与指尖，其余身体不在画内"},
            ],
            "off_frame_characters": (
                [{"name": off_sp, "role_in_shot": "在画外延续刚才尾音或接续下一句对白，全程不可见"}]
                if off_sp and off_sp != hand_owner
                else []
            ),
            "foreground_status": "none",
            "sound_type": "画外延续" if (prev_shot and (prev_shot.get("dialogue_text") or "").strip()) else "同期声/无对白",
            "audio_bridge": f"承接前镜{trigger_phrase}尾音画外延续，或由{off_sp}下一句画外接上",
        }

    # Rule 3: Emotional / judgment shift after seeing clue or hearing crucial line -> 近景
    # (Check before screen-clue close-up so "看到来电后神情变化" routes to person 近景!)
    if any(k in local_text for k in ("神情变化", "神情一", "神色", "脸色一", "脸色变", "眼神一", "眼神变化", "笑容凝固", "瞳孔", "呆住", "愣住", "变了脸色", "看到来电后", "看见来电后", "看完来电", "判断改变", "心里一沉")):
        who = actor or "反应人物"
        return {
            "shot_size": "近景",
            "angle": "平视",
            "camera_position": f"{who}面部正面偏侧近景机位，保留呼吸与微表情空间",
            "camera_move": "固定近景稳住面部微表情（眼神收紧、嘴角压平），不靠多余推拉抢戏。",
            "shoot_target": f"发生神情或判断变化的{who}面部",
            "visual_subject": f"{who}近景：看到/听到关键信息的一刻眼神骤停、呼吸一沉，面部神情与心理判断明显转变。",
            "audience_gain": f"聚焦这一刻真正发生情绪与判断变化的人（{who}），让观众看清微表情转向。",
            "cut_in": "看清来电/听到那句转折台词后的半拍瞬间切入",
            "cut_out": f"{who}神情定格、作出新判断或开口前切出",
            "retention_mode": "换景别" if shot.get("shot_size") not in ("近景",) else "留原镜",
            "visible_change": "",
            "reason": "关键信息或一句话让人物情绪与判断发生转折，应给变化发生者近景以聚焦真实微表情。",
            "category": "沉默反应",
            "is_empty_shot": False,
            "voiceover_covered": False,
            "extra_action_sec": 1.5,
            "start_subject": who,
            "in_frame_characters": [{"name": who, "stance": "面对触发线索方向", "screen_pos": "画面重心", "visible_range": "胸部以上及面部表情清晰入画"}] if actor else [],
            "off_frame_characters": [],
            "foreground_status": "none",
        }

    # Rule 4b: Key caller / phone screen information change
    if any(k in local_text for k in ("来电", "屏幕亮", "来电显示", "来电人", "备注名", "关键线索", "短信", "屏幕出现")):
        return {
            "shot_size": "特写",
            "angle": "俯视",
            "camera_position": "贴近手机屏幕的微俯特写机位",
            "camera_move": "固定特写聚焦屏幕中央显示区域，保持文字与来电人名字清晰可读。",
            "shoot_target": "手机屏幕与握持手指",
            "visual_subject": "手机屏幕特写：原本暗着或锁屏的界面亮起，清晰显示来电人的名字与来电提示跳动。",
            "audience_gain": "让观众一眼看清屏幕出现的关键来电人名字变化，明确下一秒冲突的直接触发源。",
            "cut_in": "手机响起/震动、屏幕亮起显现来电人名字的一刻切入",
            "cut_out": "观众读清来电人名字（约1秒）后，紧接人物神情变化近景",
            "retention_mode": "新增一镜" if shot.get("shot_size") not in ("特写", "大特写") else "留原镜",
            "visible_change": "屏幕由暗/待机转为亮起并清晰显现来电人的名字",
            "reason": "关键线索（来电人名字）需要观众准确读出，必须给特写并写明屏幕从暗到亮显出名字的具体可见变化。",
            "category": "道具",
            "is_empty_shot": True,
            "voiceover_covered": False,
            "extra_action_sec": 0.0,
            "start_subject": "手机屏幕",
            "in_frame_characters": (
                [{"name": actor, "stance": "握持手机", "screen_pos": "画面边缘", "visible_range": "只露握持手机的手指边缘，画面主体为手机屏幕"}]
                if actor
                else []
            ),
            "off_frame_characters": [],
            "foreground_status": "none",
        }

    # Rule 2a: Everyday grab / pick up phone (action + reaction together in 中景/中近景)
    if any(k in local_text for k in ("随手拿", "拿起手机", "摸出手机", "拿手机", "闻到异味", "抬头看")):
        who = actor or "人物"
        rec_size = "中近景" if any(k in local_text for k in ("闻到", "抬头看")) else "中景"
        return {
            "shot_size": rec_size,
            "angle": "平视",
            "camera_position": f"{who}斜前方中景/中近景同轴机位，同时囊括手部动作与面部神态",
            "camera_move": "固定机位保持同一画框，手部动作与面部反应在同一镜内自然连贯完成。",
            "shoot_target": f"{who}上半身动作与表情",
            "visual_subject": f"{who}{rec_size}：在同一镜内完成拿取/反应动作与面部神情，自然日常、不打断表演连贯性。",
            "audience_gain": f"同时看清{who}的动作和即时反应，区分普通动作与需要切特写的关键线索。",
            "cut_in": "动作起势瞬间切入（已有合适中景/中近景时可留原镜不另切）",
            "cut_out": "动作完成并带出神情后切出",
            "retention_mode": "留原镜" if shot.get("shot_size") in ("中景", "中近景") else "换景别",
            "visible_change": "",
            "reason": "普通拿东西、闻异味或抬头看人需同时看清动作与表情反应，用中景/中近景同镜交代，已有画面能承接时建议留原镜。",
            "category": "小动作",
            "is_empty_shot": False,
            "voiceover_covered": False,
            "extra_action_sec": 1.5,
            "start_subject": who,
            "in_frame_characters": [{"name": who, "stance": "正常坐姿或站姿", "screen_pos": "画面中心偏一侧", "visible_range": "上半身至手部动作清晰在画内"}] if actor else [],
            "off_frame_characters": [],
            "foreground_status": "none",
        }

    # Rule 4c: Door crack closing / hand slipping / foot missing step -> local 特写
    if any(k in local_text for k in ("脚踩空", "手松脱", "门缝", "合拢", "扣动", "抖落")):
        part = "脚部踩空动作" if "踩空" in local_text else ("手部松脱动作" if "松脱" in local_text else "合拢中的门缝细节")
        vis = (
            "门缝由宽收窄直至木门彻底合拢扣严"
            if any(k in local_text for k in ("门缝", "合拢"))
            else ("脚底踏出踩空打滑的瞬间位移" if "踩空" in local_text else "手指由紧握改为骤然松脱张开")
        )
        return {
            "shot_size": "特写",
            "angle": "俯视" if "脚" in local_text or "手" in local_text else "侧面",
            "camera_position": f"贴近{part}的局部特写机位",
            "camera_move": "固定或微跟局部变化，明确拍清起始与落定状态。",
            "shoot_target": part,
            "visual_subject": f"{part}特写：{vis}。",
            "audience_gain": f"看清仅靠全景难以辨认的{part}局部变化（{vis}），明确动作后果。",
            "cut_in": f"{part}开始失衡/动作触发前一瞬切入",
            "cut_out": f"{vis}完全落定后切出",
            "retention_mode": "新增一镜",
            "visible_change": vis,
            "reason": "走跑跳中的关键局部险情或状态切换需单独给特写，并指出具体可见变化。",
            "category": "小动作",
            "is_empty_shot": True if "门缝" in local_text else False,
            "voiceover_covered": False,
            "extra_action_sec": 0.0 if "门缝" in local_text else 1.2,
            "start_subject": actor or part,
            "in_frame_characters": [],
            "off_frame_characters": [],
            "foreground_status": "none",
        }

    # Rule 1b: Walk / run / jump / spatial distance / movement outcome -> 全景 or 中远景
    if any(k in local_text for k in ("走", "跑", "跳", "跨过", "穿过", "追", "冲出", "迈步", "退后", "进门", "走出", "对峙", "走廊", "距离")):
        who = actor or "画面人物"
        rec_size = "中远景" if any(k in local_text for k in ("走廊", "距离", "出门", "转身", "跨过")) else "全景"
        return {
            "shot_size": rec_size,
            "angle": "平视",
            "camera_position": "空间纵深调度机位，带出起点、移动路径与终点位置",
            "camera_move": "全景/中远景稳步跟移或固定留出足够通道，不随意切断肢体走位。",
            "shoot_target": f"{who}在空间内的完整走位、距离与动作结果",
            "visual_subject": f"{rec_size}交代{who}完整的位移路径、空间距离与动作结果。",
            "audience_gain": "让观众一次看清人物移动方向、彼此距离以及该动作造成的空间结果。",
            "cut_in": "人物迈步/起势动作开始前0.2秒切入",
            "cut_out": "走位到达落点或动作结果完成后切出",
            "retention_mode": "换景别" if shot.get("shot_size") not in ("全景", "中远景", "远景") else "留原镜",
            "visible_change": "",
            "reason": "走、跑、跳与空间距离关系优先用全景或中远景交代完整动作过程与结果。",
            "category": "环境",
            "is_empty_shot": False,
            "voiceover_covered": False,
            "extra_action_sec": 1.8,
            "start_subject": who,
            "in_frame_characters": [{"name": who, "stance": "移动/走位中", "screen_pos": "空间纵深通道", "visible_range": "全身清晰可见"}] if actor else [],
            "off_frame_characters": [],
            "foreground_status": "none",
        }

    # Rule 3b: Dialogue turning point vs normal dialogue
    dlg = str(shot.get("dialogue_text") or text or "")
    has_dlg = bool((shot.get("dialogue_text") or "").strip())
    is_emotional_turn = any(
        k in (dlg + local_text)
        for k in ("报价", "叫什么", "别急", "放我回去", "其实", "真相", "根本不是", "你猜", "瞒", "顿", "沉声", "冷笑", "一凛")
    )
    if has_dlg:
        who = str(shot.get("dialogue_speaker") or actor or "说话人").strip()
        rec_size = "近景" if is_emotional_turn else "中近景"
        return {
            "shot_size": rec_size,
            "angle": shot.get("angle") or "平视",
            "camera_position": shot.get("camera_position") or f"{who}同轴机位",
            "camera_move": shot.get("camera_move") or "固定机位保持人物神态与手势稳落画框",
            "shoot_target": f"{who}（{'关键表态/转折反应' if is_emotional_turn else '对白动作与神态同框'}）",
            "visual_subject": shot.get("subject_action") or f"{who}说出对白并带出当下神态动作。",
            "audience_gain": (
                f"在关键话语节点给{who}近景，突出语气、眼神与判断的微妙变化。"
                if is_emotional_turn
                else f"在{rec_size}中同时看清{who}说话神态与伴随小动作，保持画面自然。"
            ),
            "cut_in": shot.get("cut_in") or "开口前一拍微动作起切入",
            "cut_out": shot.get("cut_out") or "整句对白落音或关键反应触发点切出",
            "retention_mode": "留原镜" if (shot.get("shot_size") in (rec_size, "中景", "近景") and not is_emotional_turn) else ("换景别" if shot.get("shot_size") != rec_size else "留原镜"),
            "visible_change": "",
            "reason": (
                "该句信息引发人物情绪或判断明显转折，用近景抓住变化所在者。"
                if is_emotional_turn
                else "常规对白与日常小动作在同一中景/中近景内完整成立，已有画面足够时无需多余切镜。"
            ),
            "category": "沉默反应" if is_emotional_turn else "小动作",
            "is_empty_shot": False,
            "voiceover_covered": False,
            "extra_action_sec": float(shot.get("extra_action_sec") or 0.0),
            "start_subject": who,
            "in_frame_characters": [],
            "off_frame_characters": [],
            "foreground_status": "unconfirmed",
        }

    # Default prop/ambient fallback
    cur_sz = str(shot.get("shot_size") or "中景")
    return {
        "shot_size": cur_sz,
        "angle": shot.get("angle") or "平视",
        "camera_position": shot.get("camera_position") or "主空间轴线机位",
        "camera_move": shot.get("camera_move") or "固定机位保持动作完整",
        "shoot_target": actor or "场景与核心道具",
        "visual_subject": shot.get("subject_action") or local_text,
        "audience_gain": "交代当前动作、道具或环境状态，承接前后节奏。",
        "cut_in": shot.get("cut_in") or "承接上一镜节奏切入",
        "cut_out": shot.get("cut_out") or "状态确立后切出",
        "retention_mode": "留原镜",
        "visible_change": "",
        "reason": "已有画面可完整交代当前动作与结果，建议保留原镜并微调切点。",
        "category": "环境",
        "is_empty_shot": bool(shot.get("is_empty_shot", cur_sz == "空镜")),
        "voiceover_covered": bool(shot.get("voiceover_covered")),
        "extra_action_sec": float(shot.get("extra_action_sec") or 0.0),
        "start_subject": actor,
        "in_frame_characters": [],
        "off_frame_characters": [],
        "foreground_status": "unconfirmed",
    }


def _find_best_anchor_shot(sent: str, shots: list[dict]) -> tuple[str, int]:
    """Find best matching or preceding shot_code in segment."""
    if not shots:
        return "开头", -1
    for idx, sh in enumerate(shots):
        sq = str(sh.get("source_quote") or "")
        sa = str(sh.get("subject_action") or "")
        dt = str(sh.get("dialogue_text") or "")
        for key in ("报价", "来电", "木门", "出门", "手机", "脚踩空", "手松脱", "门缝", "翻页", "挂钟", "热茶"):
            if key in sent and (key in sq or key in sa or key in dt):
                return str(sh.get("shot_code") or "01"), idx
        if sq and (sq[:8] in sent or sent[:8] in sq):
            return str(sh.get("shot_code") or "01"), idx
    return str(shots[0].get("shot_code") or "01"), 0


def build_offline_supplements(
    segment: dict,
    prev_context: str = "",
    next_context: str = "",
    director_hint: str = "",
) -> list[dict]:
    """Offline context-aware supplement analyzer answering the 3 questions & 5 shot-size rules."""
    source_text = str(segment.get("source_text") or "")
    shots = list(segment.get("shots") or [])
    known_names = _collect_known_names(segment)
    action_notes = str(segment.get("action_notes") or "")
    sentences = _split_sentences_preserve_quotes(source_text)
    suggestions: list[dict] = []
    seen_quotes: set[str] = set()

    # Check if director_hint introduces a specific shooting intent matching an existing sentence (e.g. 留在屋内的人被独自留下 + 出门合门)
    if director_hint:
        hint_decision_targets = []
        for sent in sentences:
            if any(k in sent for k in ("出门", "合门", "带上", "木门")) and any(
                k in director_hint for k in ("独自留下", "留在房内", "留在屋里", "空间", "距离")
            ):
                hint_decision_targets.append(sent)
            elif any(k in sent for k in ("指尖", "翻页", "来电", "脚踩空", "手松脱", "门缝", "神情", "手机")) and any(
                k in director_hint for k in ("指尖", "翻页", "来电", "神情", "手机", "特写", "近景", "踩空", "松脱", "门缝")
            ):
                hint_decision_targets.append(sent)
        for sent in hint_decision_targets:
            anchor_code, anchor_idx = _find_best_anchor_shot(sent, shots)
            prev_sh = shots[anchor_idx - 1] if anchor_idx > 0 else (shots[anchor_idx] if anchor_idx >= 0 else None)
            dec = classify_framing_decision(
                sent,
                director_hint=director_hint,
                action_notes=action_notes,
                shot=shots[anchor_idx] if anchor_idx >= 0 else None,
                prev_shot=prev_sh,
                known_names=known_names,
            )
            seen_quotes.add(sent)
            suggestions.append({
                "id": _short_id("sup"),
                "category": dec["category"],
                "source_quote": sent,
                "insert_after_shot_code": anchor_code,
                "insert_position_label": f"衔接镜 {anchor_code} 之后（或调优该镜构图）",
                "shoot_target": dec["shoot_target"],
                "retention_mode": dec["retention_mode"],
                "visible_change": dec["visible_change"],
                "visual_subject": dec["visual_subject"],
                "shot_size": dec["shot_size"],
                "camera_position": dec["camera_position"],
                "angle": dec["angle"],
                "camera_move": dec["camera_move"],
                "sound_type": dec.get("sound_type") or "同期声/无对白",
                "audio_bridge": dec.get("audio_bridge") or "",
                "cut_in": dec["cut_in"],
                "cut_out": dec["cut_out"],
                "is_empty_shot": dec["is_empty_shot"],
                "voiceover_covered": dec["voiceover_covered"],
                "empty_shot_sec": 1.0,
                "extra_action_sec": dec["extra_action_sec"],
                "estimated_duration_sec": (
                    0.0
                    if (dec["is_empty_shot"] and dec["voiceover_covered"])
                    else (dec["extra_action_sec"] if dec["extra_action_sec"] > 0 else 1.0)
                ),
                "start_subject": dec["start_subject"],
                "in_frame_characters": dec["in_frame_characters"],
                "off_frame_characters": dec["off_frame_characters"],
                "foreground_status": dec["foreground_status"],
                "eyelines": dec.get("eyelines") or [],
                "audience_gain": dec["audience_gain"],
                "reason": dec["reason"],
                "status": "pending",
                "is_director_suggestion": True,
            })

    # Scan source_text sentences for unfilmed cues or important framing opportunities
    for s_idx, sent in enumerate(sentences):
        if sent in seen_quotes:
            continue
        has_quote_dialogue = bool(re.search(r"[：:]\s*[“\"「『][^”\"」』]+[”\"」』]", sent))
        has_special_cue = any(
            k in sent
            for k in (
                "指尖", "翻页", "一顿", "挂钟", "热茶", "冷汗", "喉结", "手机", "来电",
                "神情", "脸色", "脚踩空", "手松脱", "门缝", "闻到", "抬头看", "跑", "跳", "走廊", "木门", "出门",
            )
        )
        if has_quote_dialogue and not any(k in sent for k in ("指尖", "来电", "手机", "神情", "挂钟", "踩空", "松脱")):
            continue
        if not has_special_cue:
            continue

        # Check if this exact detail is already explicitly covered by a matching-size dedicated shot
        already_filmed = False
        for sh in shots:
            sq = str(sh.get("source_quote") or "")
            sa = str(sh.get("subject_action") or "")
            if sent[:10] and (sent[:10] in sq or sent in sq) and not sh.get("dialogue_text"):
                # Already a non-dialogue shot for this sentence; only suggest if director_hint or size mismatch demands change
                dec_check = classify_framing_decision(sent, director_hint=director_hint, action_notes=action_notes, known_names=known_names)
                if sh.get("shot_size") == dec_check["shot_size"]:
                    already_filmed = True
                break
        if already_filmed:
            continue

        # Find best preceding shot (for voiceover-covered hand/listener inserts, prefer the speaking shot right before this sentence!)
        anchor_code = shots[0]["shot_code"] if shots else "开头"
        anchor_shot = shots[0] if shots else None
        if s_idx > 0:
            prev_sent = sentences[s_idx - 1]
            for sh in shots:
                sq = str(sh.get("source_quote") or "")
                dt = str(sh.get("dialogue_text") or "")
                if (dt and dt[:6] in prev_sent) or (sq and (sq[:8] in prev_sent or prev_sent[:8] in sq)):
                    anchor_code = str(sh.get("shot_code") or anchor_code)
                    anchor_shot = sh
                    break
        if not anchor_shot or anchor_code == (shots[0]["shot_code"] if shots else "开头"):
            found_code, found_idx = _find_best_anchor_shot(sent, shots)
            anchor_code = found_code
            anchor_shot = shots[found_idx] if found_idx >= 0 else None

        dec = classify_framing_decision(
            sent,
            director_hint=director_hint,
            action_notes=action_notes,
            shot=None,
            prev_shot=anchor_shot,
            known_names=known_names,
        )
        dur = 0.0 if (dec["is_empty_shot"] and dec["voiceover_covered"]) else (
            dec["extra_action_sec"] if dec["extra_action_sec"] > 0 else 1.0
        )
        suggestions.append({
            "id": _short_id("sup"),
            "category": dec["category"],
            "source_quote": sent,
            "insert_after_shot_code": anchor_code,
            "insert_position_label": "建议插在开头" if anchor_code == "开头" else f"插在 {anchor_code} 镜之后",
            "shoot_target": dec["shoot_target"],
            "retention_mode": dec["retention_mode"],
            "visible_change": dec["visible_change"],
            "visual_subject": dec["visual_subject"],
            "shot_size": dec["shot_size"],
            "camera_position": dec["camera_position"],
            "angle": dec["angle"],
            "camera_move": dec["camera_move"],
            "sound_type": dec.get("sound_type") or "同期声/无对白",
            "audio_bridge": dec.get("audio_bridge") or "",
            "cut_in": dec["cut_in"],
            "cut_out": dec["cut_out"],
            "is_empty_shot": dec["is_empty_shot"],
            "voiceover_covered": dec["voiceover_covered"],
            "empty_shot_sec": 1.0,
            "extra_action_sec": dec["extra_action_sec"],
            "estimated_duration_sec": dur,
            "start_subject": dec["start_subject"],
            "in_frame_characters": dec["in_frame_characters"],
            "off_frame_characters": dec["off_frame_characters"],
            "foreground_status": dec["foreground_status"],
            "eyelines": dec.get("eyelines") or [],
            "audience_gain": dec["audience_gain"],
            "reason": dec["reason"],
            "status": "pending",
            "is_director_suggestion": True,
        })
        if len(suggestions) >= 6:
            break
    return suggestions


def build_offline_dual_plans(
    segment: dict,
    prev_context: str = "",
    next_context: str = "",
    director_hint: str = "",
    enforce_locks_fn=None,
    copy_kept_fn=None,
    shot_dialogue_items_fn=None,
) -> dict:
    """Context-aware offline dual-scheme generator answering the 3 framing questions & 5 rules."""
    current_shots = list(segment.get("shots") or [])
    known_names = _collect_known_names(segment)
    action_notes = str(segment.get("action_notes") or "")
    source_text = str(segment.get("source_text") or "")
    total = len(current_shots)

    shots_a: list[dict] = []
    shots_b: list[dict] = []

    for idx, sh in enumerate(current_shots):
        prev_sh = current_shots[idx - 1] if idx > 0 else None
        has_dialogue = bool((sh.get("dialogue_text") or "").strip())
        has_next_shot = (idx + 1) < total
        cur_items = shot_dialogue_items_fn(sh) if shot_dialogue_items_fn else list(sh.get("dialogue_items") or [])
        dec = classify_framing_decision(
            sh.get("source_quote") or sh.get("subject_action") or sh.get("dialogue_text") or "",
            director_hint=director_hint,
            action_notes=action_notes,
            shot=sh,
            prev_shot=prev_sh,
            known_names=known_names,
        )

        # --- Scheme A: 精准取景 + 优先留原镜与动作表情同框线 ---
        base_a = copy_kept_fn(sh) if copy_kept_fn else dict(sh)
        base_a["source_origin"] = sh.get("source_origin") or "plan_adopted"
        if not sh.get("locked"):
            base_a["shot_size"] = dec["shot_size"]
            base_a["angle"] = dec["angle"] if not sh.get("angle") or dec["retention_mode"] != "留原镜" else sh.get("angle")
            base_a["camera_position"] = dec["camera_position"] if dec["retention_mode"] != "留原镜" else (sh.get("camera_position") or dec["camera_position"])
            base_a["camera_move"] = dec["camera_move"]
            base_a["shoot_target"] = dec["shoot_target"]
            base_a["retention_mode"] = dec["retention_mode"]
            base_a["visible_change"] = dec["visible_change"]
            base_a["audience_gain"] = dec["audience_gain"]
            base_a["director_note"] = dec["reason"]
            if dec["retention_mode"] != "留原镜" or not sh.get("subject_action"):
                base_a["subject_action"] = dec["visual_subject"]
            base_a["cut_in"] = dec["cut_in"]
            base_a["cut_out"] = dec["cut_out"]
            if has_dialogue:
                base_a["sound_type"] = sh.get("sound_type") or "画内对白"
                base_a["audio_bridge"] = "本镜说完硬切下一镜" if has_next_shot else "本镜说完句末停顿收束"
            else:
                base_a["sound_type"] = dec.get("sound_type") or sh.get("sound_type") or "同期声/无对白"
                base_a["audio_bridge"] = dec.get("audio_bridge") or "纯同期声/动作落定"
            if dec.get("start_subject") and not base_a.get("start_subject"):
                base_a["start_subject"] = dec["start_subject"]
            if not sh.get("in_frame_characters") and dec.get("in_frame_characters"):
                base_a["in_frame_characters"] = dec["in_frame_characters"]
            if not sh.get("off_frame_characters") and dec.get("off_frame_characters"):
                base_a["off_frame_characters"] = dec["off_frame_characters"]
            if (sh.get("foreground_status") or "unconfirmed") == "unconfirmed" and dec.get("foreground_status") != "unconfirmed":
                base_a["foreground_status"] = dec["foreground_status"]
        shots_a.append(base_a)

        # --- Scheme B: 注意力导流与声画错位抢切线 ---
        base_b = copy_kept_fn(sh) if copy_kept_fn else dict(sh)
        base_b["source_origin"] = sh.get("source_origin") or "plan_adopted"
        if not sh.get("locked"):
            if has_dialogue:
                text = sh["dialogue_text"]
                # Use rule-aligned framing (keep 中远景 for explicit isolation; otherwise contrast OTS / 近景)
                if dec["shot_size"] in ("中远景", "全景"):
                    base_b["shot_size"] = dec["shot_size"]
                    base_b["angle"] = dec["angle"]
                    base_b["camera_position"] = dec["camera_position"]
                    base_b["camera_move"] = dec["camera_move"]
                else:
                    base_b["shot_size"] = "过肩" if idx % 2 == 0 and dec["shot_size"] != "近景" else "近景"
                    base_b["angle"] = "过肩" if base_b["shot_size"] == "过肩" else "侧面"
                    base_b["camera_position"] = "带出对手虚化肩背的前景过肩机位"
                    base_b["camera_move"] = "从虚化前景肩背起机，缓推越过桌面视线，落在说话人半侧眉眼"
                base_b["shoot_target"] = dec["shoot_target"]
                base_b["retention_mode"] = "换景别"
                base_b["visible_change"] = dec["visible_change"]
                base_b["sound_type"] = sh.get("sound_type") or "画内对白"
                if has_next_shot:
                    split_pt = max(2, len(text) * 2 // 3)
                    tail_words = text[split_pt:]
                    next_sh = current_shots[idx + 1]
                    base_b["audio_bridge"] = f"L-cut：末尾“{tail_words}”声音延续入下一镜（镜{next_sh.get('shot_code', '')}）"
                    base_b["cut_in"] = "前镜尾声未落提前切入（声画错位）"
                    base_b["cut_out"] = f"在说到“{tail_words}”前抢切至下一镜"
                    base_b["audience_gain"] = f"用尾音「{tail_words}」做声画错位抢切，提前把注意力转向下一镜的反应或线索变化。"
                    base_b["director_note"] = f"在关键信息「{tail_words}」未落定前切走画面，强化听者/道具端的即时反应。"
                else:
                    # Single-shot or last-shot segment: never claim a nonexistent next reaction shot! (Reg-5)
                    base_b["audio_bridge"] = "无跨镜声延（单镜/末镜收束，句末留白0.5秒）"
                    base_b["cut_in"] = "开场停顿半拍呼吸声入"
                    base_b["cut_out"] = "末字落定后保留0.5秒无声注视再切出"
                    base_b["audience_gain"] = dec["audience_gain"]
                    base_b["director_note"] = f"末镜不硬拆跨镜，靠前景压迫与0.5秒留白交代情绪落点。（{dec['reason']}）"
            else:
                # Non-dialogue shot: keep 中远景 if isolation intent, otherwise crisp 特写/反应切入 with voiceover coverage when preceded by dialogue
                if dec["shot_size"] in ("中远景", "全景"):
                    base_b["shot_size"] = dec["shot_size"]
                    base_b["angle"] = dec["angle"]
                    base_b["camera_position"] = dec["camera_position"]
                    base_b["camera_move"] = dec["camera_move"]
                    base_b["subject_action"] = dec["visual_subject"]
                else:
                    base_b["shot_size"] = dec["shot_size"] if dec["shot_size"] in ("特写", "大特写", "近景") else "特写"
                    base_b["angle"] = dec["angle"]
                    base_b["camera_position"] = dec["camera_position"]
                    base_b["camera_move"] = dec["camera_move"]
                    base_b["subject_action"] = dec["visual_subject"]
                base_b["shoot_target"] = dec["shoot_target"]
                base_b["retention_mode"] = dec["retention_mode"]
                base_b["visible_change"] = dec["visible_change"]
                base_b["audience_gain"] = dec["audience_gain"]
                base_b["director_note"] = dec["reason"]
                prev_had_dialogue = prev_sh is not None and bool((prev_sh.get("dialogue_text") or "").strip())
                if prev_had_dialogue and dec["shot_size"] in ("特写", "大特写", "近景"):
                    base_b["sound_type"] = "画外延续"
                    base_b["voiceover_covered"] = True
                    base_b["covered_by_shot_id"] = prev_sh.get("id") or ""
                    base_b["audio_bridge"] = f"承接上一镜（镜{prev_sh.get('shot_code', '')}）尾音画外延续，叠入本镜可见变化"
                    base_b["cut_in"] = dec["cut_in"] or "前镜关键台词落字瞬间切入"
                    base_b["cut_out"] = dec["cut_out"] or "可见变化落定半拍后切出"
                else:
                    base_b["sound_type"] = dec.get("sound_type") or "同期声/无对白"
                    base_b["audio_bridge"] = dec.get("audio_bridge") or "纯同期声细节（无对白）"
                    base_b["cut_in"] = dec["cut_in"]
                    base_b["cut_out"] = dec["cut_out"]
                if dec.get("start_subject") and not base_b.get("start_subject"):
                    base_b["start_subject"] = dec["start_subject"]
                if not sh.get("in_frame_characters") and dec.get("in_frame_characters"):
                    base_b["in_frame_characters"] = dec["in_frame_characters"]
                if not sh.get("off_frame_characters") and dec.get("off_frame_characters"):
                    base_b["off_frame_characters"] = dec["off_frame_characters"]
                if (sh.get("foreground_status") or "unconfirmed") == "unconfirmed" and dec.get("foreground_status") != "unconfirmed":
                    base_b["foreground_status"] = dec["foreground_status"]
            base_b["dialogue_items"] = cur_items
        shots_b.append(base_b)

    # Check if Scheme B should ALSO propose inserting an unfilmed fingertip/clue cutaway after the matching trigger line (when not yet present in current_shots)
    fingertip_in_src = any(k in source_text for k in ("指尖微微一顿", "翻页的指尖"))
    fingertip_already_shot = any(any(k in (s.get("subject_action") or s.get("source_quote") or "") for k in ("指尖", "翻页")) for s in current_shots)
    if fingertip_in_src and not fingertip_already_shot and total >= 1:
        insert_pos = len(shots_b)
        trigger_sh = None
        for idx, sb in enumerate(shots_b):
            if "报价" in (sb.get("dialogue_text") or sb.get("source_quote") or ""):
                insert_pos = idx + 1
                trigger_sh = sb
                break
        if trigger_sh is None and shots_b:
            trigger_sh = shots_b[0]
            insert_pos = 1
        quote_line = next((ln for ln in _split_sentences_preserve_quotes(source_text) if "指尖" in ln), "翻页时指尖停住。")
        hand_dec = classify_framing_decision(quote_line, director_hint=director_hint, prev_shot=trigger_sh, known_names=known_names)
        trig_code = str(trigger_sh.get("shot_code") or "01")
        shots_b.insert(insert_pos, {
            "id": None,
            "source_shot_id": None,
            "shot_code": f"{trig_code}补",
            "source_origin": "plan_adopted",
            "is_director_suggestion": True,
            "source_quote": quote_line,
            "shoot_target": hand_dec["shoot_target"],
            "retention_mode": "新增一镜",
            "visible_change": hand_dec["visible_change"],
            "subject_action": hand_dec["visual_subject"],
            "shot_size": hand_dec["shot_size"],
            "camera_position": hand_dec["camera_position"],
            "angle": hand_dec["angle"],
            "camera_move": hand_dec["camera_move"],
            "sound_type": "画外延续",
            "dialogue_speaker": "",
            "dialogue_text": "",
            "dialogue_items": [],
            "audio_bridge": hand_dec.get("audio_bridge") or f"承接镜{trig_code}尾音画外延续，下一句可画外接上",
            "cut_in": hand_dec["cut_in"],
            "cut_out": hand_dec["cut_out"],
            "is_empty_shot": True,
            "voiceover_covered": True,
            "covered_by_shot_id": trigger_sh.get("id") or trigger_sh.get("source_shot_id") or "",
            "empty_shot_sec": 1.0,
            "extra_action_sec": 0.0,
            "estimated_duration_sec": 0.0,
            "start_subject": hand_dec["start_subject"],
            "in_frame_characters": hand_dec["in_frame_characters"],
            "off_frame_characters": hand_dec["off_frame_characters"],
            "foreground_status": "none",
            "audience_gain": hand_dec["audience_gain"],
            "director_note": hand_dec["reason"],
            "locked": False,
            "locked_fields": [],
        })

    scheme_a_raw = {
        "scheme_name": "方案A｜动作反应与原镜统筹线（按五条景别规则）",
        "attention_focus": "先定每拍拍谁/拍哪里与观众要看清什么：日常动作与反应同框留中景/中近景，空间关系用中远景/全景，情绪转折用近景。",
        "cut_rationale": "能留在原镜交代动作结果的就不盲目碎切；只有关键线索出现或情绪判断转折时，才在触发一刻精准切镜。",
        "shots": shots_a,
    }
    has_any_next = total > 1 or len(shots_b) > 1
    scheme_b_raw = {
        "scheme_name": "方案B｜细节变化抢切与声画错位线（按五条景别规则）" if has_any_next else "方案B｜过肩压迫与末拍留白线（按五条景别规则）",
        "attention_focus": (
            "以特写指明具体可见变化（如指尖从动到停、来电名字亮起），并用L-cut/口播覆盖把注意力在关键话音时刻抢切到反应端。"
            if has_any_next
            else "当前段落仅有一镜，通过过肩前景与末拍留白强化对峙焦点，不虚构不存在的下一反应镜。"
        ),
        "cut_rationale": (
            "不在句末干等闭嘴再切，而是在触发词落音瞬间切入细节特写或听者近景，前镜/下句台词以画外延续叠加，原对白不重复计时长。"
            if has_any_next
            else "单镜段落保留完整口播与句末0.5秒无声注视留白。"
        ),
        "shots": shots_b,
    }
    if enforce_locks_fn:
        scheme_a = enforce_locks_fn(scheme_a_raw, current_shots, preserve_dialogue=True)
        scheme_b = enforce_locks_fn(scheme_b_raw, current_shots, preserve_dialogue=True)
    else:
        scheme_a = scheme_a_raw
        scheme_b = scheme_b_raw

    return {
        "activeScheme": (segment.get("candidate_plans") or {}).get("activeScheme") or "A",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "modelUsed": "本地景别与切点规则引擎",
        "schemeA": scheme_a,
        "schemeB": scheme_b,
    }
