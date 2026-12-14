import tempfile
import unittest
from pathlib import Path

from backend.db import WorkbenchDB
from backend.parser import export_project_markdown


class WorkbenchTest(unittest.TestCase):
    def test_reopen_and_export(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "test.db")
            db = WorkbenchDB(path)
            project = db.create_project("末班车")
            episode = db.create_episode(project["id"], "第1集", "车站")
            segment = db.create_segment(episode["id"], "01", "告别")
            db.create_shot(segment["id"], {"subject_action": "旅客挥手", "shot_code": "01"})
            tree = WorkbenchDB(path).get_project_tree(project["id"])
            self.assertIn("旅客挥手", export_project_markdown(tree))
