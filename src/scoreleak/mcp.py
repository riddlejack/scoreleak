"""Stateless MCP server (stdio + HTTP JSON-RPC 2.0) for Claude Code, Codex, and MCP clients.

CRITICAL ANSWER-KEY RULE (fixes Study Hub's redo leak):
  Answer keys and explanations are STRICTLY WITHHELD whenever:
    1. The student has not attempted the question yet, OR
    2. `for_redo=True` is passed, OR
    3. The student's latest attempt on the question is a miss (an open miss
       awaiting cold redo), unless `reveal_after_attempt=True` is explicitly
       requested after finishing review.
"""
from __future__ import annotations

import json
import sys
from typing import Any

from scoreleak.analytics import compute_dashboard
from scoreleak.contract import validate_attempt, validate_question
from scoreleak.store import Store, now_utc_iso

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "overview",
        "description": (
            "Where the student stands: exam, target score, projected misses per test, top leaks ranked by "
            "misses a test, difficulty-adjusted real vs false weak types, stamina sittings, and recent sessions. "
            "Call this first."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_problems",
        "description": "Search attempted questions by section, type, cause, or result (missed, open, right, slow).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "section": {"type": "string"},
                "qtype": {"type": "string"},
                "cause": {"type": "string"},
                "result": {"type": "string", "enum": ["missed", "open", "right", "slow"]},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "get_problem",
        "description": (
            "Inspect one question with attempts and diagnoses. Answer keys are strictly withheld before a first "
            "attempt AND withheld on redos (whenever the latest attempt is still wrong or for_redo=true)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "for_redo": {"type": "boolean", "default": False},
                "reveal_key": {"type": "boolean", "default": False},
            },
            "required": ["id"],
        },
    },
    {
        "name": "redo_queue",
        "description": "Missed questions ready for cold blind review (answer keys withheld by default).",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 10}},
        },
    },
    {
        "name": "mastery_status",
        "description": "Mastery closure states (never, shaky, learning, secure, due) for question types and error causes.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "record_note",
        "description": "Attach a study note or student explanation to a question or attempt.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "question_id": {"type": "string"},
                "attempt_id": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["text"],
        },
    },
]


def question_brief_safe(
    store: Store,
    question_id: str,
    for_redo: bool = False,
    reveal_key: bool = False,
) -> dict[str, Any] | None:
    """Return a question brief while strictly withholding keys before first try AND on redos."""
    with store.connect() as con:
        q = con.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q:
            return None
        attempts = [
            dict(r)
            for r in con.execute(
                """
                SELECT a.id, a.answered_at, a.given, a.correct, a.seconds, a.clock, a.mode, a.confidence, a.aided,
                       d.cause, d.stage, d.severity, d.evidence, d.fix
                FROM attempts a
                LEFT JOIN diagnoses d ON d.attempt_id = a.id
                WHERE a.question_id = ?
                ORDER BY a.answered_at ASC
                """,
                (question_id,),
            ).fetchall()
        ]
        notes = [
            dict(r)
            for r in con.execute(
                "SELECT author, text, created_at FROM notes WHERE question_id = ? ORDER BY created_at ASC",
                (question_id,),
            ).fetchall()
        ]

    answered = [a for a in attempts if a["correct"] is not None]
    has_attempt = bool(answered)
    latest_is_miss = bool(answered and answered[-1]["correct"] == 0)

    # Withhold key if: never answered, explicitly a redo, OR latest attempt is an open miss (unless explicitly revealed).
    withhold = (not has_attempt) or for_redo or (latest_is_miss and not reveal_key)

    brief: dict[str, Any] = {
        "id": q["id"],
        "exam_id": q["exam_id"],
        "section": q["section"],
        "qtype": q["qtype"],
        "difficulty": q["difficulty"],
        "source": q["source"],
        "source_url": q["source_url"],
        "prompt": q["prompt"],
        "choices": json.loads(q["choices_json"] or "[]"),
        "attempts": [
            {
                "id": a["id"],
                "answered_at": a["answered_at"],
                "given": a["given"],
                "correct": None if a["correct"] is None else bool(a["correct"]),
                "seconds": a["seconds"],
                "clock": a["clock"],
                "mode": a["mode"],
                "cause": None if withhold else a["cause"],
                "fix": None if withhold else a["fix"],
            }
            for a in attempts
        ],
        "notes": notes,
        "key_withheld": withhold,
    }
    if withhold:
        reason = (
            "Redo in progress: answer key and diagnosis withheld so the student can re-solve cold."
            if (for_redo or latest_is_miss)
            else "No attempt recorded yet: answer key withheld. Coach Socratically without giving it away."
        )
        brief["answer_key"] = f"WITHHELD — {reason}"
        brief["explanation"] = None
    else:
        brief["answer_key"] = q["answer_key"]
        brief["explanation"] = q["explanation"]
    return brief


def call_tool(store: Store, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments or {}
    pack = store.active_exam()
    profile = store.get_profile() or {"exam_id": pack.id, "timezone": "UTC"}

    if name == "overview":
        attempts = store.fetch_attempts(pack.id)
        dash = compute_dashboard(attempts, pack, profile, store.fetch_coach_notes(limit=3))
        return {
            "profile": dash["profile"],
            "exam": {"id": pack.id, "name": pack.name, "scored_questions": pack.scale.get("scored_questions")},
            "headline": dash["headline"],
            "top_leaks": [t for t in dash["mastery"]["types"] if t["answers"] > 0][:6],
            "top_causes": dash["causes"][:6],
            "difficulty_adjusted_real_leaks": [
                t for t in dash["difficulty_adjusted_types"] if t["verdict"] == "real_leak"
            ],
            "difficulty_mirages": [
                t for t in dash["difficulty_adjusted_types"] if t["verdict"] == "difficulty_mirage"
            ],
            "stamina": dash["sittings"]["stamina"],
            "stitched_tests": dash["sittings"]["stitched_tests"],
            "latest_coach_note": dash["coach_notes"][0] if dash["coach_notes"] else None,
        }

    if name == "search_problems":
        attempts = store.fetch_attempts(pack.id)
        by_q: dict[str, list[dict[str, Any]]] = {}
        for a in attempts:
            by_q.setdefault(a["question_id"], []).append(a)
        limit = min(int(args.get("limit", 20)), 50)
        res_filter = args.get("result")
        out = []
        for qid, q_atts in by_q.items():
            last = q_atts[-1]
            if args.get("section") and last["section"] != args["section"]:
                continue
            if args.get("qtype") and last["qtype"] != args["qtype"]:
                continue
            if args.get("cause") and not any(a.get("cause") == args["cause"] for a in q_atts):
                continue
            ever_missed = any(a["correct"] is False for a in q_atts)
            latest_open = last["correct"] is False
            budget = pack.section_budget_seconds(last["section"])
            is_slow = any((a.get("seconds") or 0) > 1.5 * budget for a in q_atts)
            if res_filter == "missed" and not ever_missed:
                continue
            if res_filter == "open" and not latest_open:
                continue
            if res_filter == "right" and last["correct"] is not True:
                continue
            if res_filter == "slow" and not is_slow:
                continue
            out.append(
                {
                    "id": qid,
                    "section": last["section"],
                    "qtype": last["qtype"],
                    "difficulty": last["difficulty"],
                    "attempts": len(q_atts),
                    "latest_correct": last["correct"],
                    "latest_seconds": last["seconds"],
                    "cause": last.get("cause") if not latest_open else None,
                }
            )
            if len(out) >= limit:
                break
        return {"problems": out, "count": len(out)}

    if name == "get_problem":
        qid = str(args.get("id") or "").strip()
        brief = question_brief_safe(
            store,
            qid,
            for_redo=bool(args.get("for_redo", False)),
            reveal_key=bool(args.get("reveal_key", False)),
        )
        if not brief:
            raise ValueError(f"Question {qid!r} not found")
        return brief

    if name == "redo_queue":
        attempts = store.fetch_attempts(pack.id)
        by_q: dict[str, list[dict[str, Any]]] = {}
        for a in attempts:
            if a["correct"] is not None:
                by_q.setdefault(a["question_id"], []).append(a)
        limit = min(int(args.get("limit", 10)), 30)
        queue = []
        for qid, q_atts in by_q.items():
            last = q_atts[-1]
            if last["correct"] is False:
                brief = question_brief_safe(store, qid, for_redo=True)
                if brief:
                    queue.append(brief)
            if len(queue) >= limit:
                break
        return {"queue": queue, "count": len(queue), "note": "All keys withheld for cold redo."}

    if name == "mastery_status":
        attempts = store.fetch_attempts(pack.id)
        dash = compute_dashboard(attempts, pack, profile)
        return dash["mastery"]

    if name == "record_note":
        text = str(args.get("text") or "").strip()
        if not text:
            raise ValueError("Note text is required")
        nid = store.add_note(
            text=text,
            question_id=args.get("question_id"),
            attempt_id=args.get("attempt_id"),
            author="mcp",
        )
        return {"ok": True, "note_id": nid, "created_at": now_utc_iso()}

    raise ValueError(f"Unknown MCP tool {name!r}")


def handle_rpc(store: Store, msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message (works identically over stdio and HTTP)."""
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "scoreleak", "version": "0.1.0"},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            payload = call_tool(store, tool_name, tool_args)
            result = {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                "isError": False,
            }
        elif method == "ping":
            result = {}
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def serve_stdio(store: Store) -> int:
    """Run MCP over stdin/stdout (newline-delimited JSON-RPC)."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            resp = handle_rpc(store, msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0
