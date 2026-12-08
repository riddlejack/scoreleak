import unittest

from scoreleak.analytics import difficulty_adjusted_types, wilson_interval
from scoreleak.exams import load_exam


class TestDifficultyAdjustedAnalytics(unittest.TestCase):
    def test_separates_real_leak_from_difficulty_mirage(self):
        pack = load_exam("lsat")
        attempts = []
        idx = 0

        def add(qtype, diff, n_right, n_miss):
            nonlocal idx
            for _ in range(n_right):
                idx += 1
                attempts.append({"id": f"a{idx}", "section": "lr", "qtype": qtype, "difficulty": diff, "correct": True, "aided": False, "mode": "section"})
            for _ in range(n_miss):
                idx += 1
                attempts.append({"id": f"a{idx}", "section": "lr", "qtype": qtype, "difficulty": diff, "correct": False, "aided": False, "mode": "section"})

        # Baseline LR accuracy: Level 2 is ~90% right; Level 4 is ~50% right.
        add("lr.flaw", 2, 27, 3)
        add("lr.strengthen", 2, 27, 3)
        add("lr.flaw", 4, 10, 10)
        add("lr.strengthen", 4, 10, 10)

        # Real leak: Weaken on EASY Level 2 questions has 50% miss rate (far worse than expected!)
        add("lr.weaken", 2, 10, 10)

        # Difficulty mirage: Parallel has 50% miss rate ONLY because all 16 items were Level 4!
        add("lr.parallel", 4, 8, 8)

        rows = {r["type_id"]: r for r in difficulty_adjusted_types(attempts, pack)}
        self.assertEqual(rows["lr.weaken"]["verdict"], "real_leak")
        self.assertGreater(rows["lr.weaken"]["excess_misses"], 3.0)

        self.assertEqual(rows["lr.parallel"]["verdict"], "difficulty_mirage")
        self.assertLess(abs(rows["lr.parallel"]["excess_misses"]), 1.0)

    def test_wilson_interval_bounds(self):
        lo, hi = wilson_interval(2, 10)
        self.assertGreaterEqual(lo, 0.0)
        self.assertLessEqual(hi, 1.0)
        self.assertLess(lo, 0.2)
        self.assertGreater(hi, 0.2)


if __name__ == "__main__":
    unittest.main()
