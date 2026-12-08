import importlib.util
import tempfile
import unittest
from pathlib import Path

from scoreleak.demo import seed_demo_store
from scoreleak.store import Store

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestDemoAndPrivacyGate(unittest.TestCase):
    def test_seeded_lsat_and_gre_demos_populate_cleanly(self):
        for exam_id in ("lsat", "gre"):
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(Path(tmp), db_name=f"{exam_id}.db")
                dash = seed_demo_store(store, exam_id=exam_id)
                self.assertEqual(dash["exam"]["id"], exam_id)
                self.assertTrue(dash["profile"]["is_sample"])
                self.assertGreaterEqual(dash["headline"]["total_answered"], 200)
                self.assertGreaterEqual(len(dash["sittings"]["stitched_tests"]), 1)
                self.assertGreater(len(dash["causes"]), 0)
                self.assertGreater(len(dash["coach_notes"]), 0)
                verdicts = {r["verdict"] for r in dash["difficulty_adjusted_types"]}
                self.assertIn("real_leak", verdicts)

    def test_repo_passes_privacy_leak_check(self):
        spec = importlib.util.spec_from_file_location("check_leaks", REPO_ROOT / "scripts" / "check_leaks.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        issues = mod.scan_repo(REPO_ROOT)
        self.assertEqual(issues, [], f"Leak check found issues: {issues}")


if __name__ == "__main__":
    unittest.main()
