"""Local-only stdlib HTTP server with strict Host and Origin DNS-rebinding protection.

Binds strictly to 127.0.0.1. Any API or MCP request with a forged Host header or
foreign Origin header is rejected with 403 Forbidden (ported from Hamlindigo's
serve.py). Sensitive endpoints require the per-instance token.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from scoreleak.analytics import compute_dashboard
from scoreleak.coach.backends import detect_available_backends
from scoreleak.coach.brief import build_coach_brief, render_coach_prompt
from scoreleak.coach.checker import apply_checked_output
from scoreleak.contract import ContractError, validate_attempt, validate_diagnosis, validate_question
from scoreleak.demo import seed_demo_store
from scoreleak.exams import ExamPackError, list_exams
from scoreleak.mcp import handle_rpc, question_brief_safe
from scoreleak.store import Store, load_or_create_secrets, now_utc_iso

WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 5_000_000


def _same_secret(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def create_server(
    store: Store,
    port: int = 8765,
    allow_demo_switch: bool = False,
) -> tuple[ThreadingHTTPServer, dict[str, str]]:
    """Create a configured local-only ThreadingHTTPServer without starting serve_forever."""
    secrets = load_or_create_secrets(store.data_dir)
    lock = threading.Lock()

    class ScoreLeakHandler(BaseHTTPRequestHandler):
        def _actual_port(self) -> int:
            return int(self.server.server_address[1])

        def _is_trusted_local(self) -> bool:
            """Block DNS rebinding and cross-site requests by validating Host and Origin."""
            actual_port = self._actual_port()
            allowed_hosts = {f"127.0.0.1:{actual_port}", f"localhost:{actual_port}"}
            host = (self.headers.get("Host") or "").strip()
            if host not in allowed_hosts:
                return False
            origin = self.headers.get("Origin")
            if origin is not None:
                allowed_origins = {f"http://{h}" for h in allowed_hosts}
                if origin.strip() not in allowed_origins:
                    return False
            sec_fetch_site = self.headers.get("Sec-Fetch-Site")
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "same-site", "none"):
                return False
            return True

        def _send_json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload, indent=None).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404)
                return
            mime, _ = mimetypes.guess_type(str(path))
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith("text/") or mime in ("application/javascript", "image/svg+xml") else (mime or "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length < 0 or length > MAX_BODY_BYTES:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return obj if isinstance(obj, dict) else None

        def do_GET(self) -> None:
            if not self._is_trusted_local():
                self._send_json(403, {"error": "Forbidden host or origin"})
                return

            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                self._send_json(200, {"ok": True, "version": "0.1.0"})
                return

            if path == "/api/dashboard":
                try:
                    pack = store.active_exam()
                    prof = store.get_profile() or {}
                    attempts = store.fetch_attempts(pack.id)
                    notes = store.fetch_coach_notes(limit=10)
                    dash = compute_dashboard(attempts, pack, prof, notes)
                    dash["available_exams"] = list_exams(store.custom_exams_dir)
                    dash["backends"] = detect_available_backends()
                    dash["imports"] = store.fetch_imports(limit=10)
                    dash["demo_switch_enabled"] = allow_demo_switch
                    dash["mcp_stdio_cmd"] = "scoreleak mcp"
                    self._send_json(200, dash)
                except (ContractError, ExamPackError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if path == "/api/redo-queue":
                try:
                    pack = store.active_exam()
                    attempts = store.fetch_attempts(pack.id)
                    by_q: dict[str, list[dict[str, Any]]] = {}
                    for a in attempts:
                        if a["correct"] is not None:
                            by_q.setdefault(a["question_id"], []).append(a)
                    queue = []
                    for qid, q_atts in by_q.items():
                        if q_atts[-1]["correct"] is False:
                            brief = question_brief_safe(store, qid, for_redo=True)
                            if brief:
                                queue.append(brief)
                    self._send_json(200, {"queue": queue[:25], "total": len(queue)})
                except (ContractError, ExamPackError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            m_q = re.fullmatch(r"/api/question/([^/]+)", path)
            if m_q:
                qid = m_q.group(1)
                qs = parse_qs(parsed.query)
                for_redo = qs.get("for_redo", ["0"])[0] in ("1", "true", "yes")
                reveal = qs.get("reveal", ["0"])[0] in ("1", "true", "yes")
                brief = question_brief_safe(store, qid, for_redo=for_redo, reveal_key=reveal)
                if not brief:
                    self._send_json(404, {"error": "Question not found"})
                    return
                self._send_json(200, brief)
                return

            if path == "/api/coach/brief":
                try:
                    pack = store.active_exam()
                    brief = build_coach_brief(store, pack)
                    self._send_json(200, {"brief": brief, "prompt": render_coach_prompt(brief)})
                except (ContractError, ExamPackError) as exc:
                    self._send_json(400, {"error": str(exc)})
                return

            if path == "/api/connect":
                # Require explicit API token header before revealing MCP token.
                tok = self.headers.get("X-ScoreLeak-Token")
                if not _same_secret(tok, secrets["api_token"]):
                    self._send_json(401, {"error": "X-ScoreLeak-Token required"})
                    return
                self._send_json(
                    200,
                    {
                        "mcp_url": f"http://127.0.0.1:{self._actual_port()}/mcp/{secrets['mcp_token']}",
                        "mcp_stdio": "scoreleak mcp",
                    },
                )
                return

            # Static web UI assets
            if path in ("/", "/index.html"):
                self._send_file(WEB_DIR / "index.html")
                return
            rel = path.lstrip("/")
            if ".." in rel or rel.startswith("/"):
                self.send_error(403)
                return
            target = (WEB_DIR / rel).resolve()
            if WEB_DIR.resolve() not in target.parents:
                self.send_error(403)
                return
            self._send_file(target)

        def do_POST(self) -> None:
            if not self._is_trusted_local():
                self._send_json(403, {"error": "Forbidden host or origin"})
                return

            parsed = urlparse(self.path)
            path = parsed.path

            # Stateless HTTP MCP endpoint protected by mcp_token
            m_mcp = re.fullmatch(r"/mcp/([^/]+)", path)
            if m_mcp:
                if not _same_secret(m_mcp.group(1), secrets["mcp_token"]):
                    self._send_json(401, {"error": "Invalid MCP token"})
                    return
                body = self._read_json_body()
                if body is None:
                    self._send_json(400, {"error": "Invalid JSON body"})
                    return
                with lock:
                    resp = handle_rpc(store, body)
                self._send_json(200, resp or {"ok": True})
                return

            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            with lock:
                try:
                    if path == "/api/log":
                        pack = store.active_exam()
                        now_s = now_utc_iso()
                        qid = str(body.get("question_id") or f"log-{pack.id}-{now_s.replace(':', '')}").strip()
                        q_row = validate_question(
                            {
                                "id": qid,
                                "exam_id": pack.id,
                                "section": body.get("section"),
                                "qtype": body.get("qtype"),
                                "difficulty": body.get("difficulty", 2),
                                "source": body.get("source") or "manual",
                                "prompt": body.get("prompt"),
                                "answer_key": body.get("answer_key"),
                            },
                            pack,
                        )
                        aid = str(body.get("attempt_id") or f"att-{now_s.replace(':', '')}-{qid[-6:]}").strip()
                        a_row = validate_attempt(
                            {
                                "id": aid,
                                "question_id": q_row.id,
                                "exam_id": pack.id,
                                "session_id": body.get("session_id") or f"manual-{now_s[:10]}",
                                "answered_at": body.get("answered_at") or now_s,
                                "given": body.get("given") or "Logged",
                                "correct": body.get("correct", False),
                                "seconds": body.get("seconds"),
                                "clock": body.get("clock") or "section",
                                "mode": body.get("mode") or "drill",
                                "source": "manual",
                                "confidence": body.get("confidence"),
                            },
                            pack,
                        )
                        store.upsert_question(q_row)
                        store.insert_attempt(a_row)
                        if a_row.correct is False and body.get("cause"):
                            d_row = validate_diagnosis(
                                {
                                    "attempt_id": a_row.id,
                                    "cause": body["cause"],
                                    "stage": body.get("stage"),
                                    "severity": body.get("severity") or "skill_gap",
                                    "evidence": body.get("evidence") or "Logged directly by student.",
                                    "fix": body.get("fix") or "Apply target check on next timed question.",
                                    "by": "student",
                                    "student_override": True,
                                },
                                pack,
                                section_id=q_row.section,
                            )
                            store.upsert_diagnosis(d_row)
                        self._send_json(200, {"ok": True, "question_id": q_row.id, "attempt_id": a_row.id})
                        return

                    if path == "/api/replay":
                        pack = store.active_exam()
                        qid = str(body.get("question_id") or "").strip()
                        given = str(body.get("given") or "").strip()
                        with store.connect() as con:
                            q = con.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
                        if not q:
                            self._send_json(404, {"error": "Question not found"})
                            return
                        key = (q["answer_key"] or "").strip()
                        is_correct = bool(key and given.upper() == key.upper()) if key else bool(body.get("correct", False))
                        now_s = now_utc_iso()
                        aid = f"replay-{qid}-{now_s.replace(':', '')}"
                        a_row = validate_attempt(
                            {
                                "id": aid,
                                "question_id": qid,
                                "exam_id": pack.id,
                                "session_id": f"replay-{now_s[:10]}",
                                "answered_at": now_s,
                                "given": given,
                                "correct": is_correct,
                                "seconds": body.get("seconds"),
                                "clock": "untimed",
                                "mode": "replay",
                                "source": "scoreleak-replay",
                                "confidence": body.get("confidence"),
                            },
                            pack,
                        )
                        store.insert_attempt(a_row)
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "correct": is_correct,
                                "answer_key": q["answer_key"],
                                "explanation": q["explanation"],
                                "note": "Replay logged. Remember: redoing a missed question checks recall, but only a new first-sight question on a later day closes the mastery gap.",
                            },
                        )
                        return

                    if path == "/api/diagnosis/override":
                        pack = store.active_exam()
                        aid = str(body.get("attempt_id") or "").strip()
                        with store.connect() as con:
                            row = con.execute(
                                "SELECT a.id, q.section FROM attempts a JOIN questions q ON q.id = a.question_id WHERE a.id = ?",
                                (aid,),
                            ).fetchone()
                        if not row:
                            self._send_json(404, {"error": "Attempt not found"})
                            return
                        d_row = validate_diagnosis(
                            {
                                "attempt_id": aid,
                                "cause": body.get("cause"),
                                "stage": body.get("stage"),
                                "severity": body.get("severity") or "skill_gap",
                                "evidence": body.get("evidence") or "Updated by student.",
                                "fix": body.get("fix") or "Student-verified fix.",
                                "by": "student",
                                "student_override": True,
                            },
                            pack,
                            section_id=row["section"],
                        )
                        store.upsert_diagnosis(d_row)
                        self._send_json(200, {"ok": True, "attempt_id": aid, "cause": d_row.cause})
                        return

                    if path == "/api/import/csv":
                        pack = store.active_exam()
                        csv_text = str(body.get("csv") or "")
                        dry_run = bool(body.get("dry_run", True))
                        res = store.import_csv_text(csv_text, pack=pack, source=str(body.get("source") or "csv"), dry_run=dry_run)
                        self._send_json(200, res)
                        return

                    if path == "/api/coach/apply":
                        pack = store.active_exam()
                        brief = body.get("brief") or build_coach_brief(store, pack)
                        output = body.get("output")
                        if isinstance(output, str):
                            output = json.loads(output)
                        if not isinstance(output, dict):
                            self._send_json(400, {"error": "output must be a JSON object"})
                            return
                        report = apply_checked_output(
                            store,
                            output=output,
                            brief=brief,
                            pack=pack,
                            backend="paste",
                            check_only=bool(body.get("check_only", False)),
                        )
                        self._send_json(200 if report.ok else 422, report.to_dict())
                        return

                    if path == "/api/timer":
                        pack = store.active_exam()
                        rid = store.save_timer_run(
                            exam_id=pack.id,
                            started_at=str(body.get("started_at") or now_utc_iso()),
                            ended_at=str(body.get("ended_at") or now_utc_iso()),
                            sections_completed=int(body.get("sections_completed") or 1),
                            notes=str(body.get("notes") or ""),
                        )
                        self._send_json(200, {"ok": True, "id": rid})
                        return

                    if path == "/api/demo/switch":
                        if not allow_demo_switch:
                            self._send_json(403, {"error": "Demo switching is only enabled in demo mode"})
                            return
                        exam_id = str(body.get("exam_id") or "lsat").lower()
                        if exam_id not in ("lsat", "gre"):
                            self._send_json(400, {"error": "Sample demo supports 'lsat' or 'gre'"})
                            return
                        # Re-seed clean demo database in place
                        with store.connect() as con:
                            for tbl in ("diagnoses", "notes", "attempts", "questions", "coach_notes", "imports", "timer_runs"):
                                con.execute(f"DELETE FROM {tbl}")
                        seed_demo_store(store, exam_id=exam_id)
                        self._send_json(200, {"ok": True, "exam_id": exam_id})
                        return

                    self._send_json(404, {"error": f"Unknown endpoint {path}"})
                except (ContractError, ExamPackError, ValueError, json.JSONDecodeError) as exc:
                    self._send_json(400, {"error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:
            # Keep server stdout quiet and clean.
            return

    srv = ThreadingHTTPServer(("127.0.0.1", port), ScoreLeakHandler)
    return srv, secrets


def run_server(
    store: Store,
    port: int = 8765,
    open_browser: bool = True,
    allow_demo_switch: bool = False,
) -> int:
    srv, _ = create_server(store, port=port, allow_demo_switch=allow_demo_switch)
    actual_port = srv.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"ScoreLeak running at {url}  (data: {store.data_dir})")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
