import json
import base64
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.db import WorkbenchDB
from backend.production import ProductionConflict, ProductionStore, empty_workspace, normalize_workspace
from server import WorkbenchApp, ExclusiveThreadingHTTPServer, make_handler


class ProductionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / "workbench.db")
        self.db = WorkbenchDB(self.path)
        self.project = self.db.create_project("Production")
        ep = self.db.create_episode(self.project["id"], "1")
        seg = self.db.create_segment(ep["id"], "1")
        self.shot = self.db.create_shot(seg["id"], {"dialogue_text": "Do not change.", "locked": True})
        self.store = ProductionStore(self.db)
        self.pid = self.project["id"]
        self.sid = self.shot["id"]

    def example(self):
        doc = empty_workspace()
        doc["assets"] = [{"id": "person_1", "kind": "character", "name": "Hero"},
                         {"id": "room_1", "kind": "scene", "name": "Room"}]
        doc["shots"][self.sid] = {"camera": {"x": 8.25, "y": 2, "tx": 5, "ty": 4, "lens": 85},
                                 "sceneId": "room_1", "refs": ["person_1"],
                                 "objects": [{"id": "obj_1", "assetId": "person_1", "x": 5, "y": 4, "angle": 90}],
                                 "states": {"person_1": {"start": {"wardrobe": "grey coat"}, "end": {"injury": "bruise"}}},
                                 "attempts": [{"id": "attempt_1", "cost": 3.2, "result": "rejected"}],
                                 "duration": 3.5, "status": "redo"}
        doc["threads"] = [{"id": "thread1", "title": "Hint", "status": "open", "setup": "Episode 1", "payoff": "Episode 5"}]
        return doc

    def test_round_trip_and_locked_original_unchanged(self):
        self.assertEqual(self.store.get(self.pid)["revision"], 0)
        saved = self.store.save(self.pid, 0, self.example())
        self.assertEqual(saved["revision"], 1)
        other = ProductionStore(WorkbenchDB(self.path)).get(self.pid)
        self.assertEqual(saved, other)
        rec = other["workspace"]["shots"][self.sid]
        self.assertEqual(rec["camera"]["x"], 8.25)
        self.assertEqual(rec["camera"]["lens"], 85)
        self.assertEqual(rec["states"]["person_1"]["start"]["wardrobe"], "grey coat")
        shot = self.db.get_shot(self.sid)
        self.assertTrue(shot["locked"])
        self.assertEqual(shot["dialogue_text"], "Do not change.")
        self.assertNotEqual(shot["estimated_duration_sec"], 3.5)

    def test_transform_roundtrip_legacy_and_rotation_keys(self):
        doc = self.example()
        shot = doc["shots"][self.sid]
        shot["camera"].update(yaw=145, roll=-35, pitch=12)
        shot["objects"][0]["elevation"] = 1.25
        cam = dict(x=8, y=2, tx=5, ty=4, height=1.8, pitch=12, lens=35, yaw=145, roll=-35)
        shot["motion"] = [{"time": 0, "camera": cam, "objects": {"obj_1": dict(x=5,y=4,angle=90,elevation=1.25)}}, {"time": 1, "camera": {k:v for k,v in cam.items() if k not in ("yaw","roll")}, "objects": {}}]
        rec = self.store.save(self.pid, 0, doc)["workspace"]["shots"][self.sid]
        self.assertEqual(rec["camera"]["yaw"], 145)
        self.assertEqual(rec["camera"]["roll"], -35)
        self.assertEqual(rec["objects"][0]["elevation"], 1.25)
        self.assertEqual(rec["motion"][0]["camera"]["roll"], -35)
        self.assertEqual(rec["motion"][0]["objects"]["obj_1"]["elevation"], 1.25)
        self.assertIsNone(rec["motion"][1]["camera"]["yaw"])
        self.assertEqual(rec["motion"][1]["camera"]["roll"], 0)

    def test_revision_conflict_preserves_first_save(self):
        first = self.store.save(self.pid, 0, self.example())
        with self.assertRaises(ProductionConflict):
            self.store.save(self.pid, 0, empty_workspace())
        self.assertEqual(self.store.get(self.pid), first)

    def test_project_isolation_unknown_shot_and_deletion(self):
        other = self.db.create_project("Other")
        self.assertEqual(self.store.get(other["id"])["workspace"], empty_workspace())
        with self.assertRaises(ValueError):
            self.store.save(other["id"], 0, self.example())
        self.store.save(self.pid, 0, self.example())
        self.db.delete_project(self.pid)
        self.assertIsNone(self.store.get(self.pid))
        self.assertIsNone(self.store.save(self.pid, 1, self.example()))

    def test_removed_shot_history_retained(self):
        original = self.store.save(self.pid, 0, self.example())
        self.db.delete_shot(self.sid)
        saved = self.store.save(self.pid, original["revision"], original["workspace"])
        self.assertEqual(saved["workspace"]["shots"][self.sid]["attempts"][0]["cost"], 3.2)

    def test_reject_invalid_field_and_references(self):
        mutations = [lambda d: d["shots"][self.sid]["camera"].update(x=999),
                     lambda d: d["shots"][self.sid]["camera"].update(lens=float("nan")),
                     lambda d: d["shots"][self.sid]["objects"][0].update(assetId="missing"),
                     lambda d: d["shots"][self.sid].update(sceneId="person_1"),
                     lambda d: d["assets"][0].update(image="data:image/svg+xml;base64,AAAA"),
                     lambda d: d["assets"][0].update(image="data:image/png;base64,AAAA"),
                     lambda d: d["assets"][0].update(id="__proto__"),
                     lambda d: d["shots"][self.sid]["attempts"][0].update(cost=-1)]
        for mutate in mutations:
            doc = self.example()
            mutate(doc)
            with self.subTest(mutation=mutate):
                with self.assertRaises(ValueError):
                    normalize_workspace(doc)

    def test_smaller_room_defaults_valid(self):
        doc = empty_workspace()
        doc["shots"][self.sid] = {"room": {"width": 2, "depth": 2}}
        self.assertEqual(normalize_workspace(doc)["shots"][self.sid]["camera"]["tx"], 1)

    def test_previs_pose_motion_and_legacy_defaults(self):
        doc = self.example()
        sh = doc["shots"][self.sid]
        sh["objects"][0]["pose"] = [[0, .1, 0] for _ in range(15)]
        cam = {"x": 2, "y": 3, "tx": 4, "ty": 5, "height": 1.6, "pitch": 0, "lens": 35}
        sh["motion"] = [{"time": 1, "camera": cam, "objects": {"obj_1": {"x": 8, "y": 3, "angle": 90, "pose": sh["objects"][0]["pose"]}}},
                        {"time": 0, "camera": cam, "objects": {}}]
        sh["motionEase"] = "smooth"
        sh["motionPath"] = "curve"
        sh["motionTarget"] = "obj_1"
        sh["motionFollow"] = "follow"
        sh["light"] = "night"
        saved = self.store.save(self.pid, 0, doc)["workspace"]["shots"][self.sid]
        self.assertEqual([f["time"] for f in saved["motion"]], [0, 1])
        self.assertEqual(saved["motion"][1]["objects"]["obj_1"]["pose"][0], [0, .1, 0])
        self.assertEqual(saved["light"], "night")
        self.assertEqual(saved["motionPath"], "curve")
        self.assertEqual(saved["motionTarget"], "obj_1")
        self.assertEqual(saved["motionFollow"], "follow")
        self.assertEqual(self.db.get_shot(self.sid)["dialogue_text"], "Do not change.")
        legacy = normalize_workspace(self.example())["shots"][self.sid]
        self.assertEqual(legacy["motion"], [])
        self.assertEqual(legacy["motionPath"], "linear")
        self.assertEqual(legacy["motionFollow"], "none")
        sh["motionTarget"] = "deleted_character"
        self.assertEqual(normalize_workspace(doc)["shots"][self.sid]["motionFollow"], "none")
        self.assertEqual(legacy["light"], "studio")
        sh["motion"][0]["camera"]["lens"] = 999
        with self.assertRaises(ValueError):
            normalize_workspace(doc)

    def test_embedded_glb_asset_and_reject_external_uri(self):
        def glb(meta):
            content = json.dumps(meta).encode()
            content += b" " * ((-len(content)) % 4)
            raw = struct.pack("<4sII", b"glTF", 2, 20 + len(content)) + struct.pack("<I4s", len(content), b"JSON") + content
            return "data:model/gltf-binary;base64," + base64.b64encode(raw).decode()
        doc = self.example()
        doc["assets"].append({"id": "prop_1", "name": "Model", "kind": "prop", "model": glb({"asset": {"version": "2.0"}})})
        self.assertEqual(normalize_workspace(doc)["assets"][-1]["model"], doc["assets"][-1]["model"])
        doc["assets"][-1]["model"] = glb({"asset": {"version": "2.0"}, "images": [{"uri": "https://example.com/texture.png"}]})
        with self.assertRaises(ValueError):
            normalize_workspace(doc)


class ProductionHTTPTests(unittest.TestCase):
    def test_api_roundtrip_and_conflict(self):
        with tempfile.TemporaryDirectory() as folder:
            app = WorkbenchApp(folder, str(Path(folder) / "no-model.json"))
            server = ExclusiveThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                pid = app.db.list_projects()[0]["id"]
                url = f"http://127.0.0.1:{server.server_port}/api/projects/{pid}/production"
                with urlopen(url, timeout=5) as result:
                    self.assertEqual(json.load(result)["revision"], 0)
                request = Request(url, data=json.dumps({"revision": 0, "workspace": empty_workspace()}).encode(), headers={"Content-Type": "application/json"}, method="POST")
                with urlopen(request, timeout=5) as result:
                    self.assertEqual(json.load(result)["revision"], 1)
                with self.assertRaises(HTTPError) as exc:
                    urlopen(request, timeout=5)
                self.assertEqual(exc.exception.code, 409)
                exc.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
