import json
import unittest
from unittest.mock import Mock

from backend.sculta_bridge import ScultaBridge, ai_plan, offline_plan, sculta_script, validate_plan
from backend.production import normalize_workspace


class ScultaBridgeTests(unittest.TestCase):
    def test_presets(self):
        for source in ("御书房", "办公室", "酒楼", "街道", "generic", "道具 木椅"):
            p = offline_plan(source, width=10, depth=8, height=3)
            self.assertEqual(validate_plan(p), p)
            self.assertTrue(1 <= len(p["components"]) <= 20)
            for part in p["components"]:
                code = sculta_script(part)
                self.assertTrue(code.startswith('units("m")'))
                self.assertNotIn("load(", code)

    def test_minimal_scene(self):
        p = offline_plan("office",width=2,depth=2,height=2)
        self.assertEqual(p["room"], {"width":2,"depth":2})

    def test_invalid_plan(self):
        p = offline_plan("room")
        for field, value in [("shape",'box); load("secret")'),("width",float("inf")),("x",-2),("color","unknown")]:
            q = json.loads(json.dumps(p))
            q["components"][0][field]=value
            with self.assertRaises(ValueError):
                validate_plan(q)

    def test_ai_only_uses_validated_parameters(self):
        model=Mock()
        p=offline_plan("office")
        model.chat_json.return_value=(p,{})
        self.assertEqual(ai_plan(model,"office",12,8,3),p)
        model.chat_json.return_value=({"script":"load('secret')"},{})
        with self.assertRaises(ValueError):
            ai_plan(model,"office",12,8,3)

    def test_optional_engine_absent(self):
        bridge=ScultaBridge()
        self.assertFalse(bridge.status()["available"])
        with self.assertRaisesRegex(ValueError,"not configured"):
            bridge.build(offline_plan("study"))

    def test_prop_color_persistence(self):
        doc=normalize_workspace({"shots":{"s":{"objects":[{"id":"o","kind":"prop","color":0x994422}]}}})
        self.assertEqual(doc["shots"]["s"]["objects"][0]["color"],0x994422)
        with self.assertRaises(ValueError):
            normalize_workspace({"shots":{"s":{"objects":[{"id":"o","kind":"prop","color":"red"}]}}})
