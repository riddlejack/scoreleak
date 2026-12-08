"""ScoreLeak command-line interface."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from scoreleak.analytics import compute_dashboard
from scoreleak.coach.backends import BackendError, detect_available_backends, run_backend
from scoreleak.coach.brief import build_coach_brief, render_coach_prompt
from scoreleak.coach.checker import apply_checked_output
from scoreleak.contract import ContractError
from scoreleak.demo import seed_demo_store
from scoreleak.exams import ExamPackError, list_exams, load_exam, validate_exam_dir
from scoreleak.mcp import serve_stdio
from scoreleak.server import run_server
from scoreleak.store import Store


def _make_store(data_dir: str | None) -> Store:
    return Store(Path(data_dir).expanduser() if data_dir else None)


def cmd_demo(args: argparse.Namespace) -> int:
    # Demo runs in an isolated temporary folder by default so it never touches personal records.
    if args.data_dir:
        demo_dir = Path(args.data_dir).expanduser().resolve()
        store = Store(demo_dir, db_name="demo.db")
        if not store.fetch_attempts():
            seed_demo_store(store, exam_id=args.exam)
        return run_server(store, port=args.port, open_browser=not args.no_open, allow_demo_switch=True)

    with tempfile.TemporaryDirectory(prefix="scoreleak-demo-") as tmp:
        store = Store(Path(tmp), db_name="demo.db")
        seed_demo_store(store, exam_id=args.exam)
        return run_server(store, port=args.port, open_browser=not args.no_open, allow_demo_switch=True)


def cmd_init(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    prof = store.set_profile(
        exam_id=args.exam,
        display_name=args.name,
        target_score=args.target,
        test_date=args.test_date,
        hours_per_week=args.hours,
        tz_name=args.timezone,
        is_sample=False,
    )
    print(f"Initialized ScoreLeak for {prof['exam_id'].upper()} at {store.data_dir}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    if not store.get_profile():
        print("No student profile found. Run `scoreleak init --exam lsat` or try `scoreleak demo`.", file=sys.stderr)
        return 1
    return run_server(store, port=args.port, open_browser=not args.no_open, allow_demo_switch=False)


def cmd_import(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    pack = store.active_exam()
    csv_path = Path(args.file).expanduser().resolve()
    if not csv_path.is_file():
        print(f"File not found: {csv_path}", file=sys.stderr)
        return 1
    res = store.import_csv_text(csv_path.read_text(encoding="utf-8"), pack=pack, source=args.source, dry_run=args.dry_run)
    print(json.dumps(res, indent=2))
    return 1 if res["unclear"] > 0 else 0


def cmd_check_exam(args: argparse.Namespace) -> int:
    target = Path(args.target)
    if target.is_dir():
        pack = validate_exam_dir(target)
    else:
        pack = load_exam(args.target)
    print(
        f"OK: {pack.id} ({pack.full_name}) — {len(pack.sections)} sections, "
        f"{len(pack.types)} question types, {len(pack.causes)} miss causes"
    )
    return 0


def cmd_diagnose(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    pack = store.active_exam()
    brief = build_coach_brief(store, pack, max_misses=args.limit)

    if args.apply:
        raw = json.loads(Path(args.apply).read_text(encoding="utf-8"))
        report = apply_checked_output(store, raw, brief, pack, backend="paste", check_only=args.check_only)
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if report.ok else 1

    if args.backend == "paste":
        prompt = render_coach_prompt(brief)
        if args.out:
            Path(args.out).write_text(prompt, encoding="utf-8")
            print(f"Wrote paste prompt to {args.out}")
        else:
            print(prompt)
        return 0

    try:
        used_backend, output = run_backend(brief, backend=args.backend, model=args.model)
    except BackendError as exc:
        print(f"Coach backend error: {exc}", file=sys.stderr)
        return 1

    report = apply_checked_output(store, output, brief, pack, backend=used_backend, check_only=args.check_only)
    print(json.dumps({"backend": used_backend, **report.to_dict()}, indent=2))
    return 0 if report.ok else 1


def cmd_mcp(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    return serve_stdio(store)


def cmd_status(args: argparse.Namespace) -> int:
    store = _make_store(args.data_dir)
    prof = store.get_profile()
    if not prof:
        print(json.dumps({"initialized": False, "data_dir": str(store.data_dir), "available_exams": list_exams()}, indent=2))
        return 0
    pack = store.active_exam()
    dash = compute_dashboard(store.fetch_attempts(pack.id), pack, prof, store.fetch_coach_notes(limit=1))
    print(
        json.dumps(
            {
                "initialized": True,
                "data_dir": str(store.data_dir),
                "exam": pack.id,
                "headline": dash["headline"],
                "top_leak": dash["top_leak"],
                "backends": detect_available_backends(),
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scoreleak", description="Local-first error diagnosis coach for admissions exams.")
    p.add_argument("--data-dir", help="Override student data directory (default: ~/.scoreleak or $SCORELEAK_HOME)")
    sub = p.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Launch ScoreLeak immediately with a seeded sample student (no login required)")
    p_demo.add_argument("--exam", choices=["lsat", "gre"], default="lsat")
    p_demo.add_argument("--port", type=int, default=8765)
    p_demo.add_argument("--no-open", action="store_true")
    p_demo.set_defaults(func=cmd_demo)

    p_init = sub.add_parser("init", help="Initialize a student profile in ~/.scoreleak")
    p_init.add_argument("--exam", required=True, help="Exam pack id (lsat, gre, gmat, sat, act)")
    p_init.add_argument("--name", default="Student")
    p_init.add_argument("--target", default=None)
    p_init.add_argument("--test-date", default=None)
    p_init.add_argument("--hours", type=float, default=10.0)
    p_init.add_argument("--timezone", default="UTC")
    p_init.set_defaults(func=cmd_init)

    p_serve = sub.add_parser("serve", help="Start the local ScoreLeak web coach on 127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--no-open", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    p_imp = sub.add_parser("import", help="Validate and import a CSV session log")
    p_imp.add_argument("file", help="Path to CSV file")
    p_imp.add_argument("--source", default="csv")
    p_imp.add_argument("--dry-run", action="store_true")
    p_imp.set_defaults(func=cmd_import)

    p_ce = sub.add_parser("check-exam", help="Validate an exam pack by id or directory path")
    p_ce.add_argument("target")
    p_ce.set_defaults(func=cmd_check_exam)

    p_dx = sub.add_parser("diagnose", help="Run the code-checked AI coach on pending misses")
    p_dx.add_argument("--backend", default="auto", choices=["auto", "anthropic", "openai", "gemini", "claude", "codex", "paste"])
    p_dx.add_argument("--model", default=None)
    p_dx.add_argument("--limit", type=int, default=12)
    p_dx.add_argument("--out", default=None, help="Write paste prompt to file")
    p_dx.add_argument("--apply", default=None, help="Check and apply a JSON response file")
    p_dx.add_argument("--check-only", action="store_true")
    p_dx.set_defaults(func=cmd_diagnose)

    p_mcp = sub.add_parser("mcp", help="Run the stdio MCP server (answer keys withheld on redos)")
    p_mcp.set_defaults(func=cmd_mcp)

    p_st = sub.add_parser("status", help="Print JSON summary of student record and available backends")
    p_st.set_defaults(func=cmd_status)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ContractError, ExamPackError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
