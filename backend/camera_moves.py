import re
from typing import Any


CAMERA_MOVE_LIBRARY = [
    # 1. 基础运动 (12项)
    {
        "id": "fixed",
        "name": "固定机位",
        "group": "基础运动",
        "description": "机位与画框稳定不动，依靠画面内人物动作、视线或焦点变化推动叙事。",
        "use_case": "正反打对话、克制情绪对峙、配合焦点转移。",
    },
    {
        "id": "follow_front",
        "name": "迎面跟拍",
        "group": "基础运动",
        "description": "摄影机位于人物正前方倒退移动，持续拍清面部神情与前进压迫感。",
        "use_case": "人物大步逼近、带着情绪赶路或直面冲突。",
    },
    {
        "id": "follow_side",
        "name": "侧面跟拍",
        "group": "基础运动",
        "description": "摄影机与主体保持平行侧向同步移动，展现行进姿态与环境掠过。",
        "use_case": "走廊并行对话、人物巡视、跟踪潜行。",
    },
    {
        "id": "truck_left",
        "name": "镜头左移",
        "group": "基础运动",
        "description": "摄影机机位整体水平向左横移，前景物体向画面右侧相对滑开。",
        "use_case": "横向揭示桌案线索、人物站位关系切换。",
    },
    {
        "id": "truck_right",
        "name": "镜头右移",
        "group": "基础运动",
        "description": "摄影机机位整体水平向右横移，前景物体向画面左侧相对滑开。",
        "use_case": "横向揭露隐藏人物、道具位置对照与空间延伸。",
    },
    {
        "id": "pedestal_up",
        "name": "镜头上移",
        "group": "基础运动",
        "description": "摄影机机位垂直向上升起，视角由低处手部/物件抬向人物面孔或高处。",
        "use_case": "从持物手部抬至角色表情、凸显人物压迫体量。",
    },
    {
        "id": "pedestal_down",
        "name": "镜头下移",
        "group": "基础运动",
        "description": "摄影机机位垂直向下降落，从人物神情或环境高位落到桌面/地面细节。",
        "use_case": "从表情落回手中证据、坠落物或低处细节。",
    },
    {
        "id": "crash_push",
        "name": "急速推进",
        "group": "基础运动",
        "description": "摄影机高速向主体急推逼近，瞬间压缩周围空间并放大情绪冲击。",
        "use_case": "听到关键真相、顿悟或强烈情绪爆发瞬间。",
    },
    {
        "id": "crash_pull",
        "name": "急速后移",
        "group": "基础运动",
        "description": "摄影机高速向后拉远，突然暴露主体所处的危险环境或孤立处境。",
        "use_case": "惊觉四周埋伏、人群包围或瞬间抽离。",
    },
    {
        "id": "spiral_rise",
        "name": "盘旋抬升",
        "group": "基础运动",
        "description": "摄影机绕主体弧线旋转同时持续升高，逐渐拉开俯瞰格局。",
        "use_case": "战后废墟收尾、孤立无援或段落高潮升华。",
    },
    {
        "id": "low_orbit",
        "name": "低角度环绕",
        "group": "基础运动",
        "description": "摄影机处于低于主体视线的机位绕行半圈或整圈，强化角色气场与对峙张力。",
        "use_case": "双人隔桌交锋、反派威压、多方围堵站位交代。",
    },
    {
        "id": "whip_pan",
        "name": "快速摇摄",
        "group": "基础运动",
        "description": "机位锚定不动，镜头朝向高速甩摇切换目标，常伴随动态模糊转场。",
        "use_case": "声响突袭转头、双方快节奏抢话或视线骤转。",
    },
    # 2. 拍摄方式和视角 (4项)
    {
        "id": "fpv",
        "name": "FPV 穿越机",
        "group": "拍摄方式和视角",
        "description": "极高机动性高速穿行窄缝、门窗或高低落差空间，带来强俯冲失重感。",
        "use_case": "高速追逐、破窗穿门、立体废墟穿梭。",
    },
    {
        "id": "handheld",
        "name": "手持拍摄",
        "group": "拍摄方式和视角",
        "description": "模拟真人肩扛/手持的轻微呼吸起伏与临场微震，强化纪实紧张感。",
        "use_case": "突发混乱、贴身搏斗、不安偷窥或急促问询。",
    },
    {
        "id": "pov",
        "name": "第一视角",
        "group": "拍摄方式和视角",
        "description": "严格以指定角色双眼作为摄影机，观众直接通过该角色视线观察现场。",
        "use_case": "低头验看碎屏手机、推门入室环顾、主观晕眩。",
    },
    {
        "id": "motion_control",
        "name": "机械臂",
        "group": "拍摄方式和视角",
        "description": "高精度机械臂控轨运动，路线丝滑精准且可高速急停于毫米级特写。",
        "use_case": "高精度桌面调度、无抖动穿插物件与多节拍连拍。",
    },
    # 3. 焦点、焦距和时间 (4项)
    {
        "id": "rack_focus",
        "name": "焦点转移",
        "group": "焦点、焦距和时间",
        "description": "景深前景与后景都在场，通过拉焦把清晰焦点从一物精确切换至另一物。",
        "use_case": "前景停笔转后景手机、前景说话人转后景偷听者。",
    },
    {
        "id": "dolly_zoom",
        "name": "希区柯克变焦",
        "group": "焦点、焦距和时间",
        "description": "摄影机实景前后移动同时镜头反向变焦，主体大小近似不变而背景透视剧烈拉伸或压缩。",
        "use_case": "心理崩溃、发现致命矛盾或空间压迫骤增。",
    },
    {
        "id": "bullet_time",
        "name": "子弹时间",
        "group": "焦点、焦距和时间",
        "description": "极高速凝固瞬间动作（或极慢升格冻结），摄影机绕静止/极慢主体高速环移。",
        "use_case": "飞溅水滴、子弹出膛、符箓爆裂或高光定格瞬间。",
    },
    {
        "id": "freeze_step",
        "name": "定格抽帧",
        "group": "焦点、焦距和时间",
        "description": "动作在关键拍骤然抽帧顿挫或瞬间定格，制造强节奏重音与漫画定格张力。",
        "use_case": "拍案震慑、拳锋停滞、反转揭晓重音卡点。",
    },
    # 4. 连续拍摄 (1项)
    {
        "id": "oner",
        "name": "一镜到底",
        "group": "连续拍摄",
        "description": "同一条连续 SHOT 不切镜，串联起幅、多个动作节拍与最终落幅。",
        "use_case": "审讯室绕桌对峙、走廊进门入场连续调度。",
    },
]

LIBRARY_BY_ID = {item["id"]: item for item in CAMERA_MOVE_LIBRARY}


def check_camera_move_conflicts(primary_id: str | None, modifier_ids: list[str] | None) -> dict:
    """Detect physical or directorial conflicts between selected camera movement options."""
    mods = set(modifier_ids or [])
    all_selected = set(mods)
    if primary_id:
        all_selected.add(primary_id)

    messages = []

    if "fixed" in all_selected:
        if "dolly_zoom" in all_selected:
            messages.append("「固定机位」与「希区柯克变焦」冲突：希区柯克变焦必须伴随摄影机实景前后移动。")
        if "bullet_time" in all_selected:
            messages.append("「固定机位」与「子弹时间」冲突：子弹时间需要摄影机环绕冻结瞬间移动。")
        if "fpv" in all_selected:
            messages.append("「固定机位」与「FPV 穿越机」冲突：FPV 穿越机强调高速空间穿行。")
        if "motion_control" in all_selected:
            messages.append("「固定机位」与「机械臂」存在风格冲突：机械臂通常用于复杂路径移动。")
        if "oner" in all_selected:
            messages.append("「固定机位」与「一镜到底」提示确认：固定单机位也可不断镜长拍，但通常建议搭配移动调度。")

    if "pov" in all_selected and primary_id in ("follow_front", "follow_side"):
        messages.append(f"「第一视角」与「{LIBRARY_BY_ID[primary_id]['name']}」冲突：第一视角是角色本人双眼，无法同时从正面或侧面跟拍该角色。")

    if "handheld" in all_selected and "motion_control" in all_selected:
        messages.append("「手持拍摄」与「机械臂」冲突：前者追求自然微震呼吸感，后者为高精度机械稳轨。")

    if "fpv" in all_selected and "handheld" in all_selected:
        messages.append("「FPV 穿越机」与「手持拍摄」拍摄载体冲突，请确认是否改为单一载体。")

    if "fpv" in all_selected and "motion_control" in all_selected:
        messages.append("「FPV 穿越机」与「机械臂」拍摄载体冲突，请确认是否改为单一载体。")

    if "freeze_step" in all_selected and "oner" in all_selected:
        messages.append("「定格抽帧」与「一镜到底」存在节奏冲突：抽帧定格会打断连续流畅感，请确认是否为刻意风格化。")

    return {
        "has_conflict": len(messages) > 0,
        "messages": messages,
    }


def extract_shot_prompt_params(shot: dict) -> dict:
    """Extract known subject/size/angle/position/trigger from current shot, leaving missing fields blank."""
    subject = (shot.get("dialogue_speaker") or "").strip()
    action = (shot.get("subject_action") or "").strip()
    if not subject and action:
        m = re.match(r"^([A-Za-z0-9\u4e00-\u9fa5]{1,4}?)(?:站在|坐在|停步|持|握|低头|面向|单人|正面|侧面|近景|特写|，|：)", action)
        if m:
            cand = m.group(1).strip()
            if cand not in ("当前", "新镜", "画面", "镜头"):
                subject = cand

    shot_size = (shot.get("shot_size") or "").strip()
    angle = (shot.get("angle") or "").strip()
    cam_pos = (shot.get("camera_position") or "").strip()
    if cam_pos in ("平视正机位", "按导入描述核定机位", "常规轴线机位"):
        cam_pos = ""

    start_frame = ""
    if cam_pos and angle:
        start_frame = f"{cam_pos}（{angle}）"
    elif cam_pos:
        start_frame = cam_pos

    trigger = (shot.get("cut_in") or "").strip()
    if trigger in ("承接上一镜", "段落开场切入"):
        trigger = ""

    end_frame = ""
    if shot_size and subject:
        end_frame = f"{subject}{shot_size}"
    elif shot_size:
        end_frame = shot_size

    return {
        "subject": subject,
        "foreground": "",
        "start_frame": start_frame,
        "trigger_moment": trigger,
        "speed": "缓慢",
        "path_desc": "",
        "focus_from": "",
        "focus_to": "",
        "pov_owner": subject,
        "follow_side": "正前方" if False else "",
        "dolly_direction": "向前推进同时向广角端拉焦",
        "end_frame": end_frame,
        "dialogue_text": (shot.get("dialogue_text") or "").strip(),
    }


def _nonempty(val: str, placeholder: str = "") -> str:
    s = (val or "").strip()
    return s if s else placeholder


def build_camera_move_prompt(
    primary_id: str | None,
    modifier_ids: list[str] | None,
    params: dict[str, Any],
    shot: dict | None = None,
) -> dict:
    """Generate shoot-ready Mandarin camera movement instruction from selected presets & user params."""
    mods = list(modifier_ids or [])
    all_ids = ([primary_id] if primary_id else []) + [m for m in mods if m != primary_id]
    if not all_ids:
        return {
            "prompt": "",
            "selected_names": [],
            "conflicts": check_camera_move_conflicts(primary_id, mods),
        }

    conflicts = check_camera_move_conflicts(primary_id, mods)
    subject = (params.get("subject") or "").strip()
    fg = (params.get("foreground") or "").strip()
    start_f = (params.get("start_frame") or "").strip()
    trigger = (params.get("trigger_moment") or "").strip()
    speed = (params.get("speed") or "缓慢").strip()
    path_desc = (params.get("path_desc") or "").strip()
    focus_from = (params.get("focus_from") or "").strip()
    focus_to = (params.get("focus_to") or "").strip()
    pov_owner = (params.get("pov_owner") or subject).strip()
    follow_side = (params.get("follow_side") or "").strip()
    dolly_dir = (params.get("dolly_direction") or "向前推进同时反向拉广角").strip()
    end_f = (params.get("end_frame") or "").strip()

    # Carrier / style prefix
    carrier_notes = []
    if "fpv" in all_ids:
        carrier_notes.append("采用 FPV 穿越机高速机动视角")
    if "handheld" in all_ids:
        carrier_notes.append("采用手持拍摄，保留轻微呼吸起伏与临场紧绷感")
    if "motion_control" in all_ids:
        carrier_notes.append("由高精度机械臂控轨执行，路径平滑且急停稳准")
    if "pov" in all_ids:
        owner_label = pov_owner or "指定角色"
        carrier_notes.append(f"严格以【{owner_label}】的第一视角主观眼位拍摄，所见即该角色视线")

    has_oner = "oner" in all_ids
    has_rack = "rack_focus" in all_ids
    has_dolly_zoom = "dolly_zoom" in all_ids
    has_bullet = "bullet_time" in all_ids
    has_freeze = "freeze_step" in all_ids

    parts = []
    if has_oner:
        parts.append("【一条连续 SHOT（一镜到底·全程不断镜）】")
    if carrier_notes:
        parts.append("，".join(carrier_notes) + "。")

    # Start framing + path prefix
    start_phrase = f"摄影机从{start_f}起机" if start_f else "摄影机从起始机位起机"
    along = f"，沿{path_desc}" if path_desc else "，"

    # Primary movement body
    if primary_id == "fixed":
        if has_rack:
            parts.append(f"{start_phrase}，机位与画框保持完全固定不动，不作推拉摇移。")
        else:
            parts.append(f"{start_phrase}，机位保持固定稳定，框住{subject or '画面主体'}的动作与视线变化。")
    elif primary_id == "truck_left":
        fg_clause = f"，前景的{fg}向画面右侧相对滑开" if fg else "，前景参照物向画面右侧相对滑开"
        parts.append(f"{start_phrase}{along}{speed}向左水平横移{fg_clause}。")
    elif primary_id == "truck_right":
        fg_clause = f"，前景的{fg}向画面左侧相对滑开" if fg else "，前景参照物向画面左侧相对滑开"
        parts.append(f"{start_phrase}{along}{speed}向右水平横移{fg_clause}。")
    elif primary_id == "pedestal_up":
        parts.append(f"{start_phrase}{along}{speed}垂直向上升起，视线由低处细节抬向{subject or '上方主体'}。")
    elif primary_id == "pedestal_down":
        parts.append(f"{start_phrase}{along}{speed}垂直向下降落，视线从高位落往{end_f or '低处关键细节'}。")
    elif primary_id == "follow_front":
        parts.append(f"{start_phrase}{along}在{subject or '主体'}正前方同步倒退迎面跟拍，机位与主体保持紧凑相对距离，持续锁住正面神情与行进压迫感。")
    elif primary_id == "follow_side":
        side = follow_side or "侧方"
        parts.append(f"{start_phrase}{along}处于{subject or '主体'}{side}平行同步侧面跟拍，随主体节奏推进，相对机位距保持稳定或微幅前探。")
    elif primary_id == "crash_push":
        parts.append(f"{start_phrase}{along}向{subject or '主体'}急速推进逼近，快速压缩背景并放大中心情绪压迫。")
    elif primary_id == "crash_pull":
        parts.append(f"{start_phrase}{along}自{subject or '主体'}急速后移拉远，迅速展开周遭空间与处境对比。")
    elif primary_id == "spiral_rise":
        arc = "" if path_desc else "沿弧线"
        parts.append(f"{start_phrase}{along}围绕{subject or '现场主体'}{arc}盘旋移动并持续抬升，视角由近及高展开全局。")
    elif primary_id == "low_orbit":
        arc = "" if path_desc else "沿弧线"
        parts.append(f"{start_phrase}{along}压低机位{arc}低角度环绕{subject or '主体'}移动，在连续走位中重塑空间轴线与人物压迫关系。")
    elif primary_id == "whip_pan":
        parts.append(f"{start_phrase}，机位锚定不动，镜头朝向从当前画面快速甩摇转向{end_f or focus_to or '目标对象'}。")
    elif primary_id is None:
        parts.append(f"{start_phrase}{along.rstrip('，')}。")

    # Special modifiers
    if has_rack:
        trig_prefix = f"{trigger}，" if trigger else ""
        ff = focus_from or (fg if fg else "前景在场对象")
        ft = focus_to or (end_f if end_f else "后景目标对象")
        if primary_id == "fixed":
            parts.append(f"{trig_prefix}画面仅清晰焦点发生变化，焦点从{ff}平滑转移到{ft}，")
        else:
            parts.append(f"{trig_prefix}焦点从{ff}转到{ft}，")
    elif trigger:
        t_clean = trigger if trigger.endswith(("时", "后", "瞬间", "一刻")) else f"{trigger}时"
        parts.append(f"在{t_clean}承接调度节拍，")

    if has_dolly_zoom:
        parts.append(
            f"同时执行希区柯克变焦：摄影机实景{dolly_dir}，镜头反向变焦抵消位移，使{subject or '主体'}在画面中大小近似稳定，而背景透视剧烈拉伸/压缩。"
        )

    if has_bullet:
        parts.append(
            f"在关键动作瞬间时间近乎凝固，摄影机绕{subject or '静止瞬间的主体'}高速环移，凸显空中细节。"
        )

    if has_freeze:
        parts.append("在动作峰值拍点进行抽帧顿挫/瞬间定格，强化画面重音。")

    # Ending / landing
    if end_f:
        if has_oner:
            parts.append(f"最终在{end_f}稳稳落幅收住（期间动作节拍与落点一气呵成、不切镜）。")
        else:
            parts.append(f"镜头在{end_f}停稳。")
    else:
        if has_oner:
            parts.append("整条镜头的起幅、动作节拍与最终落幅保持连续不断镜。")
        elif parts and parts[-1].endswith("，"):
            parts[-1] = parts[-1][:-1] + "并停稳。"

    # Clean punctuation join
    prompt_text = "".join(parts)
    prompt_text = prompt_text.replace("。。", "。").replace("，。", "。")

    selected_names = [LIBRARY_BY_ID[i]["name"] for i in all_ids if i in LIBRARY_BY_ID]
    dlg_txt = (shot.get("dialogue_text") or params.get("dialogue_text") or "") if (shot or params.get("dialogue_text")) else ""
    return {
        "prompt": prompt_text,
        "selected_names": selected_names,
        "conflicts": conflicts,
        "dialogue_text": dlg_txt,
    }
