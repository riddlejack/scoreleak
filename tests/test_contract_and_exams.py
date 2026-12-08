import unittest

from scoreleak.contract import ContractError, validate_attempt, validate_diagnosis, validate_question
from scoreleak.exams import ExamPackError, list_exams, load_exam


class TestExamPacksAndContract(unittest.TestCase):
    def test_all_five_builtin_packs_validate(self):
        packs = list_exams()
        self.assertEqual(packs, ["act", "gmat", "gre", "lsat", "sat"])
        for eid in packs:
            pack = load_exam(eid)
            self.assertEqual(pack.id, eid)
            self.assertGreater(len(pack.sections), 0)
            self.assertGreater(len(pack.types), 0)
            self.assertGreater(len(pack.causes), 0)
            self.assertTrue(pack.sources_md.strip())

    def test_unknown_exam_raises(self):
        with self.assertRaises(ExamPackError):
            load_exam("mcat_nonexistent")

    def test_unknown_section_and_type_never_default_silently(self):
        gre = load_exam("gre")
        with self.assertRaises(ContractError):
            validate_question(
                {"id": "q1", "section": "lr", "qtype": "lr.weaken", "difficulty": 2},
                gre,
            )
        with self.assertRaises(ContractError):
            validate_question(
                {"id": "q2", "section": "quant", "qtype": "quant.made_up_type", "difficulty": 2},
                gre,
            )
        # Cross-section mismatch (verbal type tagged under quant) must raise.
        with self.assertRaises(ContractError):
            validate_question(
                {"id": "q3", "section": "quant", "qtype": "verbal.rc", "difficulty": 2},
                gre,
            )

    def test_gmat_multipart_flag_and_attempt_parts(self):
        gmat = load_exam("gmat")
        q = validate_question(
            {"id": "gm1", "section": "di", "qtype": "di.two_part", "difficulty": 3},
            gmat,
        )
        self.assertTrue(q.multi_part)
        a = validate_attempt(
            {
                "id": "a1",
                "question_id": "gm1",
                "session_id": "s1",
                "answered_at": "2026-12-08T10:00:00Z",
                "given": "Col1:B|Col2:D",
                "parts": {"col1": "B", "col2": "D"},
                "correct": False,
                "seconds": 140,
                "clock": "section",
            },
            gmat,
        )
        self.assertEqual(a.parts, {"col1": "B", "col2": "D"})

    def test_diagnosis_rejects_wrong_section_cause(self):
        lsat = load_exam("lsat")
        with self.assertRaises(ContractError):
            validate_diagnosis(
                {
                    "attempt_id": "a1",
                    "cause": "WRONG_VIEWPOINT",  # RC-only cause
                    "evidence": "Picked wrong author view.",
                    "fix": "Label speakers.",
                },
                lsat,
                section_id="lr",
            )


if __name__ == "__main__":
    unittest.main()
