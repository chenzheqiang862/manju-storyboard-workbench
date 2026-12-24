import copy
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from backend.storyboard_audit import audit_segment, model_review_context, validate_model_findings
from server import WorkbenchApp, make_handler


def shot(ident, **kwargs):
    return {"id": ident, "shot_code": ident, "subject_action": "人物停住", "estimated_duration_sec": 2,
            "in_frame_characters": [{"name": "甲"}], **kwargs}


def segment(*shots, **kwargs):
    return {"id": "s1", "timing_mode": "legacy", "shots": list(shots), **kwargs}


def codes(result):
    return {f["code"] for f in result["findings"]}


class AuditTests(unittest.TestCase):
    def test_read_only_timing_and_locked_shot(self):
        sh = shot("01", estimated_duration_sec=1, dialogue_text="这段台词至少应该给出足够的时间", locked=True,
                  timeline_beats=[{"time_mark": "2.5", "event": "放下杯子"}])
        seg = segment(sh)
        before = copy.deepcopy(seg)
        r = audit_segment(seg, duration=1)
        self.assertTrue({"voice_over_target", "voice_over_shot", "beat_outside_shot"} <= codes(r))
        self.assertTrue(next(f for f in r["findings"] if f["code"] == "voice_over_shot")["locked"])
        self.assertEqual(seg, before)

    def test_timing_explicit_source_and_dialogue_budget(self):
        source = '0—1秒｜对白\n甲：“这段对白不可能在一秒钟全部说完。”\n1—3秒｜停顿\n甲放下杯子。'
        r = audit_segment(segment(source_text=source), duration=2)
        self.assertEqual(r["timing"]["source_duration"], 3)
        self.assertIn("source_target_mismatch", codes(r))
        self.assertIn("source_phase_voice_over", codes(r))
        self.assertTrue(any(f["code"] == "no_shots" for f in r["findings"]))

    def test_continuous_join_and_hard_cut_are_distinct(self):
        a = shot("01")
        b = shot("02", entry_mode="continuous", in_frame_characters=[], off_frame_characters=[{"name": "甲"}])
        self.assertIn("continuous_visibility_jump", codes(audit_segment(segment(a, b))))
        b["entry_mode"] = "cut"
        self.assertNotIn("continuous_visibility_jump", codes(audit_segment(segment(a, b))))
        b["entry_mode"] = "continuous"
        self.assertIn("cross_segment_visibility_jump", codes(audit_segment(segment(b), previous=segment(a, id="prev"))))

    def test_conflicting_visibility_and_no_unfounded_error(self):
        a = shot("01", off_frame_characters=[{"name": "甲"}])
        finding = next(f for f in audit_segment(segment(a))["findings"] if f["code"] == "both_in_and_off_frame")
        self.assertEqual(finding["severity"], "error")
        unknown = shot("02", in_frame_characters=[])
        r = audit_segment(segment(unknown))
        self.assertIn("composition_unknown", codes(r))
        self.assertEqual(r["counts"]["error"], 0)

    def test_text_cues_are_review_only_and_explicit_explanations_are_respected(self):
        ambiguous = segment(source_text="甲挡在乙身前。乙中箭倒下。甲猛然睁眼。")
        r = audit_segment(ambiguous)
        self.assertTrue({"protect_injury_cue", "time_reset_cue"} <= codes(r))
        self.assertTrue(all(f["severity"] == "review" for f in r["findings"]))
        clarified = segment(source_text="甲挡在乙身前。箭从侧后方空隙漏过，乙中箭倒下。字幕：一切开始之前。甲猛然睁眼。")
        self.assertFalse({"protect_injury_cue", "time_reset_cue"} & codes(audit_segment(clarified)))

    def test_dialogue_binding_and_continuation(self):
        line = {"id": "l1", "speaker": "甲", "text": "请你等一下。", "type": "画内对白"}
        a = shot("01", dialogue_items=[{"line_id": "l1", "speaker": "甲", "text": "请你", "counts_for_timing": True}])
        b = shot("02", dialogue_items=[{"line_id": "l1", "speaker": "甲", "text": "等一下。", "counts_for_timing": True},
                                          {"line_id": "l1", "speaker": "甲", "text": "请你等一下。", "counts_for_timing": False}])
        self.assertNotIn("dialogue_mismatch", codes(audit_segment(segment(a,b,dialogue_lines=[line]))))
        b["dialogue_items"][0]["text"] = "别等了。"
        self.assertIn("dialogue_mismatch", codes(audit_segment(segment(a,b,dialogue_lines=[line]))))

    def test_model_requires_real_evidence_and_current_shot(self):
        seg = segment(shot("01", subject_action="甲将剑放下"), source_text="甲将剑放下。")
        evidence = model_review_context(seg)
        good = {"category":"连续性", "title":"核对道具", "message":"核对下一镜道具状态", "suggestion":"确认持有人", "shot_id":"01", "evidence":[{"key":"source", "quote":"甲将剑放下"}], "severity":"error"}
        r = validate_model_findings([good, {**good, "evidence":[{"key":"source","quote":"凭空出现"}]}, {**good, "shot_id":"not-real"}, {**good, "category":[]}, good], seg, evidence)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["severity"], "review")
        self.assertEqual(r[0]["shot_id"], "01")


class AuditAPITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = WorkbenchApp(temp.name, str(Path(temp.name) / "test-config.json"))
        p = self.app.db.create_project("审查测试")
        ep = self.app.db.create_episode(p["id"], "1", "测试")
        self.seg = self.app.db.create_segment(ep["id"], "01", "审查", source_text="甲将剑放下。")
        self.shot = self.app.db.create_shot(self.seg["id"], {"shot_code":"01", "subject_action":"甲将剑放下", "locked":True})
        self.payload = {"project_id":p["id"], "segment_id":self.seg["id"]}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        def cleanup():
            self.server.shutdown(); self.server.server_close(); thread.join(timeout=2)
        self.addCleanup(cleanup)

    def request(self, **kwargs):
        req = Request(f"http://127.0.0.1:{self.server.server_port}/api/storyboard-audit", data=json.dumps(self.payload | kwargs).encode(), headers={"Content-Type":"application/json"})
        with urlopen(req, timeout=10) as response:
            return json.load(response)

    def test_local_and_model_do_not_change_database(self):
        before = self.app.db.get_segment(self.seg["id"])
        with patch.object(self.app.llm, "chat_json") as mocked:
            r = self.request()
            self.assertEqual(r["mode"], "local")
            self.assertTrue(mocked.call_count == 0)
        output = {"findings":[{"category":"连续性", "title":"道具核对", "message":"确认剑的位置", "suggestion":"检查连续镜头", "shot_id":self.shot["id"], "evidence":[{"key":"source", "quote":"甲将剑放下"}]}]}
        with patch.object(self.app.llm, "chat_json", return_value=(output,{"model":"mock"})) as mocked:
            r = self.request(mode="model", confirm_model_transfer=True)
            self.assertTrue(r["model_reviewed"])
            self.assertEqual(r["model_findings"][0]["shot_id"], self.shot["id"])
            self.assertIn("甲将剑放下", mocked.call_args.args[1])
        self.assertEqual(before, self.app.db.get_segment(self.seg["id"]))

    def test_invalid_target_or_mode_or_missing_project(self):
        with patch.object(self.app.llm,"chat_json") as mocked:
            for options, status in [({"mode":"model"},400), ({"duration":0},400), ({"mode":"bad"},400), ({"project_id":"missing"},404)]:
                with self.subTest(options=options), self.assertRaises(HTTPError) as cm:
                    self.request(**options)
                self.assertEqual(cm.exception.code,status)
                cm.exception.close()
            self.assertEqual(mocked.call_count, 0)


if __name__ == "__main__":
    unittest.main()
