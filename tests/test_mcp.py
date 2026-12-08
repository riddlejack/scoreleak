import json
import tempfile
import unittest
from pathlib import Path

from scoreleak.contract import validate_attempt, validate_question
from scoreleak.exams import load_exam
from scoreleak.mcp import call_tool, handle_rpc, question_brief_safe
from scoreleak.store import Store


class TestMcpAnswerKeyWithholding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.store.set_profile(exam_id="lsat")
        self.pack = load_exam("lsat")

        # Insert 3 questions: q_unseen, q_open_miss, q_resolved
        for qid in ("q_unseen", "q_open_miss", "q_resolved"):
            self.store.upsert_question(
                validate_question(
                    {
                        "id": qid,
                        "section": "lr",
                        "qtype": "lr.weaken",
                        "difficulty": 3,
                        "prompt": f"Sample prompt for {qid}",
                        "choices": ["A) One", "B) Two", "C) Three"],
                        "answer_key": "B",
                        "explanation": "Choice B breaks the causal link.",
                    },
                    self.pack,
                )
            )
        # q_open_miss: missed on attempt 1 (open redo!)
        self.store.insert_attempt(
            validate_attempt(
                {
                    "id": "a_miss",
                    "question_id": "q_open_miss",
                    "session_id": "s1",
                    "answered_at": "2026-12-01T10:00:00Z",
                    "given": "A",
                    "correct": False,
                    "seconds": 95,
                    "clock": "section",
                },
                self.pack,
            )
        )
        # q_resolved: answered right
        self.store.insert_attempt(
            validate_attempt(
                {
                    "id": "a_right",
                    "question_id": "q_resolved",
                    "session_id": "s1",
                    "answered_at": "2026-12-01T10:05:00Z",
                    "given": "B",
                    "correct": True,
                    "seconds": 75,
                    "clock": "section",
                },
                self.pack,
            )
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_withholds_key_before_attempt_and_on_open_miss_redo(self):
        # 1. Unseen -> withheld
        b_unseen = question_brief_safe(self.store, "q_unseen")
        self.assertTrue(b_unseen["key_withheld"])
        self.assertTrue(b_unseen["answer_key"].startswith("WITHHELD"))
        self.assertIsNone(b_unseen["explanation"])

        # 2. Open miss (even though previously attempted!) -> STILL WITHHELD by default (fixes Study Hub redo leak!)
        b_open = question_brief_safe(self.store, "q_open_miss")
        self.assertTrue(b_open["key_withheld"])
        self.assertTrue(b_open["answer_key"].startswith("WITHHELD"))
        self.assertIsNone(b_open["explanation"])

        # 3. Resolved question with for_redo=True -> withheld
        b_redo = question_brief_safe(self.store, "q_resolved", for_redo=True)
        self.assertTrue(b_redo["key_withheld"])

        # 4. Resolved question with for_redo=False -> revealed
        b_ok = question_brief_safe(self.store, "q_resolved", for_redo=False)
        self.assertFalse(b_ok["key_withheld"])
        self.assertEqual(b_ok["answer_key"], "B")

    def test_mcp_rpc_redo_queue_withholds_all_keys(self):
        resp = handle_rpc(
            self.store,
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "redo_queue", "arguments": {}}},
        )
        payload = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(payload["count"], 1)
        self.assertTrue(payload["queue"][0]["key_withheld"])
        self.assertTrue(payload["queue"][0]["answer_key"].startswith("WITHHELD"))

    def test_mcp_overview_and_note(self):
        ov = call_tool(self.store, "overview")
        self.assertEqual(ov["exam"]["id"], "lsat")
        self.assertEqual(ov["headline"]["total_answered"], 2)
        note_res = call_tool(self.store, "record_note", {"question_id": "q_open_miss", "text": "Misread 'only'"})
        self.assertTrue(note_res["ok"])


if __name__ == "__main__":
    unittest.main()
