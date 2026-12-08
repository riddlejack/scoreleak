import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from scoreleak.demo import seed_demo_store
from scoreleak.server import create_server
from scoreleak.store import Store


class TestServerSecurityAndApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        seed_demo_store(self.store, exam_id="lsat")
        self.srv, self.secrets = create_server(self.store, port=0, allow_demo_switch=True)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def _req(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        raw = json.dumps(body).encode("utf-8") if body is not None else None
        if raw is not None:
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8")
        conn.close()
        return resp.status, data

    def test_forged_host_and_origin_rejected_with_403(self):
        status, _ = self._req("GET", "/api/dashboard", headers={"Host": f"attacker.evil:{self.port}"})
        self.assertEqual(status, 403)

        status2, _ = self._req(
            "GET",
            "/api/dashboard",
            headers={"Host": f"127.0.0.1:{self.port}", "Origin": "https://attacker.evil"},
        )
        self.assertEqual(status2, 403)

    def test_connect_and_mcp_require_tokens(self):
        status, _ = self._req("GET", "/api/connect")
        self.assertEqual(status, 401)

        status_ok, body = self._req("GET", "/api/connect", headers={"X-ScoreLeak-Token": self.secrets["api_token"]})
        self.assertEqual(status_ok, 200)
        self.assertIn(self.secrets["mcp_token"], json.loads(body)["mcp_url"])

        st_bad, _ = self._req("POST", "/mcp/not-a-valid-token", body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(st_bad, 401)

        st_mcp, mcp_body = self._req(
            "POST",
            f"/mcp/{self.secrets['mcp_token']}",
            body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        self.assertEqual(st_mcp, 200)
        self.assertIn("redo_queue", mcp_body)

    def test_dashboard_html_and_idempotent_csv_import(self):
        st_page, html = self._req("GET", "/")
        self.assertEqual(st_page, 200)
        self.assertIn("ScoreLeak", html)

        st_dash, dash_txt = self._req("GET", "/api/dashboard")
        self.assertEqual(st_dash, 200)
        dash = json.loads(dash_txt)
        self.assertEqual(dash["exam"]["id"], "lsat")
        self.assertGreater(dash["headline"]["total_answered"], 150)

        csv_text = (
            "question_id,section,qtype,difficulty,session_id,answered_at,given,correct,seconds,clock,mode\n"
            "csv-q-1,lr,lr.weaken,3,csv-s-1,2026-12-08T16:00:00Z,C,false,98,section,section\n"
        )
        st1, b1 = self._req("POST", "/api/import/csv", body={"csv": csv_text, "dry_run": False})
        self.assertEqual(st1, 200)
        self.assertEqual(json.loads(b1)["added"], 1)

        # Importing exact same CSV a second time must skip duplicate cleanly!
        st2, b2 = self._req("POST", "/api/import/csv", body={"csv": csv_text, "dry_run": False})
        self.assertEqual(st2, 200)
        r2 = json.loads(b2)
        self.assertEqual(r2["added"], 0)
        self.assertEqual(r2["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
