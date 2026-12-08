"""SQLite storage layer with numbered migrations and outside-repo data home.

Student data lives outside the git repository by default (`~/.scoreleak` or
`$SCORELEAK_HOME`), so updating code never touches personal study records and
no commit can accidentally include student data.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import secrets as pysecrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from scoreleak.contract import (
    AttemptRow,
    ContractError,
    DiagnosisRow,
    QuestionRow,
    iso_utc,
    validate_attempt,
    validate_diagnosis,
    validate_question,
)
from scoreleak.exams import ExamPack, load_exam

SCHEMA_VERSION = 1

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS schema_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            exam_id TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT 'Student',
            target_score TEXT,
            test_date TEXT,
            hours_per_week REAL DEFAULT 10.0,
            timezone TEXT NOT NULL DEFAULT 'UTC',
            is_sample INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS questions (
            id TEXT PRIMARY KEY,
            exam_id TEXT NOT NULL,
            section TEXT NOT NULL,
            qtype TEXT NOT NULL,
            difficulty INTEGER NOT NULL,
            source TEXT NOT NULL,
            source_url TEXT,
            prompt TEXT,
            choices_json TEXT NOT NULL DEFAULT '[]',
            answer_key TEXT,
            explanation TEXT,
            multi_part INTEGER NOT NULL DEFAULT 0,
            p_takers REAL
        );

        CREATE TABLE IF NOT EXISTS attempts (
            id TEXT PRIMARY KEY,
            question_id TEXT NOT NULL REFERENCES questions(id),
            exam_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            answered_at TEXT NOT NULL,
            given TEXT,
            correct INTEGER,
            seconds INTEGER,
            clock TEXT NOT NULL,
            mode TEXT NOT NULL,
            source TEXT NOT NULL,
            confidence TEXT,
            aided INTEGER NOT NULL DEFAULT 0,
            eliminated_json TEXT NOT NULL DEFAULT '[]',
            parts_json TEXT NOT NULL DEFAULT '{}',
            section_position INTEGER,
            platform_test_id TEXT,
            session_started_at TEXT,
            session_ended_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id, answered_at);
        CREATE INDEX IF NOT EXISTS idx_attempts_session ON attempts(session_id, answered_at);
        CREATE INDEX IF NOT EXISTS idx_attempts_exam_time ON attempts(exam_id, answered_at);

        CREATE TABLE IF NOT EXISTS diagnoses (
            attempt_id TEXT PRIMARY KEY REFERENCES attempts(id),
            cause TEXT NOT NULL,
            secondary_cause TEXT,
            stage TEXT NOT NULL,
            severity TEXT NOT NULL,
            evidence TEXT NOT NULL,
            fix TEXT NOT NULL,
            why_correct TEXT,
            why_given_wrong TEXT,
            by TEXT NOT NULL DEFAULT 'coach',
            student_override INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS coach_notes (
            id TEXT PRIMARY KEY,
            day TEXT NOT NULL,
            session_id TEXT,
            summary TEXT NOT NULL,
            do_next TEXT NOT NULL,
            tokens_json TEXT NOT NULL DEFAULT '{}',
            raw_template TEXT,
            backend TEXT NOT NULL DEFAULT 'coach',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id TEXT REFERENCES questions(id),
            attempt_id TEXT REFERENCES attempts(id),
            author TEXT NOT NULL DEFAULT 'student',
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            rows_added INTEGER NOT NULL,
            rows_skipped INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS timer_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT NOT NULL,
            sections_completed INTEGER NOT NULL,
            notes TEXT
        );
        """,
    )
]


def default_data_dir() -> Path:
    env = os.environ.get("SCORELEAK_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return (Path.home() / ".scoreleak").resolve()


def now_utc_iso() -> str:
    return iso_utc(datetime.now(timezone.utc))


def load_or_create_secrets(data_dir: Path) -> dict[str, str]:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "secrets.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    secrets = {
        "api_token": pysecrets.token_urlsafe(24),
        "mcp_token": pysecrets.token_urlsafe(24),
    }
    path.write_text(json.dumps(secrets, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return secrets


class Store:
    """Thin, explicit SQLite store with schema versioning."""

    def __init__(self, data_dir: Path | None = None, db_name: str = "scoreleak.db"):
        self.data_dir = (data_dir or default_data_dir()).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / db_name
        self.custom_exams_dir = self.data_dir / "exams"
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(str(self.db_path), timeout=15.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        try:
            with con:
                yield con
        finally:
            con.close()

    def _init_schema(self) -> None:
        with self.connect() as con:
            current = 0
            try:
                row = con.execute(
                    "SELECT value FROM schema_meta WHERE key = 'schema_version'"
                ).fetchone()
                if row:
                    current = int(row["value"])
            except sqlite3.OperationalError:
                current = 0

            for version, sql in MIGRATIONS:
                if version > current:
                    con.executescript(sql)
                    con.execute(
                        "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', ?)",
                        (str(version),),
                    )

    def schema_version(self) -> int:
        with self.connect() as con:
            row = con.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()
            return int(row["value"]) if row else 0

    def get_profile(self) -> dict[str, Any] | None:
        with self.connect() as con:
            row = con.execute("SELECT * FROM profile WHERE id = 1").fetchone()
            return dict(row) if row else None

    def set_profile(
        self,
        exam_id: str,
        display_name: str = "Student",
        target_score: str | None = None,
        test_date: str | None = None,
        hours_per_week: float = 10.0,
        tz_name: str = "UTC",
        is_sample: bool = False,
    ) -> dict[str, Any]:
        pack = load_exam(exam_id, self.custom_exams_dir)
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO profile(id, exam_id, display_name, target_score, test_date, hours_per_week, timezone, is_sample, created_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    exam_id = excluded.exam_id,
                    display_name = excluded.display_name,
                    target_score = excluded.target_score,
                    test_date = excluded.test_date,
                    hours_per_week = excluded.hours_per_week,
                    timezone = excluded.timezone,
                    is_sample = excluded.is_sample
                """,
                (
                    pack.id,
                    display_name,
                    target_score,
                    test_date,
                    float(hours_per_week),
                    tz_name,
                    1 if is_sample else 0,
                    now_utc_iso(),
                ),
            )
        return self.get_profile() or {}

    def active_exam(self) -> ExamPack:
        prof = self.get_profile()
        if not prof:
            raise ContractError("No student profile configured. Run `scoreleak init --exam <id>` or `scoreleak demo`.")
        return load_exam(prof["exam_id"], self.custom_exams_dir)

    def upsert_question(self, q: QuestionRow) -> None:
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO questions(
                    id, exam_id, section, qtype, difficulty, source, source_url,
                    prompt, choices_json, answer_key, explanation, multi_part, p_takers
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    section = excluded.section,
                    qtype = excluded.qtype,
                    difficulty = excluded.difficulty,
                    source = excluded.source,
                    source_url = COALESCE(excluded.source_url, questions.source_url),
                    prompt = COALESCE(excluded.prompt, questions.prompt),
                    choices_json = CASE WHEN excluded.choices_json != '[]' THEN excluded.choices_json ELSE questions.choices_json END,
                    answer_key = COALESCE(excluded.answer_key, questions.answer_key),
                    explanation = COALESCE(excluded.explanation, questions.explanation),
                    multi_part = excluded.multi_part,
                    p_takers = COALESCE(excluded.p_takers, questions.p_takers)
                """,
                (
                    q.id,
                    q.exam_id,
                    q.section,
                    q.qtype,
                    q.difficulty,
                    q.source,
                    q.source_url,
                    q.prompt,
                    json.dumps(q.choices),
                    q.answer_key,
                    q.explanation,
                    1 if q.multi_part else 0,
                    q.p_takers,
                ),
            )

    def insert_attempt(self, a: AttemptRow) -> bool:
        """Insert an attempt idempotently. Returns True if inserted, False if already present."""
        with self.connect() as con:
            cur = con.execute(
                """
                INSERT OR IGNORE INTO attempts(
                    id, question_id, exam_id, session_id, answered_at, given, correct,
                    seconds, clock, mode, source, confidence, aided, eliminated_json,
                    parts_json, section_position, platform_test_id, session_started_at, session_ended_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    a.id,
                    a.question_id,
                    a.exam_id,
                    a.session_id,
                    a.answered_at,
                    a.given,
                    None if a.correct is None else (1 if a.correct else 0),
                    a.seconds,
                    a.clock,
                    a.mode,
                    a.source,
                    a.confidence,
                    1 if a.aided else 0,
                    json.dumps(a.eliminated),
                    json.dumps(a.parts),
                    a.section_position,
                    a.platform_test_id,
                    a.session_started_at,
                    a.session_ended_at,
                ),
            )
            return cur.rowcount > 0

    def upsert_diagnosis(self, d: DiagnosisRow) -> None:
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO diagnoses(
                    attempt_id, cause, secondary_cause, stage, severity, evidence,
                    fix, why_correct, why_given_wrong, by, student_override, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(attempt_id) DO UPDATE SET
                    cause = excluded.cause,
                    secondary_cause = excluded.secondary_cause,
                    stage = excluded.stage,
                    severity = excluded.severity,
                    evidence = excluded.evidence,
                    fix = excluded.fix,
                    why_correct = COALESCE(excluded.why_correct, diagnoses.why_correct),
                    why_given_wrong = COALESCE(excluded.why_given_wrong, diagnoses.why_given_wrong),
                    by = excluded.by,
                    student_override = excluded.student_override,
                    created_at = excluded.created_at
                """,
                (
                    d.attempt_id,
                    d.cause,
                    d.secondary_cause,
                    d.stage,
                    d.severity,
                    d.evidence,
                    d.fix,
                    d.why_correct,
                    d.why_given_wrong,
                    d.by,
                    1 if d.student_override else 0,
                    d.created_at or now_utc_iso(),
                ),
            )

    def save_coach_note(
        self,
        note_id: str,
        day: str,
        summary: str,
        do_next: str,
        tokens: dict[str, Any],
        raw_template: str | None = None,
        session_id: str | None = None,
        backend: str = "coach",
    ) -> None:
        with self.connect() as con:
            con.execute(
                """
                INSERT OR REPLACE INTO coach_notes(
                    id, day, session_id, summary, do_next, tokens_json, raw_template, backend, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    note_id,
                    day,
                    session_id,
                    summary,
                    do_next,
                    json.dumps(tokens),
                    raw_template,
                    backend,
                    now_utc_iso(),
                ),
            )

    def add_note(self, text: str, question_id: str | None = None, attempt_id: str | None = None, author: str = "student") -> int:
        with self.connect() as con:
            cur = con.execute(
                "INSERT INTO notes(question_id, attempt_id, author, text, created_at) VALUES (?, ?, ?, ?, ?)",
                (question_id, attempt_id, author, text.strip(), now_utc_iso()),
            )
            return int(cur.lastrowid)

    def save_timer_run(self, exam_id: str, started_at: str, ended_at: str, sections_completed: int, notes: str = "") -> int:
        with self.connect() as con:
            cur = con.execute(
                "INSERT INTO timer_runs(exam_id, started_at, ended_at, sections_completed, notes) VALUES (?, ?, ?, ?, ?)",
                (exam_id, started_at, ended_at, int(sections_completed), notes),
            )
            return int(cur.lastrowid)

    def fetch_questions(self, exam_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as con:
            if exam_id:
                rows = con.execute("SELECT * FROM questions WHERE exam_id = ?", (exam_id,)).fetchall()
            else:
                rows = con.execute("SELECT * FROM questions").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["choices"] = json.loads(d.pop("choices_json") or "[]")
                d["multi_part"] = bool(d["multi_part"])
                out.append(d)
            return out

    def fetch_attempts(self, exam_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as con:
            sql = """
                SELECT a.*, q.section, q.qtype, q.difficulty, q.p_takers, q.prompt,
                       q.choices_json, q.answer_key, q.explanation, q.source_url, q.multi_part,
                       d.cause, d.secondary_cause, d.stage, d.severity, d.evidence, d.fix,
                       d.why_correct, d.why_given_wrong, d.by AS diagnosis_by, d.student_override
                FROM attempts a
                JOIN questions q ON q.id = a.question_id
                LEFT JOIN diagnoses d ON d.attempt_id = a.id
            """
            args: tuple[Any, ...] = ()
            if exam_id:
                sql += " WHERE a.exam_id = ?"
                args = (exam_id,)
            sql += " ORDER BY a.answered_at ASC, a.id ASC"
            rows = con.execute(sql, args).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["correct"] = None if d["correct"] is None else bool(d["correct"])
                d["aided"] = bool(d["aided"])
                d["multi_part"] = bool(d["multi_part"])
                d["student_override"] = bool(d["student_override"]) if d["student_override"] is not None else False
                d["eliminated"] = json.loads(d.pop("eliminated_json") or "[]")
                d["parts"] = json.loads(d.pop("parts_json") or "{}")
                d["choices"] = json.loads(d.pop("choices_json") or "[]")
                out.append(d)
            return out

    def fetch_coach_notes(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT * FROM coach_notes ORDER BY day DESC, created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["tokens"] = json.loads(d.pop("tokens_json") or "{}")
                out.append(d)
            return out

    def fetch_imports(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM imports ORDER BY created_at DESC LIMIT ?", (int(limit),)).fetchall()
            return [dict(r) for r in rows]

    def import_records(
        self,
        records: list[dict[str, Any]],
        pack: ExamPack,
        source: str = "csv",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate all rows against the exam pack before writing anything.

        Returns counts of valid questions, misses, added/skipped attempts, and
        any row-level validation errors. Nothing is committed if any row fails.
        """
        validated: list[tuple[QuestionRow, AttemptRow, DiagnosisRow | None]] = []
        errors: list[dict[str, Any]] = []

        for idx, rec in enumerate(records, start=1):
            try:
                q_in = {
                    "id": rec.get("question_id") or rec.get("id"),
                    "exam_id": rec.get("exam_id") or pack.id,
                    "section": rec.get("section"),
                    "qtype": rec.get("qtype"),
                    "difficulty": rec.get("difficulty", 2),
                    "source": rec.get("source") or source,
                    "source_url": rec.get("source_url"),
                    "prompt": rec.get("prompt"),
                    "choices": rec.get("choices") or [],
                    "answer_key": rec.get("answer_key"),
                    "explanation": rec.get("explanation"),
                    "p_takers": rec.get("p_takers"),
                }
                q_row = validate_question(q_in, pack)

                # Deterministic fallback attempt id so re-importing the same CSV adds nothing.
                aid = str(rec.get("attempt_id") or "").strip()
                if not aid:
                    sig = f"{q_row.id}|{rec.get('session_id')}|{rec.get('answered_at')}|{rec.get('given') or ''}"
                    aid = "att_" + hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]

                a_in = {
                    "id": aid,
                    "question_id": q_row.id,
                    "exam_id": pack.id,
                    "session_id": rec.get("session_id") or f"sess_{str(rec.get('answered_at') or '')[:10]}",
                    "answered_at": rec.get("answered_at"),
                    "given": rec.get("given"),
                    "correct": rec.get("correct"),
                    "seconds": rec.get("seconds"),
                    "clock": rec.get("clock") or "untimed",
                    "mode": rec.get("mode") or ("section" if str(rec.get("clock") or "").lower() == "section" else "drill"),
                    "source": rec.get("source") or source,
                    "confidence": rec.get("confidence"),
                    "aided": rec.get("aided", False),
                    "eliminated": rec.get("eliminated") or [],
                    "parts": rec.get("parts") or {},
                    "section_position": rec.get("section_position"),
                    "platform_test_id": rec.get("platform_test_id"),
                    "session_started_at": rec.get("session_started_at"),
                    "session_ended_at": rec.get("session_ended_at"),
                }
                a_row = validate_attempt(a_in, pack)

                d_row = None
                if rec.get("cause"):
                    d_row = validate_diagnosis(
                        {
                            "attempt_id": a_row.id,
                            "cause": rec["cause"],
                            "secondary_cause": rec.get("secondary_cause"),
                            "stage": rec.get("stage"),
                            "severity": rec.get("severity") or "skill_gap",
                            "evidence": rec.get("evidence") or "Imported with session log.",
                            "fix": rec.get("fix") or "Review cause habit before next timed set.",
                            "by": rec.get("diagnosis_by") or "import",
                        },
                        pack,
                        section_id=q_row.section,
                    )
                validated.append((q_row, a_row, d_row))
            except ContractError as exc:
                errors.append({"row": idx, "error": str(exc)})

        missed_count = sum(1 for _, a, _ in validated if a.correct is False)
        result: dict[str, Any] = {
            "total": len(records),
            "valid": len(validated),
            "missed": missed_count,
            "unclear": len(errors),
            "errors": errors,
            "added": 0,
            "skipped": 0,
            "dry_run": dry_run,
        }
        if errors or dry_run:
            return result

        added = 0
        skipped = 0
        for q_row, a_row, d_row in validated:
            self.upsert_question(q_row)
            if self.insert_attempt(a_row):
                added += 1
            else:
                skipped += 1
            if d_row:
                self.upsert_diagnosis(d_row)

        payload_hash = hashlib.sha256(
            json.dumps([a.id for _, a, _ in validated]).encode("utf-8")
        ).hexdigest()[:16]
        with self.connect() as con:
            con.execute(
                "INSERT INTO imports(source, file_hash, rows_added, rows_skipped, created_at) VALUES (?, ?, ?, ?, ?)",
                (source, payload_hash, added, skipped, now_utc_iso()),
            )
        result["added"] = added
        result["skipped"] = skipped
        return result

    def import_csv_text(self, csv_text: str, pack: ExamPack, source: str = "csv", dry_run: bool = False) -> dict[str, Any]:
        reader = csv.DictReader(csv_text.splitlines())
        records = [dict(row) for row in reader if any((v or "").strip() for v in row.values())]
        return self.import_records(records, pack=pack, source=source, dry_run=dry_run)
