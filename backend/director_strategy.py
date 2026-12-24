"""Offline narrative-aware directing recommendations; never edits a storyboard."""

import math
import re

from .timing import compute_segment_timing_summary

STAGES = {
    "auto": "自动判断（按集内位置）",
    "opening": "开场",
    "development": "剧情推进",
    "climax": "高潮 / 揭晓",
    "ending": "结尾",
    "transition": "场景转场",
}

SCENES = {
    "auto": ("自动识别", ()),
    "suspense": ("悬念 / 异常", ("奇怪", "异常", "神秘", "不见了", "醒来", "失踪", "线索", "不知", "试探", "悄悄", "mystery", "missing")),
    "world": ("世界观 / 空间", ("废墟", "废土", "城市", "荒原", "宫殿", "星球", "城墙", "世界", "city", "world")),
    "character": ("人物登场 / 塑造", ("登场", "初见", "出场", "定妆", "修理", "整理", "appearance")),
    "spectacle": ("视觉奇观", ("浮空", "巨兽", "巨型", "悬浮", "巨塔", "星舰", "奇观", "大场面", "雪原", "残破军旗", "狂风卷着", "尸横", "战场", "floating", "spectacle")),
    "conflict": ("冲突 / 对峙", ("对峙", "争吵", "质问", "威胁", "愤怒", "审讯", "谈判", "冲突", "死局", "围拢", "包围", "敌军", "步步压", "横挡", "挡在", "confrontation")),
    "dialogue": ("对白 / 日常交流", ("说道", "问道", "回答", "聊天", "商量", "对话", "dialogue", "conversation")),
    "exploration": ("探索 / 潜在危机", ("搜寻", "寻找", "探索", "翻找", "废弃", "空荡", "推开", "货架", "搜查", "search", "explore")),
    "action": ("动作 / 追逐", ("追逐", "打斗", "奔跑", "冲向", "打倒", "躲避", "交手", "逃跑", "刺来", "硬架", "扑上", "横斩", "硬挨", "挥剑", "砸跪", "重击", "双膝", "chase", "fight")),
    "emotion": ("情绪变化", ("哭", "落泪", "沉默", "悲伤", "失望", "哽咽", "颤抖", "释然", "遇难", "倒地", "栽倒", "抱住", "嘶吼", "破音", "失力", "气声", "指尖", "最后一口气", "tear", "emotion")),
    "reveal": ("真相 / 反转", ("真相", "揭晓", "竟然", "原来", "证据", "认出", "身份", "反转", "reveal", "truth")),
    "routine": ("日常 / 行为", ("吃饭", "走路", "休息", "喝茶", "坐下", "日常", "生活", "routine")),
    "transition": ("时空 / 场景衔接", ("次日", "翌日", "与此同时", "到达", "离开", "转场", "后来", "硬切", "黑场", "纯黑", "时间切断", "声桥", "later", "meanwhile")),
    "flashback": ("倒叙 / 时间断层", ("倒叙", "时间切断", "时间断层", "一切开始之前", "多年前", "回到故事开始", "此前", "flashback")),
    "comedy": ("喜剧 / 反差", ("喜剧", "反差", "笑眯眯", "净身", "裤裆", "卧槽", "等会儿", "定格", "comedy")),
}


def _strategy(id_, name, stages, scenes, goal, why, caution, *beats):
    return dict(id=id_, name=name, stages=stages.split(), scenes=scenes.split(),
                goal=goal, why=why, caution=caution,
                beats=[dict(size=size, direction=direction, purpose=purpose, weight=weight)
                       for size, direction, purpose, weight in beats])


STRATEGIES = [
    _strategy("hook_question", "悬念问题型开场", "opening", "suspense reveal exploration",
        "让观众产生一个明确的待解问题。", "先给出原文已有的异常或结果，再分批交代因果，形成信息差。",
        "不要凭空制造危险、故弄玄虚或提前泄露答案。",
        ("特写 / 主观", "直接拍原文中最异常的可见细节", "引出问题", 2),
        ("近景", "交代人物对此的真实反应", "建立人物处境", 3),
        ("中景", "补足理解危机所需的空间信息", "让疑问具体化", 3),
        ("近景 / 中景", "停在已有的未解线索或下一动作", "保留观看动机", 2)),
    _strategy("hook_world", "世界观震撼型开场", "opening", "world exploration",
        "尽快让观众理解世界的独特规则。", "从有辨识度的空间建立到具体生活细节，再落到人物目标。",
        "环境镜头必须传递新信息，不能仅靠长空镜拖延剧情。",
        ("大远景 / 全景", "建立有辨识度的地点、规模或规则", "建立世界", 3),
        ("中景 / 特写", "呈现原文中的代表性环境细节", "把世界规则具象化", 3),
        ("中近景", "落到人物正在执行的目标与动作", "进入故事", 4)),
    _strategy("hook_character", "人物塑造型开场", "opening", "character routine dialogue",
        "用行为而非说明建立人物印象。", "用标志性行为引入人物，随后交代身份关系与行为结果。",
        "只能使用人物已有行为，不为塑造性格新增设定。",
        ("局部特写", "抓住人物原文中有辨识度的动作", "建立第一印象", 3),
        ("中近景", "揭示动作主体、神态和动作目的", "理解人物", 4),
        ("中景", "交代行动结果或他人与角色的关系", "推进剧情", 3)),
    _strategy("hook_spectacle", "视觉奇观型开场", "opening", "spectacle world",
        "以独特视觉形象迅速吸引注意。", "先突出异于日常的主体，再揭示空间及人物尺度，让奇观服务故事。",
        "只有剧本已有奇观才选用，不把普通场景改造成奇幻或灾难。",
        ("强主体构图", "直接呈现剧本中的独特视觉主体", "抓住视线", 2),
        ("远景 / 揭示运镜", "逐步揭示主体与空间关系", "增加视觉信息", 4),
        ("中景", "给出人物尺度对比或与奇观的互动", "重新落回叙事", 4)),
    _strategy("hook_conflict", "冲突驱动型开场", "opening", "conflict action",
        "让观众马上理解谁与什么发生冲突。", "从已经发生的矛盾进入，通过反应和后果迅速建立利害关系。",
        "不增加剧本外的攻击、伤害或台词；必须让冲突双方关系可辨。",
        ("中近景 / 动作镜", "从冲突正在发生的动作或话语切入", "启动事件", 3),
        ("反应近景", "交代对方反应或人物压力", "明确冲突关系", 3),
        ("中景 / 双人景", "呈现冲突后果与眼下选择", "形成后续期待", 4)),
    _strategy("dialogue_subtext", "信息与潜台词对白", "development climax", "dialogue conflict routine",
        "让每次切镜都增加信息，而非机械正反打。", "建立关系轴线，关键字落在听者反应、道具或说话人表情上。",
        "保留逐字台词与说话人；不要每句话强制切镜。",
        ("双人中景", "交代空间、双方站位与交流关系", "建立关系轴线", 2),
        ("中近景 / 过肩", "聚焦有效信息或话语权变化", "听清关键对白", 5),
        ("反应近景", "在真实反应或决定发生时切入，可用声桥", "理解潜台词", 3)),
    _strategy("power_shift", "权力关系与对峙", "development climax", "conflict dialogue",
        "让观众看出双方力量和主动权的变化。", "利用相对景别、空间距离及视线变化表现压力，切点追随话语权。",
        "角度服务具体关系，不机械地把所有强势人物拍成仰角。",
        ("双人中远景", "确定双方距离、轴线与退路", "明确权力空间", 2),
        ("过肩 / 中近景", "跟随主动方说话或做出选择", "强化压力", 4),
        ("近景 / 反应镜", "拍已有的迟疑、回应或主动权转换", "呈现变化", 4)),
    _strategy("explore_risk", "沉浸式危机探索", "development", "exploration suspense",
        "随人物一步步获取信息并感受不确定性。", "入场视点、空间搜查、线索细节和人物判断依次递进。",
        "不能凭空加入异响、敌人或惊吓；若原文无危险，按探索拍摄。",
        ("主观 / 中近景", "跟随人物已有的入场或观察动作", "代入视点", 2),
        ("中广景", "揭示眼下环境与行动路径", "建立空间", 3),
        ("局部特写", "突出原文支持的物资、痕迹或关键细节", "释放线索", 3),
        ("近景", "给出人物已有的判断或下一动作", "推动决定", 2)),
    _strategy("action_continuity", "动作空间与节奏", "development climax", "action conflict",
        "确保动作方向、受力和前后关系可读。", "先确定空间与目标，再在动作变化点切镜，最后交代结果。",
        "避免碎切掩盖动作因果；保持角色位置、运动方向和动作衔接。",
        ("全景 / 中远景", "交代动作双方、位置及运动方向", "建立地理关系", 2),
        ("中景 / 跟拍", "跟随剧本中的主动作完整发展", "理解过程", 5),
        ("近景 / 中景", "清楚呈现已经写明的动作结果", "读懂后果", 3)),
    _strategy("emotion_curve", "情绪积累与释放", "development climax ending", "emotion dialogue",
        "让情绪变化有可见诱因和节奏。", "先拍引发变化的事件，再从人物反应逐渐收紧景别，留出真实停顿。",
        "不强加哭泣或夸张演技，不延长已确认的对白。",
        ("中近景", "呈现已写明的情绪触发事件", "建立原因", 3),
        ("近景", "捕捉由前一状态转入后一状态的反应", "识别变化", 4),
        ("近景 / 中景", "停在已有决定、沉默或后续行为", "完成情绪转折", 3)),
    _strategy("reveal_order", "真相揭示与反转", "development climax ending", "reveal suspense",
        "控制观众先知道什么、后知道什么。", "安排已有线索、揭示内容和反应的先后，使反转可追溯。",
        "严格保持原文因果和人物知情范围；不泄露后续剧情，不发明证据。",
        ("中景 / 特写", "回到已经出现且与揭示有关的线索", "唤起记忆", 2),
        ("关键对象近景", "在原文指定时点清楚交代真相", "释放核心信息", 5),
        ("反应近景 / 双人景", "交代人物得知或观众理解后的变化", "让揭示产生意义", 3)),
    _strategy("character_moment", "行为驱动的人物刻画", "development", "character routine dialogue",
        "用人物正在做的事说明性格与目标。", "将空间、行为及人与人的关系放在同一条清晰的行动线上。",
        "不把日常场景硬拍成悬疑，不为镜头增加无关动作。",
        ("中景", "交代人物当前活动与环境", "理解处境", 3),
        ("中近景 / 细节", "拍能传递性格的已有动作与选择", "刻画人物", 4),
        ("中景", "交代行动结果或下一目标", "推进事件", 3)),
    _strategy("ending_hook", "未决问题型结尾", "ending", "suspense conflict reveal exploration",
        "在本集真实的未决事件上建立下一集期待。", "先完成当前事件最必要的信息，再停在下一步行动或未解决的矛盾。",
        "不要截断必需的对白或虚构新危机；没有未决问题则选收束型。",
        ("中景", "交代本段行动结果", "完成当前信息", 4),
        ("近景 / 特写", "聚焦原文已有的未决线索或人物决定", "建立期待", 4),
        ("停留 / 切出", "在自然停顿或动作节点结束", "留下明确问题", 2)),
    _strategy("ending_resolution", "情绪与事件收束型结尾", "ending", "emotion dialogue routine action",
        "让观众确认已经发生的变化或阶段性结果。", "先说明结果，再保留人物真实反应，最后以简洁画面结束。",
        "不要为了留存硬加悬念，也不拖长已经结束的场景。",
        ("中景", "交代已经发生的事件结果", "明确结局", 4),
        ("近景", "保留人物反应或已有对白", "情绪回落", 4),
        ("自然落幅", "用已有动作、环境或自然停顿收束", "完成场景", 2)),
    _strategy("transition_space", "时空关系转场", "transition development", "transition world",
        "让观众迅速辨认新的时间、地点和行动方向。", "用现有地点特征、动作衔接或明确时间信息建立新场景。",
        "不擅自增加时间跳跃；上一段动作或声桥必须合乎剧情。",
        ("上段落幅 / 动作", "承接已有的离场或结束信息", "承前", 2),
        ("全景 / 环境", "交代新地点及已知时间特征", "建立新空间", 4),
        ("中景", "进入新地点中人物的真实任务", "启后", 4)),
    _strategy("transition_sound", "声画承接转场", "transition", "transition dialogue emotion",
        "让两个场景衔接自然，同时减少空转。", "可利用原文已有环境声或对白提前进入下一场，随后揭示空间。",
        "只有存在合适声源时使用声桥，不能改变对白归属或时间顺序。",
        ("上段尾镜", "保留需要延续的画面或声音", "承接", 3),
        ("新场景中远景", "按实际声源揭示新空间", "辨明时空", 3),
        ("中近景", "回到新场景人物或事件", "推进剧情", 4)),
    _strategy("hook_scale_conflict", "大场面＋冲突悬念开场", "opening", "spectacle conflict action suspense",
        "先让观众看清绝境，再把注意力落到人物与未解问题。",
        "先建立空间、规模和冲突关系，再压向核心人物；悬念来自真实的处境。",
        "不添加原文没有的危险或世界观；如果剧本已指定开场镜头，优先遵从。",
        ("大远景 / 全景", "直接展示原文已有的大场面及双方空间关系", "视觉冲击与空间定位", 3),
        ("中景 / 双人景", "交代核心人物关系及正在发生的冲突", "建立利害", 4),
        ("近景 / 特写", "锁定已有的人物反应或关键细节", "保留未解问题", 3)),
    _strategy("climax_action_emotion", "动作因果＋情绪高潮", "climax development", "action emotion conflict",
        "用清晰的行动因果托住情绪，而不是单纯增加快切。",
        "先确认触发事件和空间关系，再拍回应、后果及已有的情感落点。",
        "不虚构新伤害、台词或死亡，不改原文顺序；先保全锁定镜头和动作衔接。",
        ("中景 / 全景", "交代原文中动作的触发事件及空间关系", "读懂因果", 2),
        ("中近景 / 反应镜", "抓住已经写明的关键反应或继续行动", "积累压力", 4),
        ("近景 / 特写", "落到原文已有的结果、动作或关系细节", "情绪落点", 4)),
    _strategy("climax_loss", "突发变故＋离别情绪", "climax development", "emotion action conflict",
        "让观众先看懂变故的因果，再看到人物关系受到的冲击。",
        "先建立变故的直接原因；随后让反应和原文已有的短对白占据主要时长，最后停在真实的离别动作。",
        "不虚构受伤、死亡、诀别或煽情表演；保留原台词及顺序。如时长不足，应提示超时，不强行碎切。",
        ("中景 / 动作镜", "用清楚的画面交代原文已经写明的变故因果", "理解突变", 2),
        ("双人近景 / 反应镜", "完整承接原有反应、互动和对白", "让人物关系落地", 6),
        ("局部特写 / 近景", "保留原文中真实的情绪收束细节", "留下情绪余韵", 2)),
    _strategy("transition_flashback", "倒叙时间断层", "transition opening development ending", "flashback transition",
        "让观众明确切换到另一时间层，不误读为人物记忆或能力触发。",
        "按原文明示的时间边界硬切；可保留黑场、字幕或已写明的声画断点。",
        "不擅自定义回溯、梦境或穿越机制；不得把后来的记忆带入此前的人物表演。",
        ("纯黑 / 硬切", "在原文指定断点结束旧场景，切断旧场景声画", "建立时间断层", 3),
        ("黑场 / 时间提示", "保留原文明示的时间标记及下一场已有声音", "辨认时间层", 7)),
    _strategy("transition_comedy", "悲喜反差＋喜剧反应", "transition development ending opening", "comedy transition",
        "通过突变的情境和已有反应制造反差，而不改变原剧情。",
        "先给下一场的关键情境，再落到人物对该情境的即时反应；保留原有笑点。",
        "不凭空添加笑料、台词或人物记忆；如果是时间跳切，必须保留已写明的时间界线。",
        ("道具 / 情境特写", "以原文已有的关键物件或情境切入新场景", "建立反差", 3),
        ("中近景", "呈现原文中的人物行为或对白", "明确新处境", 3),
        ("反应近景", "保留已有反应、笑点或指定定格", "释放反差", 4)),
]

BY_ID = {item["id"]: item for item in STRATEGIES}


def get_catalog():
    return {
        "stages": [{"id": k, "label": v} for k, v in STAGES.items()],
        "scenes": [{"id": k, "label": v[0]} for k, v in SCENES.items()],
    }


def parse_duration(value):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not 0.5 <= value <= 90 or not math.isfinite(value)
            or abs(value * 10 - round(value * 10)) > 1e-8):
        raise ValueError("目标时长必须为 0.5–90 秒，最多一位小数")
    return int(value) if int(value) == value else round(value, 1)


def _times(beats, duration):
    # Work in tenths of a second. For a short insert, show a single priority
    # beat instead of pretending that every template beat fits.
    ticks = round(duration * 10)
    if ticks < 5 * len(beats):
        best = max(beats, key=lambda b: b["weight"])
        return [{"size": best["size"], "direction": best["direction"],
                 "purpose": best["purpose"] + "（短镜优先；其余节拍留给相邻段）",
                 "start": 0, "end": duration}]
    total = sum(b["weight"] for b in beats)
    start = 0
    weight = 0
    result = []
    for index, b in enumerate(beats):
        weight += b["weight"]
        end = min(ticks - 5 * (len(beats) - index - 1), max(start + 5, round(ticks * weight / total)))
        result.append({k: v for k, v in b.items() if k != "weight"} | {"start": start / 10, "end": end / 10})
        start = end
    return result


MOOD_CUES = {
    "time_reset": ("时间断层 / 重置", ("时间切断", "纯黑", "黑场", "一切开始之前", "时间断层")),
    "comic": ("惊慌 / 喜剧反差", ("净身", "裤裆", "卧槽", "笑眯眯", "喜剧", "定格")),
    "defiance": ("悲壮 / 抗争", ("一步不退", "不退反进", "硬挨", "最后一口气", "仍挥", "死死拽住")),
    "grief": ("悲痛 / 离别", ("遇难", "栽倒", "失力", "气声", "泪", "最后一面", "抱住")),
    "tension": ("紧张 / 危机", ("死局", "围拢", "包围", "敌军", "步步压", "横挡", "威胁", "危险")),
    "suspense": ("悬念 / 不安", ("异常", "不见了", "未知", "线索", "失踪", "试探", "神秘")),
    "relief": ("缓和 / 释然", ("释然", "松了口气", "终于安全", "平安")),
}


def _scan(segment, catalog):
    """Literal, explainable signals; never claims semantic certainty."""
    title = str(segment.get("title") or "")
    source = str(segment.get("source_text") or "")
    shot_text = " ".join(str(s.get("subject_action") or "") for s in segment.get("shots") or [])
    fields = (("段落标题", title, 4), ("原文", source, 2), ("已有画面", shot_text, 1))
    scores = {}
    evidence = {}
    for key, (_, keywords) in catalog.items():
        if key == "auto":
            continue
        evidence[key] = []
        scores[key] = 0
        for word in keywords:
            for label, content, weight in fields:
                pos = content.lower().find(word.lower())
                if pos >= 0:
                    scores[key] += weight
                    evidence[key].append({"field": label, "quote": content[max(0, pos - 8):pos + len(word) + 12]})
                    break
    return scores, evidence


def _base_recommend(segment, *, index, count, stage, scene, duration):
    scores, evidence = _scan(segment, SCENES)
    mood_scores, mood_evidence = _scan(segment, MOOD_CUES)
    def best_nonzero(values):
        return max(values, key=values.get) if max(values.values(), default=0) else None
    mood = best_nonzero(mood_scores)
    detected = best_nonzero(scores)
    chosen_scene = detected if scene == "auto" else scene
    structural_stage = "opening" if index == 0 else "ending" if index == count - 1 else "development"
    selected_stage = structural_stage if stage == "auto" else stage
    stage_reason = (f"本集第 {index + 1}/{count} 段；按位置及原文线索推断，可手动修改。"
                    if stage == "auto" else "采用手动指定的叙事阶段。")
    title = str(segment.get("title") or "")
    explicit_cut = any(w in title for w in ("时间切断", "时间断层", "硬切", "黑场", "转场"))
    if stage == "auto":
        if explicit_cut or (mood == "time_reset" and scores["transition"] >= 4):
            selected_stage = "transition"
            stage_reason = "标题或原文明示时空/声画切换；优先按转场处理，可手动修改。"
        elif index != 0 and (mood == "defiance" and scores["action"] >= 4
                             or mood == "grief" and scores["emotion"] >= 4
                             or scores["action"] >= 4 and scores["emotion"] >= 4):
            selected_stage = "climax"
            stage_reason = "动作后果与情绪变化线索集中；候选高潮段，可手动修改。"

    # Special and compound strategies are shown only when supported by cues or
    # an explicitly selected scene; avoid overwhelming ordinary openings.
    priority = None
    if selected_stage == "opening" and scores["spectacle"] >= 2 and scores["conflict"] >= 2 and scene == "auto":
        priority = "hook_scale_conflict"
    elif selected_stage == "climax" and mood == "grief" and scores["emotion"] >= 4 and scene == "auto":
        priority = "climax_loss"
    elif selected_stage == "climax" and scores["action"] >= 2 and (scores["emotion"] >= 4 or mood == "defiance") and scene == "auto":
        priority = "climax_action_emotion"
    elif selected_stage == "transition" and (chosen_scene == "flashback" or scene == "auto" and mood == "time_reset"):
        priority = "transition_flashback"
    elif selected_stage in ("transition", "opening", "development", "ending") and (chosen_scene == "comedy" or scene == "auto" and mood == "comic"):
        priority = "transition_comedy"
    ranked = []
    pool = [s for s in STRATEGIES if selected_stage in s["stages"]]
    if selected_stage == "opening":
        pool = [s for s in pool if s["id"] in ("hook_question", "hook_world", "hook_character", "hook_spectacle", "hook_conflict")
                or s["id"] == priority or chosen_scene in ("flashback", "comedy") and chosen_scene in s["scenes"]]
    elif selected_stage != "transition":
        pool = [s for s in pool if s["id"] not in ("transition_flashback", "transition_comedy", "climax_action_emotion", "climax_loss")
                or s["id"] == priority or chosen_scene in ("flashback", "comedy") and chosen_scene in s["scenes"]]
    for s in pool:
        primary_match = chosen_scene in s["scenes"] or s["id"] == priority
        score = (s["id"] == priority, primary_match, s["stages"][0] == selected_stage, sum(scores[k] for k in s["scenes"]))
        matches = [e for k in s["scenes"] for e in evidence[k]][:3]
        ranked.append((score, {**s, "beats": _times(s["beats"], duration),
                               "scene_match": primary_match, "evidence": matches}))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return {
        "stage": selected_stage, "stage_label": STAGES[selected_stage], "stage_reason": stage_reason,
        "scene": chosen_scene, "scene_label": SCENES[chosen_scene][0] if chosen_scene else "未识别（请手动选择）",
        "scene_reason": ("用户指定" if scene != "auto" else "关键词线索，非语义确认" if detected else "没有明确关键词线索"),
        "scene_candidates": [{"id": key, "label": SCENES[key][0], "evidence": evidence[key][:2]}
                             for key in sorted(scores, key=scores.get, reverse=True) if scores[key] > 0][:4],
        "emotion": {"id": mood, "label": MOOD_CUES[mood][0], "evidence": mood_evidence[mood][:2]}
                   if mood else None,
        "recommendations": [item for _, item in ranked],
        "has_scene_match": bool(ranked and ranked[0][1]["scene_match"]),
    }


# Accept explicit timed headings, e.g. "**0—5秒｜雪原死局**".
_TIME_HEADING = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?[ \t]*(\d+(?:\.\d+)?)"
    r"[ \t]*(?:秒|s)?[ \t]*[-–—~～至][ \t]*(\d+(?:\.\d+)?)[ \t]*(?:秒|s)[ \t]*"
    r"(?:[｜|:：][ \t]*)?([^\n]*?)(?:\*\*)?[ \t]*$", re.M | re.I)


def timed_sections(source):
    """Read explicit contiguous time headings; never invent or rescale timestamps."""
    matches = list(_TIME_HEADING.finditer(source))
    if len(matches) < 2:
        return []
    sections = []
    first = float(matches[0][1])
    if not math.isfinite(first) or first > 1_000_000 or len(matches) > 180:
        return []
    offset = round(first * 10)
    previous = offset
    for index, match in enumerate(matches):
        start, end = float(match[1]), float(match[2])
        if not math.isfinite(start) or not math.isfinite(end) or end > 1_000_090:
            return []
        a, b = round(start * 10), round(end * 10)
        if (abs(start * 10 - a) > 1e-8 or abs(end * 10 - b) > 1e-8
                or a != previous or b - a < 5 or b - offset > 900):
            return []
        previous = b
        sections.append({
            "start": (a - offset) / 10, "end": (b - offset) / 10,
            "title": match[3].strip(" *") or f"第{index + 1}拍",
            "source_text": source[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(source)].strip(),
        })
    return sections


def _timed_sequence(section_list):
    beats, phases, evidence = [], [], []
    for index, section in enumerate(section_list):
        length = round(section["end"] - section["start"], 1)
        result = _base_recommend(section, index=index, count=len(section_list), stage="auto", scene="auto", duration=length)
        chosen = result["recommendations"][0]
        phases.append({"start": section["start"], "end": section["end"], "title": section["title"],
                       "strategy_id": chosen["id"], "strategy": chosen["name"], "stage": result["stage_label"],
                       "matched": chosen["scene_match"],
                       "emotion": result["emotion"]["label"] if result["emotion"] else "情绪待确认",
                       "evidence": (result["emotion"] or {}).get("evidence", [])})
        evidence.extend(chosen["evidence"][:1])
        for beat in chosen["beats"]:
            beats.append({**beat, "start": round(section["start"] + beat["start"], 1),
                          "end": round(section["start"] + beat["end"], 1),
                          "phase": section["title"]})
    return {"id": "timed_sequence", "name": "按原文时间轴组合导演策略",
            "goal": "每个原文时间段使用不同叙事拍法，保留明确的剪辑断点。",
            "why": "根据各段标题、台词与动作关键词分别匹配，并保留原文时间范围。",
            "caution": "时间轴只作拍法建议，不保证动作与台词一定装得下；没有明确线索的段落须人工判断。",
            "beats": beats, "phases": phases, "evidence": evidence[:5],
            "scene_match": all(p["matched"] for p in phases)}


def recommend(segment, *, index, count, stage="auto", scene="auto", duration=15):
    """Rank advisory templates and respect explicit time-coded sections."""
    duration = parse_duration(duration)
    if stage not in STAGES or scene not in SCENES:
        raise ValueError("未知的叙事阶段或场景类型")
    result = _base_recommend(segment, index=index, count=count, stage=stage, scene=scene, duration=duration)
    sections = timed_sections(str(segment.get("source_text") or ""))
    if sections:
        composite = _timed_sequence(sections)
        result["source_duration"] = sections[-1]["end"]
        result["emotion_path"] = composite["phases"]
        if math.isclose(duration, result["source_duration"]) and stage == "auto" and scene == "auto":
            result["recommendations"].insert(0, composite)
            result["has_scene_match"] = composite["scene_match"]
    _, timing = compute_segment_timing_summary(segment.get("shots") or [], timing_mode="v2")
    voice = round(timing["voiceover_sec_raw"] + timing["measured_audio_sec_raw"], 1)
    return {**result,
        "duration": duration, "voice_seconds": voice,
        "current_seconds": timing["total_duration_sec"],
    }


def build_strategy_hint(strategy_id, duration):
    strategy = BY_ID.get(strategy_id)
    if not strategy:
        raise ValueError("未知导演策略")
    duration = parse_duration(duration)
    beats = "；".join(f"{b['start']}–{b['end']}秒：{b['size']}，{b['direction']}"
                     for b in _times(strategy["beats"], duration))
    return (
        f"导演策略：{strategy['name']}。叙事目标：{strategy['goal']} "
        f"节奏参考（目标{duration}秒，不强制）：{beats}。"
        f"剪辑依据：{strategy['why']} 注意：{strategy['caution']} "
        "仅使用原文和当前已有镜头支持的内容；不适用的节拍跳过或调整。"
        "不改台词、说话人、事件因果、人物知情范围、已锁定内容和前后衔接。"
        "若对白或动作所需时长超过目标，应提示时长冲突而非删改或强行加速。"
    )


def resolve_strategy_selection(strategy_id, duration, segment, auxiliary_ids=None):
    """Rebuild a selected plan from trusted local catalog/source, not client text."""
    duration = parse_duration(duration)
    if not isinstance(strategy_id, str):
        raise ValueError("未知导演策略")
    if auxiliary_ids is None:
        auxiliary_ids = []
    if (not isinstance(auxiliary_ids, list) or len(auxiliary_ids) > 2
            or any(not isinstance(item, str) or item not in BY_ID for item in auxiliary_ids)):
        raise ValueError("最多选择两项有效辅助策略")
    if len(set(auxiliary_ids)) != len(auxiliary_ids) or strategy_id in auxiliary_ids:
        raise ValueError("导演策略不能重复")
    if strategy_id == "timed_sequence":
        sections = timed_sections(str(segment.get("source_text") or ""))
        if not sections or not math.isclose(duration, sections[-1]["end"]):
            raise ValueError("原文时间轴已变化或目标时长不同，请重新推荐")
        item = _timed_sequence(sections)
        lines = []
        for phase in item["phases"]:
            lines.append(f"{phase['start']}–{phase['end']}秒「{phase['title']}」：{phase['strategy']}；情绪线索：{phase['emotion']}。")
            for beat in item["beats"]:
                if beat["start"] >= phase["start"] and beat["end"] <= phase["end"]:
                    lines.append(f"  {beat['start']}–{beat['end']}秒：{beat['size']}，{beat['direction']}。")
        hint = (f"导演策略：{item['name']}。目标{duration}秒，尊重原文时间断点；逐段参考如下：\n"
                + "\n".join(lines) + "\n不改台词、说话人、事件因果、人物知情范围、已经锁定的内容和前后衔接。"
                "如真实对白或动作无法在指定时长完成，请提示时长冲突，不得删改或强行加速。")
    elif strategy_id in BY_ID:
        item = BY_ID[strategy_id]
        hint = build_strategy_hint(strategy_id, duration)
    else:
        raise ValueError("未知导演策略")
    auxiliary = [{"id": key, "name": BY_ID[key]["name"]} for key in auxiliary_ids]
    if auxiliary:
        hint += "\n辅助导演策略（只补充叙事目标与拍法约束，不另外占用完整时长，主策略和原文时间轴优先）："
        for key in auxiliary_ids:
            strategy = BY_ID[key]
            hint += f"\n{strategy['name']}：{strategy['goal']} {strategy['why']} {strategy['caution']}"
        hint += "\n辅助策略若与原文、主策略或已锁定镜头冲突，应跳过；不得机械叠加镜头或重复动作。"
    name = " ＋ ".join([item["name"], *[a["name"] for a in auxiliary]])
    return hint, {"id": strategy_id, "name": name, "duration": duration, "auxiliary": auxiliary}
