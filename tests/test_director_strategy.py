import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from backend.director_strategy import BY_ID, build_strategy_hint, recommend, resolve_strategy_selection, timed_sections
from server import WorkbenchApp, make_handler

# Synthetic, anonymized regression fixture; no user's unreleased script in Git.
TIMED_SAMPLE = """**0—5秒｜雪原死局**
狂风卷着雪，残破军旗立在远处。敌军围拢，甲挡在乙身前。
**5—12秒｜盲区遇难**
乙栽倒，甲抱住乙。乙气声断续，手骤然失力。
**12—22秒｜一步不退**
甲不退反进，硬挨重击，双膝落地，仍死死拽住物件。
**22—24秒｜时间切断**
纯黑。黑场字幕：一切开始之前。
**24—28秒｜硬切新场景**
掌柜笑眯眯，甲惊慌地喊：“等会儿！”定格。
"""

class DirectorStrategyTests(unittest.TestCase):
    def test_opening_has_five_distinct_strategies(self):
        result = recommend({"title": "神秘失踪", "source_text": "他醒来，发现同伴不见了。"},
                           index=0, count=3)
        self.assertEqual(result["stage"], "opening")
        self.assertEqual(result["recommendations"][0]["id"], "hook_question")
        self.assertEqual(len(result["recommendations"]), 5)
        self.assertTrue(result["recommendations"][0]["evidence"])

    def test_manual_stage_and_scene_override_and_rank_differently(self):
        segment = {"title": "搜寻物资", "source_text": "她推开废弃超市，翻找货架。"}
        exploration = recommend(segment, index=0, count=1, stage="development", scene="exploration")
        dialogue = recommend(segment, index=0, count=1, stage="development", scene="dialogue")
        end = recommend(segment, index=0, count=1, stage="ending", scene="emotion")
        self.assertEqual(exploration["recommendations"][0]["id"], "explore_risk")
        self.assertEqual(dialogue["recommendations"][0]["id"], "dialogue_subtext")
        self.assertEqual(end["recommendations"][0]["id"], "ending_resolution")

    def test_position_without_source_does_not_claim_scene(self):
        result = recommend({}, index=2, count=3)
        self.assertEqual(result["stage"], "ending")
        self.assertIsNone(result["scene"])
        self.assertFalse(result["has_scene_match"])
        self.assertTrue(all(not r["evidence"] for r in result["recommendations"]))

    def test_timeline_bounds_and_non_mutating_recommendation(self):
        segment = {"title": "对峙", "shots": [{"dialogue_text": "保持原台词" * 40, "locked": True}]}
        before = json.dumps(segment, ensure_ascii=False)
        for duration in (0.5, 0.6, 1, 2, 4, 5, 15, 15.5, 17, 90):
            result = recommend(segment, index=1, count=3, duration=duration)
            for rec in result["recommendations"]:
                beats = rec["beats"]
                self.assertEqual(beats[0]["start"], 0)
                self.assertEqual(beats[-1]["end"], duration)
                self.assertTrue(all(b["end"] > b["start"] for b in beats))
                self.assertTrue(all(round(b["end"] - b["start"], 1) >= 0.5 for b in beats))
                self.assertTrue(all(a["end"] == b["start"] for a, b in zip(beats, beats[1:])))
        self.assertGreater(result["voice_seconds"], 15)
        self.assertEqual(json.dumps(segment, ensure_ascii=False), before)

    def test_invalid_parameters_and_preservation_hint(self):
        for duration in (0, 0.4, 91, 15.55, True, "15", None, float("nan"), float("inf")):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                recommend({}, index=0, count=1, duration=duration)
        with self.assertRaises(ValueError):
            recommend({}, index=0, count=1, stage="unknown")
        with self.assertRaises(ValueError):
            build_strategy_hint("unknown", 15)
        for strategy_id in BY_ID:
            hint = build_strategy_hint(strategy_id, 15)
            self.assertIn("不改台词", hint)
            self.assertIn("目标15秒", hint)

    def test_timed_composite_preserves_five_boundaries_and_different_emotions(self):
        seg = {"title": "倒叙序章", "source_text": TIMED_SAMPLE}
        r = recommend(seg, index=0, count=1, duration=28)
        first = r["recommendations"][0]
        self.assertEqual(first["id"], "timed_sequence")
        self.assertEqual(r["source_duration"], 28)
        self.assertEqual([p["strategy_id"] for p in r["emotion_path"]],
                         ["hook_scale_conflict", "climax_loss", "climax_action_emotion",
                          "transition_flashback", "transition_comedy"])
        self.assertTrue(all(p["matched"] for p in r["emotion_path"]))
        self.assertEqual([(p["start"], p["end"]) for p in r["emotion_path"]],
                         [(0, 5), (5, 12), (12, 22), (22, 24), (24, 28)])
        self.assertEqual(len({p["emotion"] for p in r["emotion_path"]}), 5)
        self.assertTrue(all(a["end"] == b["start"] for a, b in zip(first["beats"], first["beats"][1:])))
        self.assertTrue(all(round(b["end"] - b["start"], 1) >= 0.5 for b in first["beats"]))
        self.assertEqual(first["beats"][0]["start"], 0)
        self.assertEqual(first["beats"][-1]["end"], 28)

    def test_timed_source_mismatch_and_manual_override(self):
        segment = {"source_text": TIMED_SAMPLE}
        r = recommend(segment, index=0, count=1, duration=15)
        self.assertEqual(r["source_duration"], 28)
        self.assertNotIn("timed_sequence", [p["id"] for p in r["recommendations"]])
        explicit = recommend(segment, index=0, count=1, duration=28, stage="development", scene="dialogue")
        self.assertNotIn("timed_sequence", [p["id"] for p in explicit["recommendations"]])
        with self.assertRaises(ValueError):
            resolve_strategy_selection("timed_sequence", 15, segment)
        self.assertEqual(timed_sections("0—2秒｜甲\n内容\n3—5秒｜乙\n内容"), [])
        self.assertEqual(timed_sections("0—0.2秒｜甲\n内容\n0.2—1秒｜乙\n内容"), [])

    def test_combination_uses_one_main_timeline(self):
        segment = {"source_text": TIMED_SAMPLE}
        hint, meta = resolve_strategy_selection("timed_sequence", 28, segment, ["hook_question", "hook_conflict"])
        self.assertIn("22.0–24.0秒", hint)
        self.assertIn("不另外占用完整时长", hint)
        self.assertEqual(len(meta["auxiliary"]), 2)
        self.assertEqual(meta["duration"], 28)
        for auxiliaries in (["hook_question", "hook_question"], ["bad"], "hook_question", ["hook_world"] * 3):
            with self.assertRaises(ValueError):
                resolve_strategy_selection("timed_sequence", 28, segment, auxiliaries)


class StrategyAPITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = WorkbenchApp(temp.name, str(Path(temp.name) / "test-config.json"))
        self.project = self.app.db.create_project("策略测试")
        ep = self.app.db.create_episode(self.project["id"], "1", "开场")
        self.segment = self.app.db.create_segment(ep["id"], "01", "神秘失踪", source_text="他醒来，发现同伴不见了。")
        self.shot = self.app.db.create_shot(self.segment["id"], {
            "shot_code": "01", "subject_action": "他醒来", "dialogue_speaker": "他",
            "dialogue_text": "你在哪？", "locked": True,
        })
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        def cleanup():
            self.server.shutdown()
            self.server.server_close()
            thread.join(timeout=2)
        self.addCleanup(cleanup)

    def request(self, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = Request(f"http://127.0.0.1:{self.server.server_port}{path}", data=data,
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    def base(self):
        return {"project_id": self.project["id"], "segment_id": self.segment["id"]}

    def test_catalog_and_recommendation_preserve_database(self):
        original = self.app.db.get_segment(self.segment["id"])
        catalog = self.request("/api/director-strategy/catalog")
        self.assertTrue(catalog["stages"])
        result = self.request("/api/director-strategy/recommend", self.base())
        self.assertEqual(result["recommendations"][0]["id"], "hook_question")
        current = self.app.db.get_segment(self.segment["id"])
        self.assertEqual(original, current)
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/director-strategy/recommend", self.base() | {"duration": 0})
        self.assertEqual(cm.exception.code, 400)
        cm.exception.close()
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/director-strategy/recommend", self.base() | {"project_id": "missing"})
        self.assertEqual(cm.exception.code, 404)
        cm.exception.close()

    def test_offline_selected_strategy_keeps_locked_shot(self):
        before = self.app.db.get_segment(self.segment["id"])
        response = self.request("/api/ai/generate-plans", self.base() | {
            "offline": True, "strategy_id": "hook_question", "strategy_duration": 15,
        })
        segment = response["segment"]
        plans = segment["candidate_plans"]
        self.assertEqual(plans["directorStrategy"]["id"], "hook_question")
        self.assertEqual(plans["directorStrategy"]["mode"], "local_hint")
        for key in ("schemeA", "schemeB"):
            candidate = next(sh for sh in plans[key]["shots"] if sh["source_shot_id"] == self.shot["id"])
            self.assertEqual(candidate["dialogue_text"], "你在哪？")
            self.assertEqual(candidate["subject_action"], "他醒来")
        self.assertEqual(before["shots"], segment["shots"])
        self.assertEqual(before["source_text"], segment["source_text"])
        self.assertEqual(self.app.db.get_segment(self.segment["id"])["candidate_plans"]["directorStrategy"],
                         plans["directorStrategy"])

    def test_ai_connector_receives_strategy_and_custom_note_without_network(self):
        with patch.object(self.app.llm, "generate_dual_plans", return_value=({"schemeA": {}, "schemeB": {}}, {})) as mocked:
            result = self.request("/api/ai/generate-plans", self.base() | {
                "strategy_id": "hook_world", "strategy_duration": 12, "director_hint": "保持主体连贯",
            })
            hint = mocked.call_args.kwargs["director_hint"]
            self.assertIn("世界观震撼型开场", hint)
            self.assertIn("目标12秒", hint)
            self.assertIn("保持主体连贯", hint)
            self.assertEqual(result["segment"]["candidate_plans"]["directorStrategy"]["mode"], "ai_hint")

    def test_timed_and_auxiliary_strategy_api_with_mock_model(self):
        self.app.db.update_segment(self.segment["id"], {"source_text": TIMED_SAMPLE})
        before = self.app.db.get_segment(self.segment["id"])
        r = self.request("/api/director-strategy/recommend", self.base() | {"duration": 28})
        self.assertEqual(r["recommendations"][0]["id"], "timed_sequence")
        self.assertEqual(before, self.app.db.get_segment(self.segment["id"]))
        with patch.object(self.app.llm, "generate_dual_plans", return_value=({"schemeA": {}, "schemeB": {}}, {})) as mocked:
            result = self.request("/api/ai/generate-plans", self.base() | {
                "strategy_id": "timed_sequence", "strategy_duration": 28, "strategy_auxiliary_ids": ["hook_question"],
            })
            self.assertIn("悲喜反差", mocked.call_args.kwargs["director_hint"])
            self.assertIn("辅助导演策略", mocked.call_args.kwargs["director_hint"])
            self.assertEqual(result["segment"]["candidate_plans"]["directorStrategy"]["auxiliary"][0]["id"], "hook_question")
            self.assertEqual(before["shots"], result["segment"]["shots"])


if __name__ == "__main__":
    unittest.main()
