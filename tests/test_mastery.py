import unittest
from datetime import datetime, timezone

from scoreleak.exams import load_exam
from scoreleak.mastery import build_mastery_ledger


class TestMasteryClosingRule(unittest.TestCase):
    def _ev(self, aid, qid, sid, at, ok, qtype="lr.weaken", diff=3, secs=80, clock="section", aided=False, conf="sure"):
        return {
            "id": aid,
            "question_id": qid,
            "section": "lr",
            "qtype": qtype,
            "difficulty": diff,
            "session_id": sid,
            "answered_at": at,
            "correct": ok,
            "seconds": secs,
            "clock": clock,
            "mode": "section" if clock == "section" else "drill",
            "aided": aided,
            "confidence": conf,
            "p_takers": None,
        }

    def test_redo_never_closes_open_miss(self):
        pack = load_exam("lsat")
        now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        attempts = [
            self._ev("a1", "q1", "s1", "2026-12-01T08:00:00Z", False),
            # Redoing q1 days later correctly MUST NOT close the open miss or earn points!
            self._ev("a2", "q1", "s2", "2026-12-04T08:00:00Z", True, clock="untimed"),
            self._ev("a3", "q1", "s3", "2026-12-07T08:00:00Z", True, clock="untimed"),
        ]
        ledger = build_mastery_ledger(attempts, pack, now=now)
        cell = next(t for t in ledger["types"] if t["type_id"] == "lr.weaken")
        self.assertEqual(cell["points"], 0.0)
        self.assertEqual(cell["open_miss_id"], "a1")
        self.assertIn(cell["state"], ("shaky", "learning"))

    def test_same_day_new_question_does_not_close_open_miss(self):
        pack = load_exam("lsat")
        now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        attempts = [
            self._ev("a1", "q1", "s1", "2026-12-05T08:00:00Z", False),
            self._ev("a2", "q2", "s1", "2026-12-05T09:00:00Z", True),
        ]
        ledger = build_mastery_ledger(attempts, pack, now=now)
        cell = next(t for t in ledger["types"] if t["type_id"] == "lr.weaken")
        self.assertEqual(cell["open_miss_id"], "a1")

    def test_fresh_later_days_timed_mixed_hard_reaches_secure_then_due(self):
        pack = load_exam("lsat")
        # Include another type in s1 so s1 is a mixed set.
        attempts = [
            self._ev("a0", "q0", "s1", "2026-12-01T08:00:00Z", True, qtype="lr.flaw", diff=2),
            self._ev("a1", "q1", "s1", "2026-12-01T08:05:00Z", True, qtype="lr.weaken", diff=4, secs=85),
            self._ev("a2", "q2", "s2", "2026-12-03T08:05:00Z", True, qtype="lr.weaken", diff=4, secs=85),
            self._ev("a3", "q3", "s3", "2026-12-05T08:05:00Z", True, qtype="lr.weaken", diff=3, secs=80),
            self._ev("a4", "q4", "s4", "2026-12-06T08:05:00Z", True, qtype="lr.weaken", diff=3, secs=80),
        ]
        ledger_now = build_mastery_ledger(attempts, pack, now=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc))
        cell = next(t for t in ledger_now["types"] if t["type_id"] == "lr.weaken")
        self.assertEqual(cell["state"], "secure")
        self.assertIsNone(cell["open_miss_id"])

        # 9 days after last point -> due
        ledger_later = build_mastery_ledger(attempts, pack, now=datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc))
        cell_later = next(t for t in ledger_later["types"] if t["type_id"] == "lr.weaken")
        self.assertEqual(cell_later["state"], "due")

    def test_aided_answers_earn_zero_points(self):
        pack = load_exam("lsat")
        now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        attempts = [
            self._ev("a1", "q1", "s1", "2026-12-01T08:00:00Z", True, aided=True),
            self._ev("a2", "q2", "s2", "2026-12-03T08:00:00Z", True, aided=True),
            self._ev("a3", "q3", "s3", "2026-12-05T08:00:00Z", True, aided=True),
        ]
        ledger = build_mastery_ledger(attempts, pack, now=now)
        cell = next(t for t in ledger["types"] if t["type_id"] == "lr.weaken")
        self.assertEqual(cell["state"], "never")
        self.assertEqual(cell["points"], 0.0)


if __name__ == "__main__":
    unittest.main()
