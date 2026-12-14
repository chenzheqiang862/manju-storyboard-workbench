import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from backend.parser import estimate_duration_by_text
from backend.composition import check_plan_composition_recheck, is_shot_composition_unconfirmed
from backend.framing_rules import FRAMING_RULES_PROMPT_BLOCK, build_offline_dual_plans
from backend.timing import count_shot_spoken_chars


DEFAULT_CONFIG = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-flash",
    "api_key_env": "DEEPSEEK_API_KEY",
    "api_key": "",
    "timeout_seconds": 90,
    "temperature": 0.4,
}

PLACEHOLDER_KEYS = {"", "YOUR_API_KEY_HERE", "REPLACE_ME", "sk-placeholder", "changeme"}

LOCKABLE_FIELDS = [
    "shot_code",
    "subject_action",
    "shot_size",
    "start_subject",
    "end_subject",
    "start_shot_size",
    "end_shot_size",
    "camera_position",
    "angle",
    "camera_move",
    "lighting",
    "focus_depth",
    "sound_type",
    "dialogue_speaker",
    "dialogue_text",
    "dialogue_items",
    "audio_bridge",
    "cut_in",
    "cut_out",
    "estimated_duration_sec",
    "is_empty_shot",
    "voiceover_covered",
    "covered_by_shot_id",
    "empty_shot_sec",
    "extra_action_sec",
    "measured_audio_sec",
    "legacy_duration_sec",
    "in_frame_characters",
    "off_frame_characters",
    "foreground_status",
    "foreground_characters",
    "eyelines",
    "entry_mode",
    "timeline_beats",
    "reference_usage",
    "audience_gain",
    "director_note",
]

COMPOSITION_FIELDS = (
    "start_subject",
    "end_subject",
    "in_frame_characters",
    "off_frame_characters",
    "foreground_status",
    "foreground_characters",
    "eyelines",
    "entry_mode",
    "timeline_beats",
    "reference_usage",
)


class LLMError(Exception):
    def __init__(self, message: str, status_code: int = 502, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def infer_provider(cfg: dict) -> str:
    explicit = (cfg.get("provider") or "").strip().lower()
    base_url = (cfg.get("base_url") or "").strip().lower()
    if explicit in ("deepseek", "openai"):
        # If base_url explicitly points to a different well-known host, prefer base_url host
        if "api.openai.com" in base_url:
            return "openai"
        if "deepseek" in base_url:
            return "deepseek"
        return explicit
    if "deepseek" in base_url:
        return "deepseek"
    if "api.openai.com" in base_url:
        return "openai"
    return "custom"


def _nonnegative_seconds(value, default: float) -> float:
    try:
        seconds = float(value)
    except (ValueError, TypeError, OverflowError):
        return default
    return seconds if math.isfinite(seconds) and seconds >= 0 else default


def validate_supplements(raw_suggestions: list[dict], segment: dict) -> list[dict]:
    """Verify every supplement suggestion against saved source_text and valid shot codes."""
    source_text = segment.get("source_text") or ""
    norm_source = _norm_ws(source_text)
    shots_by_code = {str(sh.get("shot_code") or "").strip(): sh for sh in (segment.get("shots") or [])}
    valid_codes = shots_by_code.keys()

    validated = []
    for idx, item in enumerate(raw_suggestions or [], start=1):
        quote = str(item.get("source_quote") or "").strip()
        after_code = str(item.get("insert_after_shot_code") or "").strip()
        quote_valid = bool(quote) and (quote in source_text or (_norm_ws(quote) and _norm_ws(quote) in norm_source))
        target_valid = after_code in valid_codes or after_code in ("开头", "00")

        warnings = []
        if not quote_valid:
            warnings.append("原文中未找到该引文依据")
        if not target_valid:
            warnings.append(f"无效插入镜号「{after_code or '空'}」（当前段落无此镜号）")

        coverage = item.get("voiceover_covered") is True
        anchor = shots_by_code.get(after_code)
        if coverage and (not anchor or not count_shot_spoken_chars(anchor)):
            target_valid = False
            warnings.append("口播覆盖需要插在有台词的来源镜头之后")
        default_empty = item.get("category") in ("环境", "声音") and not item.get("in_frame_characters")
        is_empty = bool(item.get("is_empty_shot", default_empty))
        duration = _nonnegative_seconds(item.get("estimated_duration_sec"), 1.0)
        entry = {
            "id": item.get("id") or f"sup_ai_{int(time.time())}_{idx}",
            "category": item.get("category") or "小动作",
            "source_quote": quote,
            "insert_after_shot_code": after_code,
            "insert_position_label": item.get("insert_position_label") or (f"插在 {after_code} 镜之后" if after_code else "未指定插入镜号"),
            "shoot_target": item.get("shoot_target") or item.get("start_subject") or "",
            "retention_mode": item.get("retention_mode") or "新增一镜",
            "visible_change": item.get("visible_change") or "",
            "visual_subject": item.get("visual_subject") or "",
            "shot_size": item.get("shot_size") or "特写",
            "start_shot_size": item.get("start_shot_size") or "",
            "end_shot_size": item.get("end_shot_size") or "",
            "camera_position": item.get("camera_position") or "贴近动作轴线机位",
            "angle": item.get("angle") or "平视",
            "camera_move": item.get("camera_move") or "固定机位聚焦核心细节",
            "sound_type": "画外延续" if coverage else (item.get("sound_type") or "同期声/无对白"),
            "dialogue_speaker": item.get("dialogue_speaker") or "",
            "dialogue_text": item.get("dialogue_text") or "",
            "dialogue_items": list(item.get("dialogue_items") or []),
            "audio_bridge": item.get("audio_bridge") or "",
            "voiceover_covered": coverage,
            "covered_by_shot_id": (anchor.get("id") or "") if coverage and target_valid and anchor else "",
            "is_empty_shot": is_empty,
            "empty_shot_sec": _nonnegative_seconds(item.get("empty_shot_sec"), 1.0),
            "extra_action_sec": _nonnegative_seconds(item.get("extra_action_sec"), 0.0 if is_empty or coverage else duration),
            "in_frame_characters": list(item.get("in_frame_characters") or []),
            "off_frame_characters": list(item.get("off_frame_characters") or []),
            "foreground_status": item.get("foreground_status") or ("none" if item.get("in_frame_characters") else "unconfirmed"),
            "foreground_characters": list(item.get("foreground_characters") or []),
            "eyelines": list(item.get("eyelines") or []),
            "start_subject": item.get("start_subject") or "",
            "lighting": item.get("lighting") or "",
            "focus_depth": item.get("focus_depth") or "",
            "cut_in": item.get("cut_in") or "承接前镜停顿切入",
            "cut_out": item.get("cut_out") or "动作落定切出",
            "estimated_duration_sec": duration,
            "audience_gain": item.get("audience_gain") or "",
            "reason": item.get("reason") or "",
            "status": item.get("status") or "pending",
            "is_director_suggestion": True,
            "quote_valid": quote_valid,
            "target_valid": target_valid,
            "validation_status": "verified" if (quote_valid and target_valid) else "unmatched",
            "validation_warning": "；".join(warnings),
        }
        validated.append(entry)
    return validated


def _shot_dialogue_items(shot: dict) -> list[dict]:
    items = shot.get("dialogue_items")
    if isinstance(items, list) and items:
        return [
            {
                **it,
                "speaker": str(it.get("speaker") or "").strip(),
                "text": str(it.get("text") or "").strip(),
                "sound_type": str(it.get("sound_type") or shot.get("sound_type") or "画内对白").strip(),
                "speaking_performance": str(it.get("speaking_performance") or "").strip(),
                "companion_reactions": list(it.get("companion_reactions") or []),
            }
            for it in items
            if str(it.get("text") or "").strip() or str(it.get("speaking_performance") or "").strip() or it.get("companion_reactions")
        ]
    txt = str(shot.get("dialogue_text") or "").strip()
    if txt:
        return [{
            "speaker": str(shot.get("dialogue_speaker") or "").strip(),
            "text": txt,
            "sound_type": str(shot.get("sound_type") or "画内对白").strip(),
            "speaking_performance": "",
            "companion_reactions": [],
        }]
    return []


def validate_scheme_dialogue_preservation(scheme: dict, current_shots: list[dict], segment_dialogue_lines: list[dict] | None = None) -> tuple[bool, str]:
    """Ensure adopting a scheme does not alter confirmed speakers or verbatim dialogue lines."""
    # Collect expected verbatim lines per speaker from current_shots (preferred) or segment_dialogue_lines
    expected: list[tuple[str, str]] = []
    for sh in current_shots:
        for it in _shot_dialogue_items(sh):
            expected.append((it["speaker"], it["text"]))
    if not expected and segment_dialogue_lines:
        for dl in segment_dialogue_lines:
            t = str(dl.get("text") or "").strip()
            if t:
                expected.append((str(dl.get("speaker") or "").strip(), t))

    if not expected:
        return True, ""

    actual_items: list[dict] = []
    for sh in (scheme.get("shots") or []):
        actual_items.extend(_shot_dialogue_items(sh))

    # Build concatenated speech chunks per speaker for cross-shot split verification
    actual_by_speaker: dict[str, str] = {}
    actual_all_pairs = [(it["speaker"], _norm_ws(it["text"])) for it in actual_items]
    for it in actual_items:
        sp = it["speaker"]
        actual_by_speaker[sp] = actual_by_speaker.get(sp, "") + _norm_ws(it["text"])

    expected_by_speaker: dict[str, str] = {}
    for sp, txt in expected:
        expected_by_speaker[sp] = expected_by_speaker.get(sp, "") + _norm_ws(txt)

    # 1. Verify every expected (speaker, line) still belongs to that exact speaker (allowing cross-shot split)
    for sp, txt in expected:
        ntxt = _norm_ws(txt)
        if not ntxt:
            continue
        if ntxt not in actual_by_speaker.get(sp, ""):
            # Check if it was assigned to wrong speaker
            wrong_sp = next((asp for asp, atxt in actual_all_pairs if ntxt in atxt and asp != sp), None)
            if wrong_sp is not None:
                return False, f"候选方案更改了台词说话人：原为「{sp}」的台词“{txt[:20]}…”被改归「{wrong_sp or '空'}」。"
            return False, f"候选方案遗漏或改写了「{sp}」的逐字台词：“{txt[:24]}…”。"

    # 2. Verify no fabricated extra dialogue or speaker-less alteration was injected
    for it in actual_items:
        sp = it["speaker"]
        ntxt = _norm_ws(it["text"])
        if ntxt and ntxt not in expected_by_speaker.get(sp, ""):
            return False, f"候选方案包含未在已确认台词中的改动内容（{sp}：“{it['text'][:24]}…”）。"

    return True, ""


class LLMClient:
    """Server-side configurable OpenAI-compatible LLM client with provider-bound keys."""

    def __init__(self, config_path: str):
        self.config_path = config_path

    def _load_raw_config(self) -> dict:
        cfg = dict(DEFAULT_CONFIG)
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:
                pass
        if os.environ.get("WORKBENCH_LLM_PROVIDER"):
            cfg["provider"] = os.environ["WORKBENCH_LLM_PROVIDER"].strip()
        if os.environ.get("WORKBENCH_LLM_BASE_URL"):
            cfg["base_url"] = os.environ["WORKBENCH_LLM_BASE_URL"].strip()
        if os.environ.get("WORKBENCH_LLM_MODEL"):
            cfg["model"] = os.environ["WORKBENCH_LLM_MODEL"].strip()
        return cfg

    def _resolve_api_key(self, cfg: dict) -> tuple[str, str]:
        raw_inline = (cfg.get("api_key") or "").strip()
        if raw_inline and raw_inline not in PLACEHOLDER_KEYS:
            return raw_inline, "config_file"

        provider = infer_provider(cfg)
        explicit_env = (cfg.get("api_key_env") or "").strip()

        # Bind allowed environment variables strictly to the configured provider/base_url
        if provider == "deepseek":
            allowed_envs = []
            if explicit_env and explicit_env not in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
                allowed_envs.append(explicit_env)
            for e in ("DEEPSEEK_API_KEY", "WORKBENCH_LLM_API_KEY"):
                if e not in allowed_envs:
                    allowed_envs.append(e)
        elif provider == "openai":
            allowed_envs = []
            if explicit_env and explicit_env not in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
                allowed_envs.append(explicit_env)
            for e in ("OPENAI_API_KEY", "WORKBENCH_LLM_API_KEY"):
                if e not in allowed_envs:
                    allowed_envs.append(e)
        else:
            # Custom / local endpoint: only use explicit api_key_env or generic WORKBENCH_LLM_API_KEY
            allowed_envs = []
            if explicit_env and explicit_env not in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
                allowed_envs.append(explicit_env)
            elif explicit_env and cfg.get("provider") == "custom":
                allowed_envs.append(explicit_env)
            if "WORKBENCH_LLM_API_KEY" not in allowed_envs:
                allowed_envs.append("WORKBENCH_LLM_API_KEY")

        for env_name in allowed_envs:
            val = (os.environ.get(env_name) or "").strip()
            if val and val not in PLACEHOLDER_KEYS:
                return val, f"env:{env_name}"

        return "", "none"

    def get_public_status(self) -> dict:
        cfg = self._load_raw_config()
        key, source = self._resolve_api_key(cfg)
        provider = infer_provider(cfg)
        return {
            "configured": bool(key),
            "key_source": source,
            "provider": provider,
            "base_url": cfg.get("base_url", DEFAULT_CONFIG["base_url"]),
            "model": cfg.get("model", DEFAULT_CONFIG["model"]),
            "api_key_env": cfg.get("api_key_env", DEFAULT_CONFIG["api_key_env"]),
            "timeout_seconds": int(cfg.get("timeout_seconds") or 90),
            "temperature": float(cfg.get("temperature") or 0.4),
        }

    def save_config(self, patch: dict) -> dict:
        cfg = self._load_raw_config()
        for k in ("provider", "base_url", "model", "api_key_env", "timeout_seconds", "temperature"):
            if k in patch and patch[k] is not None:
                cfg[k] = patch[k]
        if patch.get("api_key") == "__CLEAR__":
            cfg["api_key"] = ""
        elif patch.get("api_key") and str(patch["api_key"]).strip() not in PLACEHOLDER_KEYS:
            cfg["api_key"] = str(patch["api_key"]).strip()
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return self.get_public_status()

    def chat_json(self, system_prompt: str, user_prompt: str) -> tuple[dict, dict]:
        cfg = self._load_raw_config()
        provider = infer_provider(cfg)
        api_key, source = self._resolve_api_key(cfg)
        if not api_key:
            expected_hint = (
                "DEEPSEEK_API_KEY" if provider == "deepseek"
                else ("OPENAI_API_KEY" if provider == "openai" else (cfg.get("api_key_env") or "WORKBENCH_LLM_API_KEY"))
            )
            raise LLMError(
                f"未配置与当前服务商（{provider}）匹配的 API 密钥。请设置 {expected_hint} / WORKBENCH_LLM_API_KEY 或在模型设置中绑定对应服务商与密钥；未配置时导入、手选、保存、续做和导出仍可正常使用。",
                status_code=400,
                detail="missing_api_key",
            )

        base_url = (cfg.get("base_url") or "").rstrip("/")
        model = (cfg.get("model") or "").strip()
        if not base_url or not model:
            raise LLMError("模型接口配置不完整：base_url 或 model 不能为空。", status_code=400, detail="invalid_config")

        url = f"{base_url}/chat/completions"
        payload = {
            "model": model,
            "temperature": float(cfg.get("temperature") or 0.4),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "ManjuStoryboardWorkbench/1.0",
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        t0 = time.time()
        timeout = int(cfg.get("timeout_seconds") or 90)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            raise LLMError(
                f"模型接口返回 HTTP {e.code} 错误：{err_body or e.reason}",
                status_code=502,
                detail=f"http_{e.code}",
            )
        except urllib.error.URLError as e:
            raise LLMError(
                f"无法连接模型接口（{base_url}）：{e.reason}",
                status_code=502,
                detail="network_error",
            )
        except TimeoutError:
            raise LLMError(
                f"模型接口请求超时（>{timeout}秒），已有分镜与拍法不受影响。",
                status_code=504,
                detail="timeout",
            )
        except Exception as e:
            raise LLMError(f"调用模型接口异常：{e}", status_code=502, detail="unknown_error")

        elapsed_ms = int((time.time() - t0) * 1000)
        try:
            resp_json = json.loads(raw_body)
            content = resp_json["choices"][0]["message"]["content"]
        except Exception as e:
            raise LLMError(
                f"模型响应结构异常，无法提取回复内容：{e}",
                status_code=502,
                detail=raw_body[:300],
            )

        parsed = _extract_json_object(content)
        if parsed is None:
            raise LLMError(
                "模型返回内容不是合法 JSON，请重试或调整模型。",
                status_code=502,
                detail=content[:400],
            )
        meta = {
            "provider": provider,
            "base_url": base_url,
            "model": resp_json.get("model") or model,
            "key_source": source,
            "elapsed_ms": elapsed_ms,
            "usage": resp_json.get("usage") or {},
        }
        return parsed, meta

    def test_connection(self) -> dict:
        data, meta = self.chat_json(
            "你是一个 JSON 接口连通性检测助手，只输出 JSON。",
            '请返回 {"ok": true, "reply": "工作台模型连通正常"}',
        )
        return {"ok": True, "data": data, "meta": meta}

    def novel_to_storyboard(self, raw_text: str, project_hint: str = "") -> tuple[list[dict], dict]:
        system_prompt = (
            "你是资深中文漫剧分镜编导。任务是把中文小说改写为可拍分镜，绝对不能只留下角色和正反打对白。\n"
            "必须严格遵守：\n"
            "1. 保留原文中的环境、声音、道具、小动作和沉默反应。\n"
            "2. 对白必须100%逐字保留原文，不能同义改写、缩写或删字；若一镜含多句或多说话人，请写清 dialogue_items 数组。\n"
            "3. 凡是你补充的过渡画面、道具切镜、无对白反应镜，必须标记 is_director_suggestion=true 并给出原文中真实存在的 source_quote。\n"
            "4. 景别、机位、角度（平视/侧面/过肩/俯视/顶视/仰视）、运镜（从哪里起、经过哪里、最后落在哪里）、切入点、切出点、估算时长都要写实可执行。\n"
            f"{FRAMING_RULES_PROMPT_BLOCK}\n"
            "只输出一个 JSON 对象，格式：\n"
            "{\n"
            '  "episodes": [\n'
            "    {\n"
            '      "ep_number": "第1集",\n'
            '      "title": "...",\n'
            '      "segments": [\n'
            "        {\n"
            '          "seg_code": "第1段",\n'
            '          "title": "...",\n'
            '          "source_text": "该段完整原文",\n'
            '          "dialogue_lines": [{"speaker":"...", "text":"逐字台词", "type":"画内对白|画外延续|内心独白(OS)"}],\n'
            '          "shots": [\n'
            "            {\n"
            '              "shot_code": "01",\n'
            '              "is_director_suggestion": false,\n'
            '              "source_quote": "依据的原文句子",\n'
            '              "subject_action": "画面拍谁或拍什么、动作与反应",\n'
            '              "shot_size": "特写|近景|中近景|中景|全景",\n'
            '              "camera_position": "机位描述",\n'
            '              "angle": "平视|侧面|过肩|俯视|顶视|仰视",\n'
            '              "camera_move": "从……起，经过……，最后落在……",\n'
            '              "sound_type": "画内对白|画外延续|内心独白(OS)|同期声/无对白",\n'
            '              "dialogue_speaker": "说话人或空",\n'
            '              "dialogue_text": "逐字台词或空",\n'
            '              "dialogue_items": [{"speaker":"...", "text":"...", "sound_type":"画内对白"}],\n'
            '              "audio_bridge": "本镜说完硬切|L-cut声延至下镜|J-cut声先画后|一镜多句|纯同期声",\n'
            '              "cut_in": "从哪句话/动作/停顿切入",\n'
            '              "cut_out": "从哪句话/动作/停顿切出",\n'
            '              "estimated_duration_sec": 3.0,\n'
            '              "director_note": "叙事目的说明"\n'
            "            }\n"
            "          ],\n"
            '          "supplement_suggestions": [\n'
            "            {\n"
            '              "category": "环境|声音|道具|小动作|沉默反应",\n'
            '              "source_quote": "原文逐字依据",\n'
            '              "insert_after_shot_code": "01",\n'
            '              "insert_position_label": "插在 01 镜之后",\n'
            '              "visual_subject": "建议拍什么",\n'
            '              "shot_size": "特写",\n'
            '              "camera_position": "...",\n'
            '              "angle": "俯视",\n'
            '              "camera_move": "从……起，经……，落……",\n'
            '              "sound_type": "同期声/无对白",\n'
            '              "cut_in": "...",\n'
            '              "cut_out": "...",\n'
            '              "estimated_duration_sec": 2.0,\n'
            '              "audience_gain": "观众会因此多看懂什么",\n'
            '              "reason": "为什么这里不能漏"\n'
            "            }\n"
            "          ]\n"
            "        }\n"
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )
        user_prompt = f"项目补充说明：{project_hint or '无'}\n\n请将以下中文小说内容拆解为分镜（只输出 JSON）：\n\n{raw_text}"
        data, meta = self.chat_json(system_prompt, user_prompt)
        episodes = data.get("episodes") or []
        if not episodes:
            raise LLMError("模型未返回 episodes 数据。", status_code=502, detail=json.dumps(data, ensure_ascii=False)[:300])
        for ep in episodes:
            for seg in ep.get("segments") or []:
                if not seg.get("source_text"):
                    seg["source_text"] = raw_text
                for sh in seg.get("shots") or []:
                    sh.setdefault("source_origin", "novel_adapted")
                    sh["is_director_suggestion"] = bool(sh.get("is_director_suggestion", False))
                    sh.setdefault("estimated_duration_sec", estimate_duration_by_text(sh.get("dialogue_text", "")))
                seg["supplement_suggestions"] = validate_supplements(seg.get("supplement_suggestions") or [], seg)
        return episodes, meta

    def check_supplements(
        self,
        segment: dict,
        prev_context: str = "",
        next_context: str = "",
        director_hint: str = "",
    ) -> tuple[list[dict], dict]:
        system_prompt = (
            "你是漫剧分镜查漏补镜编导。对照『小说原文』、『当前已有镜头与构图』以及『前后镜头上下文』，检查哪些有叙事价值的【环境、声音、道具、小动作、沉默反应】或景别调度被漏掉了，导致画面沦为单调说话人正反打。\n"
            f"{FRAMING_RULES_PROMPT_BLOCK}\n"
            "落库要求：\n"
            "1. 每条补镜建议的 source_quote 必须是原文中真实存在的原句或片段（一字不改）。\n"
            "2. insert_after_shot_code 必须是当前已有镜头列表里真实存在的镜号之一（若插在最前可写“开头”）。\n"
            "3. 明确写出 shoot_target（拍谁或拍哪里）、retention_mode（留原镜|换景别|新增一镜）、visible_change（特写必填具体可见变化）、audience_gain（观众会因此多看懂什么）、cut_in（在哪一刻切）、shot_size（含全景/中远景/中景/中近景/近景/特写/大特写）与 reason（理由）。\n"
            "4. 若插镜完全覆盖于前镜的尾音或续句，设置 voiceover_covered=true，插在声音来源镜之后，extra_action_sec 填 0；独立无人空镜默认 1.0 秒；人物只露手/局部时写入 in_frame_characters，画外说话人写入 off_frame_characters。\n"
            '只输出 JSON：{"suggestions": [ { "category": "环境|声音|道具|小动作|沉默反应", "source_quote": "...", "insert_after_shot_code": "01", "insert_position_label": "插在 01 镜之后", "shoot_target": "...", "retention_mode": "新增一镜|换景别|留原镜", "visible_change": "", "visual_subject": "...", "shot_size": "特写", "camera_position": "...", "angle": "平视|侧面|过肩|俯视|顶视|仰视", "camera_move": "从……起，经过……，最后落在……", "sound_type": "同期声/无对白|画外延续", "cut_in": "...", "cut_out": "...", "estimated_duration_sec": 1.0, "is_empty_shot": false, "voiceover_covered": false, "extra_action_sec": 1.0, "start_subject": "...", "in_frame_characters":[{"name":"角色","visible_range":"局部范围","screen_pos":"画幅位置"}], "off_frame_characters":[{"name":"角色","role_in_shot":"声音或视线来源"}], "audience_gain": "...", "reason": "..." } ]}'
        )
        shots_summary = json.dumps(
            [
                {
                    "shot_code": s.get("shot_code"),
                    "subject_action": s.get("subject_action"),
                    "shot_size": s.get("shot_size"),
                    "start_subject": s.get("start_subject"),
                    "in_frame_characters": s.get("in_frame_characters") or [],
                    "off_frame_characters": s.get("off_frame_characters") or [],
                    "cut_in": s.get("cut_in"),
                    "cut_out": s.get("cut_out"),
                    "dialogue_speaker": s.get("dialogue_speaker"),
                    "dialogue_text": s.get("dialogue_text"),
                    "sound_type": s.get("sound_type"),
                }
                for s in (segment.get("shots") or [])
            ],
            ensure_ascii=False,
            indent=2,
        )
        user_prompt = (
            f"前段衔接：{prev_context or '无'}\n"
            f"后段衔接：{next_context or '无'}\n"
            f"导演拍摄意图/关注点：{director_hint or '无'}\n\n"
            f"【小说原文】\n{segment.get('source_text', '')}\n\n"
            f"【当前已有镜头（仅可引用其中的有效镜号）】\n{shots_summary}\n\n"
            "请给出最多 5 条有具体新信息或景别依据的建议，已有画面能交代时可建议留原镜或返回空数组（只输出 JSON）："
        )
        data, meta = self.chat_json(system_prompt, user_prompt)
        raw_list = data.get("suggestions") or []
        validated = validate_supplements(raw_list, segment)
        return validated, meta

    def generate_dual_plans(
        self,
        segment: dict,
        prev_context: str = "",
        next_context: str = "",
        director_hint: str = "",
    ) -> tuple[dict, dict]:
        current_shots = segment.get("shots") or []
        system_prompt = (
            "你是资深中文漫剧分镜与剪辑指导。请以【整段】为单位，结合前后镜头、人物站位、视线、道具状态和对白节奏，给出两套【有真实剪辑或调度差异】的可执行拍法方案（schemeA 与 schemeB）。\n"
            "核心要求：\n"
            "1. 两套方案必须在切点时机、声画关系（如说话人镜内言毕再切 vs 末尾几字走L-cut画外延续提前切听者/第三方/道具）、景别机位角度或运镜调度上有实质区别。\n"
            "2. 必须清楚写出每套方案的 attention_focus（把观众注意力放在哪里）和 cut_rationale（关键切点为什么落在那里）。\n"
            "3. 务必在每镜保留对应的 source_shot_id（取自传入的 shot_id，新增插镜可为 null）。若某镜 locked=true，整镜所有字段必须原封不动照抄；若 locked_fields 包含特定字段，那些字段必须完全保留原值；所有已确认的逐字台词（dialogue_items / dialogue_text）与说话人严禁删改或调包。\n"
            "4. 运镜（camera_move）写清从哪里起、经过哪里、最后落在哪里；角度从平视、侧面、过肩、俯视、顶视、仰视中按叙事目的选择。\n"
            "5. 若模型自行新增或拆出原本没有的反应/道具镜，标 is_director_suggestion=true。\n"
            f"6. {FRAMING_RULES_PROMPT_BLOCK}\n"
            "7. 用 shoot_target（拍谁或拍哪里）、subject_action、cut_in（在哪一刻切）、audience_gain（观众会多看懂什么）与 director_note（景别理由）让卡片与精修字段直接对齐。跨段硬切同主体时，按前段落幅和后段起幅核对景别；连续运镜按原动作节拍。\n"
            "只输出 JSON：\n"
            "{\n"
            '  "schemeA": {\n'
            '    "scheme_name": "方案A｜...",\n'
            '    "attention_focus": "...",\n'
            '    "cut_rationale": "...",\n'
            '    "shots": [ { "source_shot_id":"原shot_id或null", "shot_code":"01", "is_director_suggestion":false, "source_quote":"...", "shoot_target":"...", "retention_mode":"留原镜|换景别|新增一镜", "visible_change":"", "subject_action":"...", "shot_size":"全景|中远景|中景|中近景|近景|特写|大特写", "camera_position":"...", "angle":"...", "camera_move":"...", "sound_type":"...", "voiceover_covered":false, "dialogue_speaker":"...", "dialogue_text":"...", "dialogue_items":[{"speaker":"...","text":"...","sound_type":"画内对白"}], "audio_bridge":"...", "cut_in":"...", "cut_out":"...", "estimated_duration_sec":3.0, "audience_gain":"...", "director_note":"..." } ]\n'
            "  },\n"
            '  "schemeB": { "scheme_name": "方案B｜...", "attention_focus": "...", "cut_rationale": "...", "shots": [...] }\n'
            "}"
        )

        shots_payload = []
        for idx, sh in enumerate(current_shots):
            shots_payload.append({
                "index": idx,
                "shot_id": sh.get("id"),
                "shot_code": sh.get("shot_code"),
                "source_origin": sh.get("source_origin"),
                "locked": bool(sh.get("locked")),
                "locked_fields": sh.get("locked_fields") or [],
                "subject_action": sh.get("subject_action"),
                "shot_size": sh.get("shot_size"),
                "start_subject": sh.get("start_subject"),
                "end_subject": sh.get("end_subject"),
                "in_frame_characters": sh.get("in_frame_characters") or [],
                "off_frame_characters": sh.get("off_frame_characters") or [],
                "camera_position": sh.get("camera_position"),
                "angle": sh.get("angle"),
                "camera_move": sh.get("camera_move"),
                "sound_type": sh.get("sound_type"),
                "dialogue_speaker": sh.get("dialogue_speaker"),
                "dialogue_text": sh.get("dialogue_text"),
                "dialogue_items": _shot_dialogue_items(sh),
                "audio_bridge": sh.get("audio_bridge"),
                "cut_in": sh.get("cut_in"),
                "cut_out": sh.get("cut_out"),
                "estimated_duration_sec": sh.get("estimated_duration_sec"),
            })

        user_prompt = (
            f"前段镜头上下文：{prev_context or '无'}\n"
            f"后段镜头上下文：{next_context or '无'}\n"
            f"导演额外要求：{director_hint or '无'}\n\n"
            f"【本段完整原文】\n{segment.get('source_text', '')}\n\n"
            f"【逐字台词表（严禁改字或改说话人）】\n{json.dumps(segment.get('dialogue_lines') or [], ensure_ascii=False)}\n\n"
            f"【当前镜头与锁定状态（含稳定 shot_id）】\n{json.dumps(shots_payload, ensure_ascii=False, indent=2)}\n\n"
            "请生成两套有实质差异的可执行拍法（只输出 JSON）："
        )
        data, meta = self.chat_json(system_prompt, user_prompt)
        if not data.get("schemeA") or not data.get("schemeB"):
            raise LLMError("模型未同时返回 schemeA 与 schemeB。", status_code=502, detail=json.dumps(data, ensure_ascii=False)[:300])

        scheme_a = enforce_locks_on_scheme(data["schemeA"], current_shots, preserve_dialogue=True)
        scheme_b = enforce_locks_on_scheme(data["schemeB"], current_shots, preserve_dialogue=True)
        result = {
            "activeScheme": (segment.get("candidate_plans") or {}).get("activeScheme") or "A",
            "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
            "modelUsed": meta["model"],
            "schemeA": scheme_a,
            "schemeB": scheme_b,
        }
        return result, meta


def _copy_shot_as_locked_or_kept(cur: dict) -> dict:
    kept = {k: cur.get(k) for k in LOCKABLE_FIELDS}
    kept["id"] = cur.get("id")
    kept["source_shot_id"] = cur.get("id")
    kept["source_origin"] = cur.get("source_origin", "manual")
    kept["is_director_suggestion"] = bool(cur.get("is_director_suggestion", False))
    kept["source_quote"] = cur.get("source_quote", "")
    kept["locked"] = bool(cur.get("locked"))
    kept["locked_fields"] = list(cur.get("locked_fields") or [])
    kept["dialogue_items"] = _shot_dialogue_items(cur)
    return kept


def enforce_locks_on_scheme(scheme: dict, current_shots: list[dict], preserve_dialogue: bool = True) -> dict:
    """Match shots by stable shot_id (never blindly by array index), guarantee locks and verbatim dialogue."""
    proposed = list(scheme.get("shots") or [])
    by_id = {sh["id"]: sh for sh in current_shots if sh.get("id")}
    matched_cur_ids: set[str] = set()
    merged_shots: list[dict] = []

    # Build fallback unique-code index only for shots without explicit source_shot_id
    by_code: dict[str, dict] = {}
    dup_codes: set[str] = set()
    for sh in current_shots:
        c = str(sh.get("shot_code") or "").strip()
        if c in by_code:
            dup_codes.add(c)
        else:
            by_code[c] = sh

    for idx, prop in enumerate(proposed):
        cur = None
        sid = prop.get("source_shot_id") or prop.get("id")
        if sid and sid in by_id and sid not in matched_cur_ids:
            cur = by_id[sid]
        else:
            pcode = str(prop.get("shot_code") or "").strip()
            if pcode and pcode not in dup_codes and pcode in by_code and by_code[pcode]["id"] not in matched_cur_ids:
                cur = by_code[pcode]
            elif idx < len(current_shots) and current_shots[idx]["id"] not in matched_cur_ids and not prop.get("is_director_suggestion"):
                cur = current_shots[idx]

        if cur:
            matched_cur_ids.add(cur["id"])
            if cur.get("locked"):
                merged_shots.append(_copy_shot_as_locked_or_kept(cur))
                continue

        cur_items = _shot_dialogue_items(cur) if cur else []
        prop_items = _shot_dialogue_items(prop)

        out = {
            "id": cur["id"] if cur else None,
            "source_shot_id": cur["id"] if cur else None,
            "shot_code": str(prop.get("shot_code") or (cur.get("shot_code") if cur else f"{idx + 1:02d}")),
            "source_origin": prop.get("source_origin") or (cur.get("source_origin") if cur else "plan_adopted"),
            "is_director_suggestion": bool(prop.get("is_director_suggestion", cur is None)),
            "source_quote": prop.get("source_quote") or (cur.get("source_quote") if cur else ""),
            "shoot_target": prop.get("shoot_target") or (cur.get("start_subject") if cur else "") or "",
            "retention_mode": prop.get("retention_mode") or ("新增一镜" if cur is None else ""),
            "visible_change": prop.get("visible_change") or "",
            "subject_action": prop.get("subject_action") or (cur.get("subject_action") if cur else ""),
            "shot_size": prop.get("shot_size") or "中近景",
            "start_shot_size": cur.get("start_shot_size", "") if cur else (prop.get("start_shot_size") or ""),
            "end_shot_size": cur.get("end_shot_size", "") if cur else (prop.get("end_shot_size") or ""),
            "camera_position": prop.get("camera_position") or "常规轴线机位",
            "angle": prop.get("angle") or "平视",
            "camera_move": prop.get("camera_move") or "固定机位",
            "lighting": prop.get("lighting") if prop.get("lighting") is not None else (cur.get("lighting", "") if cur else ""),
            "focus_depth": prop.get("focus_depth") if prop.get("focus_depth") is not None else (cur.get("focus_depth", "") if cur else ""),
            "sound_type": prop.get("sound_type") or (cur.get("sound_type") if cur else "画内对白"),
            "dialogue_speaker": prop.get("dialogue_speaker") if prop.get("dialogue_speaker") is not None else (cur.get("dialogue_speaker") if cur else ""),
            "dialogue_text": prop.get("dialogue_text") if prop.get("dialogue_text") is not None else (cur.get("dialogue_text") if cur else ""),
            "dialogue_items": prop_items,
            "audio_bridge": prop.get("audio_bridge") or "本镜说完硬切",
            "cut_in": prop.get("cut_in") or "",
            "cut_out": prop.get("cut_out") or "",
            "estimated_duration_sec": float(prop.get("estimated_duration_sec") if prop.get("estimated_duration_sec") is not None else estimate_duration_by_text(prop.get("dialogue_text", ""))),
            "is_empty_shot": bool(prop.get("is_empty_shot", cur.get("is_empty_shot", False) if cur else False)),
            "voiceover_covered": bool(prop.get("voiceover_covered", cur.get("voiceover_covered", False) if cur else False)),
            "covered_by_shot_id": str(prop.get("covered_by_shot_id") or (cur.get("covered_by_shot_id", "") if cur else "")),
            "empty_shot_sec": float(prop.get("empty_shot_sec") if prop.get("empty_shot_sec") is not None else (cur.get("empty_shot_sec", 1.0) if cur else 1.0)),
            "extra_action_sec": float(prop.get("extra_action_sec") if prop.get("extra_action_sec") is not None else (cur.get("extra_action_sec", 0.0) if cur else 0.0)),
            "measured_audio_sec": cur.get("measured_audio_sec") if cur else prop.get("measured_audio_sec"),
            "legacy_duration_sec": cur.get("legacy_duration_sec") if cur else prop.get("legacy_duration_sec"),
            "start_subject": prop.get("start_subject") or "",
            "end_subject": prop.get("end_subject") or "",
            "in_frame_characters": list(prop.get("in_frame_characters") or []),
            "off_frame_characters": list(prop.get("off_frame_characters") or []),
            "foreground_status": prop.get("foreground_status") or "unconfirmed",
            "foreground_characters": list(prop.get("foreground_characters") or []),
            "eyelines": list(prop.get("eyelines") or []),
            "entry_mode": prop.get("entry_mode") or "cut",
            "timeline_beats": list(prop.get("timeline_beats") or []),
            "reference_usage": prop.get("reference_usage") or "",
            "composition_recheck_needed": False,
            "composition_recheck_reason": "",
            "audience_gain": prop.get("audience_gain") or (cur.get("audience_gain", "") if cur else ""),
            "director_note": prop.get("director_note") or (cur.get("director_note", "") if cur else ""),
            "locked": False,
            "locked_fields": list(cur.get("locked_fields") or []) if cur else [],
        }

        if cur:
            # Preserve filled composition by shot_id when adopting a plan, and flag if camera/size changed;
            # if cur's composition was still unconfirmed, keep any newly proposed composition from the scheme!
            cur_unconfirmed = is_shot_composition_unconfirmed(cur) and not (cur.get("start_subject") or cur.get("end_subject"))
            if not cur_unconfirmed:
                for cf in COMPOSITION_FIELDS:
                    if cf in cur:
                        val = cur.get(cf)
                        out[cf] = list(val) if isinstance(val, list) else val
            recheck, recheck_reason = check_plan_composition_recheck(cur, out)
            if recheck:
                out["composition_recheck_needed"] = True
                out["composition_recheck_reason"] = recheck_reason
            # Enforce locked fields
            for field in (cur.get("locked_fields") or []):
                if field in LOCKABLE_FIELDS:
                    out[field] = cur.get(field)
                if field in ("dialogue_text", "dialogue_speaker", "sound_type"):
                    out["dialogue_items"] = cur_items
            # Preserve confirmed speakers & verbatim dialogue unless valid cross-shot split
            if preserve_dialogue and cur_items:
                cur_norm = "".join(_norm_ws(it["text"]) for it in cur_items)
                prop_norm = "".join(_norm_ws(it["text"]) for it in prop_items)
                cur_speakers = [it["speaker"] for it in cur_items if it["speaker"]]
                prop_speakers = [it["speaker"] for it in prop_items if it["speaker"]]
                # Also allow valid split where all words of cur_norm appear across proposed shots with matching speaker
                all_prop_for_sp = "".join(
                    _norm_ws(it["text"])
                    for ps in proposed
                    for it in _shot_dialogue_items(ps)
                    if not cur_speakers or it["speaker"] in cur_speakers
                )
                is_valid_split = bool(prop_norm) and (prop_norm in cur_norm) and (cur_norm in all_prop_for_sp)
                if not is_valid_split and (prop_norm != cur_norm or prop_speakers != cur_speakers):
                    out["dialogue_items"] = cur_items
                    out["dialogue_speaker"] = cur.get("dialogue_speaker") or ""
                    out["dialogue_text"] = cur.get("dialogue_text") or ""
                    out["sound_type"] = cur.get("sound_type") or out["sound_type"]

        merged_shots.append(out)

    # Guarantee any unmatched locked shots or adopted supplements from current_shots are NEVER dropped!
    for cur_idx, cur in enumerate(current_shots):
        if cur["id"] in matched_cur_ids:
            continue
        if cur.get("locked") or cur.get("locked_fields") or cur.get("source_origin") == "supplement_adopted" or cur.get("dialogue_text"):
            insert_pos = min(cur_idx, len(merged_shots))
            merged_shots.insert(insert_pos, _copy_shot_as_locked_or_kept(cur))

    return {
        "scheme_name": scheme.get("scheme_name") or "候选拍法",
        "attention_focus": scheme.get("attention_focus") or "",
        "cut_rationale": scheme.get("cut_rationale") or "",
        "shots": merged_shots,
    }


def generate_offline_candidate_plans(
    segment: dict,
    prev_context: str = "",
    next_context: str = "",
    director_hint: str = "",
) -> dict:
    """Deterministic local dual-scheme builder applying the 5 framing & cut rules."""
    return build_offline_dual_plans(
        segment,
        prev_context=prev_context,
        next_context=next_context,
        director_hint=director_hint,
        enforce_locks_fn=enforce_locks_on_scheme,
        copy_kept_fn=_copy_shot_as_locked_or_kept,
        shot_dialogue_items_fn=_shot_dialogue_items,
    )


def _extract_json_object(raw_text: str) -> dict | None:
    text = (raw_text or "").strip()
    fence_m = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if fence_m:
        text = fence_m.group(1).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None
