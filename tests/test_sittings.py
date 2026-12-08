import unittest

from scoreleak.exams import load_exam
from scoreleak.sittings import rebuild_sittings


class TestSittings(unittest.TestCase):
    def _mk(self, sid, sec, start, end, ans_at, ok_list, pt_id=None):
        rows = []
        for idx, ok in enumerate(ok_list):
            rows.append(
                {
                    "id": f"{sid}-q{idx}",
                    "question_id": f"{sid}-q{idx}",
                    "section": sec,
                    "qtype": "lr.weaken" if sec == "lr" else "rc.inference",
                    "difficulty": 2,
                    "session_id": sid,
                    "answered_at": ans_at,
                    "correct": ok,
                    "seconds": 80,
                    "clock": "section",
                    "mode": "full_test" if pt_id else "section",
                    "platform_test_id": pt_id,
                    "session_started_at": start,
                    "session_ended_at": end,
                }
            )
        return rows

    def test_stitched_full_test_splits_into_real_sittings_and_tracks_fatigue(self):
        pack = load_exam("lsat")
        attempts = []
        # Platform calls PT-99 one "full test", but section 3 was taken two days later!
        attempts += self._mk("s1", "lr", "2026-12-01T08:00:00Z", "2026-12-01T08:35:00Z", "2026-12-01T08:30:00Z", [True] * 9 + [False], "PT-99")
        attempts += self._mk("s2", "rc", "2026-12-01T08:45:00Z", "2026-12-01T09:20:00Z", "2026-12-01T09:15:00Z", [True] * 7 + [False] * 3, "PT-99")
        attempts += self._mk("s3", "lr", "2026-12-03T18:00:00Z", "2026-12-03T18:35:00Z", "2026-12-03T18:30:00Z", [True] * 9 + [False], "PT-99")

        res = rebuild_sittings(attempts, pack)
        self.assertEqual(len(res["sittings"]), 2)
        self.assertEqual(res["max_consecutive_sections"], 2)
        self.assertEqual(len(res["stitched_tests"]), 1)
        self.assertEqual(res["stitched_tests"][0]["platform_test_id"], "PT-99")
        self.assertEqual(res["stitched_tests"][0]["real_sittings"], 2)

        # Fresh sections (s1, s3): 18/20 = 90%. Back-to-back (s2): 7/10 = 70%.
        self.assertAlmostEqual(res["stamina"]["fresh_accuracy"], 0.90)
        self.assertAlmostEqual(res["stamina"]["back_to_back_accuracy"], 0.70)
        self.assertAlmostEqual(res["stamina"]["drop_points"], -20.0)


if __name__ == "__main__":
    unittest.main()
