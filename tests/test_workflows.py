import tempfile
import unittest
from pathlib import Path

from backend.db import WorkbenchDB
from backend.llm_client import enforce_locks_on_scheme
from backend.parser import export_project_markdown


class StoryboardWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "workbench.db")
        self.db = WorkbenchDB(self.path)
        self.project = self.db.create_project("Test story")
        self.episode = self.db.create_episode(self.project["id"], "1", "Episode")
        self.segment = self.db.create_segment(self.episode["id"], "01", "Scene")
        self.shot = self.db.create_shot(self.segment["id"], {
            "shot_code": "01",
            "subject_action": "A lantern glows",
            "dialogue_speaker": "A",
            "dialogue_text": "Stay here.",
        })

    def test_edit_and_lock_survive_reopening(self):
        self.db.update_shot(self.shot["id"], {"subject_action": "The lantern flickers", "locked": True})
        tree = WorkbenchDB(self.path).get_project_tree(self.project["id"])
        shot = tree["episodes"][0]["segments"][0]["shots"][0]
        self.assertEqual(shot["subject_action"], "The lantern flickers")
        self.assertTrue(shot["locked"])
        self.assertEqual(shot["dialogue_text"], "Stay here.")

    def test_locked_shot_rejects_rewritten_action_and_dialogue(self):
        locked = self.db.update_shot(self.shot["id"], {"locked": True})
        candidate = {"shots": [{"source_shot_id": locked["id"], "subject_action": "Wrong action", "dialogue_text": "Wrong line"}]}
        result = enforce_locks_on_scheme(candidate, [locked])["shots"][0]
        self.assertEqual(result["subject_action"], "A lantern glows")
        self.assertEqual(result["dialogue_text"], "Stay here.")

    def test_search_and_export_preserve_shot(self):
        hits = self.db.search_in_project(self.project["id"], "lantern")
        self.assertTrue(any(hit["shot_id"] == self.shot["id"] for hit in hits))
        markdown = export_project_markdown(self.db.get_project_tree(self.project["id"]))
        self.assertIn("A lantern glows", markdown)
        self.assertIn("Stay here.", markdown)


if __name__ == "__main__":
    unittest.main()
