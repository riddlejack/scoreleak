import tempfile
import unittest
from pathlib import Path

from scoreleak.coach.brief import build_coach_brief
from scoreleak.coach.checker import apply_checked_output, check_coach_output
from scoreleak.demo import seed_demo_store
from scoreleak.exams import load_exam
from scoreleak.store import Store


class TestCoachChecker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        seed_demo_store(self.store, exam_id="lsat")
        self.pack = load_exam("lsat")
        self.brief = build_coach_brief(self.store, self.pack)
        self.assertGreater(len(self.brief["pending_misses"]), 0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_diagnosis_and_token_note_pass_and_substitute(self):
        m = self.brief["pending_misses"][0]
        valid_cause = next(c["id"] for c in self.pack.causes if m["section"] in c["sections"])
        stage = self.pack.cause_by_id[valid_cause]["stage"]
        output = {
            "run_id": self.brief["run_id"],
            "diagnoses": [
                {
                    "attempt_id": m["attempt_id"],
                    "cause": valid_cause,
                    "secondary_cause": None,
                    "stage": stage,
                    "severity": "skill_gap",
                    "evidence": f"Consistent with picking {m['given']} in {m['seconds']}s against budget {int(m['budget_seconds'])}s.",
                    "fix": "Verify the conclusion scope before locking a final choice.",
                    "why_correct": "Matches the stimulus link directly.",
                    "why_given_wrong": f"Option {m['given']} misses the core qualifier.",
                }
            ],
            "note": {
                "day": self.brief["latest_day"],
                "summary": "Today's section scored {{S1.right}} of {{S1.answered}}, leaving {{TOP.label}} at {{TOP.misses_per_test}} misses per test.",
                "do_next": "Focus your next fresh timed block on {{TOP.label}}.",
            },
        }
        rep = apply_checked_output(self.store, output, self.brief, self.pack, backend="test")
        self.assertTrue(rep.ok)
        self.assertEqual(len(rep.accepted_diagnoses), 1)
        self.assertIsNotNone(rep.accepted_note)
        # Verify tokens were resolved into concrete numbers by code.
        self.assertNotIn("{{", rep.accepted_note["summary"])
        self.assertIn(self.brief["tokens"]["TOP.label"], rep.accepted_note["summary"])

    def test_rejects_planted_hallucinated_numbers_and_wrong_math(self):
        m = self.brief["pending_misses"][0]
        valid_cause = next(c["id"] for c in self.pack.causes if m["section"] in c["sections"])
        stage = self.pack.cause_by_id[valid_cause]["stage"]
        output = {
            "run_id": self.brief["run_id"],
            "diagnoses": [
                {
                    "attempt_id": m["attempt_id"],
                    "cause": valid_cause,
                    "secondary_cause": None,
                    "stage": stage,
                    "severity": "skill_gap",
                    "evidence": "You missed 87% of these because 64 - 50 = 19.",
                    "fix": "Slow down by 42 seconds.",
                    "why_correct": None,
                    "why_given_wrong": None,
                }
            ],
            "note": {
                "day": self.brief["latest_day"],
                "summary": "You missed 5 questions today, roughly twenty percent.",
                "do_next": "Do five more tomorrow.",
            },
        }
        rep = check_coach_output(output, self.brief, self.pack)
        self.assertEqual(len(rep.accepted_diagnoses), 0)
        self.assertEqual(len(rep.rejected_diagnoses), 1)
        errs = " ".join(rep.rejected_diagnoses[0]["errors"])
        self.assertIn("wrong calculation", errs)
        self.assertIn("unverified numbers", errs)
        self.assertIsNone(rep.accepted_note)
        self.assertTrue(any("raw digits forbidden" in e for e in rep.note_errors))
        self.assertTrue(any("number words forbidden" in e for e in rep.note_errors))

    def test_stale_store_drops_note(self):
        output = {
            "run_id": self.brief["run_id"],
            "diagnoses": [],
            "note": {
                "day": self.brief["latest_day"],
                "summary": "Latest section was {{S1.right}} of {{S1.answered}}.",
                "do_next": "Target {{TOP.label}}.",
            },
        }
        rep = check_coach_output(
            output,
            self.brief,
            self.pack,
            current_attempt_count=self.brief["attempt_count_snapshot"] + 1,
        )
        self.assertIsNone(rep.accepted_note)
        self.assertTrue(any("stale" in e for e in rep.note_errors))


if __name__ == "__main__":
    unittest.main()
