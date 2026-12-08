"""Code-checked AI coach verifier and applier.

Every coach response is verified deterministically before touching SQLite:
  1. Schema shape & exact `run_id` match.
  2. Stale-record guard: if the store changed since the brief was created, drop
     the note rather than writing stale numbers.
  3. Diagnoses: attempt must be in `pending_misses`; cause & stage must belong
     to the active ExamPack; arithmetic equations are evaluated via safe AST;
     any stray number not in the question/answer/time/budget/valid-equation is
     rejected (no hallucinated numbers!).
  4. Coach notes (`summary`, `do_next`): ZERO raw digits and ZERO number words
     permitted; every `{{token}}` must exist in `brief['tokens']` and is
     substituted strictly by Python code.
"""
from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass, field
from typing import Any

from scoreleak.coach.brief import OUTPUT_SCHEMA
from scoreleak.contract import ContractError, validate_diagnosis
from scoreleak.exams import ExamPack
from scoreleak.store import Store

TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}")
NUM_RE = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w])")
NUMBER_WORDS_RE = re.compile(
    r"\b(zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    r"hundred|thousand|percent|per cent)\b",
    re.I,
)
EQUATION_RE = re.compile(
    r"([\d(][\d\s.,+\-−–×x*/÷^()]*?[\d)])\s*(=|≈)\s*(-?\d[\d,]*(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)"
)
MSS_RE = re.compile(r"(?<![\d.:])(\d{1,2}):([0-5]\d)(?![\d:])")

SAFE_OPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.Pow: lambda a, b: a**b if abs(b) <= 12 else float("nan"),
}


@dataclass
class CheckReport:
    ok: bool
    accepted_diagnoses: list[dict[str, Any]] = field(default_factory=list)
    rejected_diagnoses: list[dict[str, Any]] = field(default_factory=list)
    accepted_note: dict[str, Any] | None = None
    note_errors: list[str] = field(default_factory=list)
    global_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "accepted_diagnoses": len(self.accepted_diagnoses),
            "rejected_diagnoses": self.rejected_diagnoses,
            "note_accepted": self.accepted_note is not None,
            "note_errors": self.note_errors,
            "global_errors": self.global_errors,
        }


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_ast(node.operand)
    if isinstance(node, ast.BinOp) and type(node.op) in SAFE_OPS:
        return SAFE_OPS[type(node.op)](_eval_ast(node.left), _eval_ast(node.right))
    raise ValueError("Unsupported arithmetic node")


def numbers_in(text: str) -> list[float]:
    out: list[float] = []
    for m in NUM_RE.finditer(text or ""):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def checked_equations(text: str) -> tuple[set[float], list[str]]:
    """Verify inline arithmetic calculations; return (verified_numbers, bad_equations)."""
    ok_nums: set[float] = set()
    bad: list[str] = []
    for m in EQUATION_RE.finditer(text or ""):
        lhs, sign, rhs = m.group(1), m.group(2), m.group(3)
        if not re.search(r"[+\-−–×x*/÷^]", lhs.strip("()").replace(" ", "")[1:]):
            continue
        expr = (
            lhs.replace(",", "")
            .replace("−", "-")
            .replace("–", "-")
            .replace("×", "*")
            .replace("÷", "/")
            .replace("^", "**")
        )
        expr = re.sub(r"(?<=\d)\s*x\s*(?=[\d(])", "*", expr)
        try:
            val = _eval_ast(ast.parse(expr, mode="eval").body)
            num, _, den = rhs.replace(",", "").partition("/")
            want = float(num) / float(den) if den else float(num)
        except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
            continue
        places = len(rhs.split(".")[1]) if "." in rhs and "/" not in rhs else 0
        is_right = math.isclose(val, want, rel_tol=1e-9, abs_tol=1e-9) or (
            (sign == "≈" or places > 0) and round(val, places) == round(want, places)
        )
        if is_right:
            ok_nums |= set(numbers_in(lhs)) | set(numbers_in(rhs)) | {want}
        else:
            bad.append(m.group(0))
    return ok_nums, bad


def _times_to_seconds(text: str, allowed: set[float]) -> str:
    def repl(m: re.Match[str]) -> str:
        secs = int(m.group(1)) * 60 + int(m.group(2))
        return str(secs) if float(secs) in allowed else m.group(0)

    return MSS_RE.sub(repl, text or "")


def allowed_numbers_for_miss(miss: dict[str, Any]) -> set[float]:
    pool_parts = [
        str(miss.get("prompt") or ""),
        " ".join(str(c) for c in (miss.get("choices") or [])),
        str(miss.get("explanation") or ""),
        str(miss.get("given") or ""),
        str(miss.get("answer_key") or ""),
        str(miss.get("seconds") or ""),
        str(miss.get("budget_seconds") or ""),
        str(miss.get("difficulty") or ""),
    ]
    return set(numbers_in(" ".join(pool_parts)))


def check_diagnosis_numbers(text: str, allowed: set[float]) -> list[str]:
    norm = _times_to_seconds(text, allowed)
    ok_eq, bad_eq = checked_equations(norm)
    errs = [f"wrong calculation: {b}" for b in bad_eq]
    stray = [n for n in numbers_in(norm) if n not in allowed and n not in ok_eq and abs(n) not in allowed]
    if stray:
        fmt = ", ".join(str(int(x)) if x.is_integer() else str(x) for x in stray[:6])
        errs.append(f"unverified numbers not in record: {fmt}")
    return errs


def _is_type(val: Any, t: str) -> bool:
    return {
        "object": isinstance(val, dict),
        "array": isinstance(val, list),
        "string": isinstance(val, str),
        "integer": isinstance(val, int) and not isinstance(val, bool),
        "number": isinstance(val, (int, float)) and not isinstance(val, bool),
        "boolean": isinstance(val, bool),
        "null": val is None,
    }[t]


def shape_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errs: list[str] = []
    types = schema.get("type")
    if types:
        t_list = types if isinstance(types, list) else [types]
        if not any(_is_type(value, t) for t in t_list):
            return [f"{path}: expected {'/'.join(t_list)}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} not in allowed enum"]
    if isinstance(value, str) and "maxLength" in schema and len(value) > int(schema["maxLength"]):
        errs.append(f"{path}: exceeds maxLength {schema['maxLength']}")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append(f"{path}: missing required key {req!r}")
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs.extend(shape_errors(v, props[k], f"{path}.{k}"))
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected field {k!r}")
    if isinstance(value, list) and "items" in schema:
        for idx, item in enumerate(value):
            errs.extend(shape_errors(item, schema["items"], f"{path}[{idx}]"))
    return errs


def resolve_digit_free_text(template: str, tokens: dict[str, str], field_name: str) -> tuple[str | None, list[str]]:
    """Verify template contains no raw digits or number words, and substitute `{{tokens}}`."""
    errs: list[str] = []
    unknown_tokens: list[str] = []

    def check_tok(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in tokens:
            unknown_tokens.append(key)
        return "TOKEN_OK"

    stripped = TOKEN_RE.sub(check_tok, template or "")
    if unknown_tokens:
        errs.append(f"{field_name}: unknown fact tokens: {', '.join(unknown_tokens)}")
    raw_digits = numbers_in(stripped)
    if raw_digits:
        errs.append(f"{field_name}: raw digits forbidden (use {{{{token}}}} placeholders instead)")
    words = NUMBER_WORDS_RE.findall(stripped)
    if words:
        errs.append(f"{field_name}: spelled-out number words forbidden ({', '.join(words[:4])})")
    if errs:
        return None, errs

    rendered = TOKEN_RE.sub(lambda m: str(tokens[m.group(1)]), template)
    return rendered, []


def check_coach_output(
    output: dict[str, Any],
    brief: dict[str, Any],
    pack: ExamPack,
    current_attempt_count: int | None = None,
) -> CheckReport:
    """Validate model JSON against the brief and ExamPack without mutating the store."""
    report = CheckReport(ok=False)

    s_errs = shape_errors(output, OUTPUT_SCHEMA)
    if s_errs:
        report.global_errors.extend(s_errs)
        return report

    if output.get("run_id") != brief.get("run_id"):
        report.global_errors.append(
            f"run_id mismatch: got {output.get('run_id')!r}, expected {brief.get('run_id')!r}"
        )
        return report

    pending_by_id = {m["attempt_id"]: m for m in brief.get("pending_misses") or []}
    seen_aids: set[str] = set()

    for dx in output.get("diagnoses") or []:
        aid = dx["attempt_id"]
        if aid in seen_aids:
            report.rejected_diagnoses.append({"attempt_id": aid, "errors": ["duplicate diagnosis in run"]})
            continue
        seen_aids.add(aid)
        miss = pending_by_id.get(aid)
        if not miss:
            report.rejected_diagnoses.append({"attempt_id": aid, "errors": ["attempt_id was not in brief pending_misses"]})
            continue

        errs: list[str] = []
        try:
            validate_diagnosis(dx, pack, section_id=miss["section"])
        except ContractError as exc:
            errs.append(str(exc))

        allowed = allowed_numbers_for_miss(miss)
        for fld in ("evidence", "fix", "why_correct", "why_given_wrong"):
            if dx.get(fld):
                errs.extend(f"{fld}: {e}" for e in check_diagnosis_numbers(dx[fld], allowed))

        if errs:
            report.rejected_diagnoses.append({"attempt_id": aid, "errors": errs})
        else:
            report.accepted_diagnoses.append(dict(dx))

    note = output.get("note")
    if note is not None:
        if current_attempt_count is not None and current_attempt_count != brief.get("attempt_count_snapshot"):
            report.note_errors.append("store activity changed since brief was built; dropping stale note")
        else:
            tokens = brief.get("tokens") or {}
            sum_text, sum_errs = resolve_digit_free_text(note["summary"], tokens, "summary")
            next_text, next_errs = resolve_digit_free_text(note["do_next"], tokens, "do_next")
            report.note_errors.extend(sum_errs + next_errs)
            if not report.note_errors and sum_text is not None and next_text is not None:
                report.accepted_note = {
                    "day": note["day"],
                    "summary": sum_text,
                    "do_next": next_text,
                    "raw_template": note["summary"],
                    "tokens": {k: tokens[k] for k in set(TOKEN_RE.findall(note["summary"] + " " + note["do_next"])) if k in tokens},
                }

    report.ok = not report.global_errors and (bool(report.accepted_diagnoses) or report.accepted_note is not None or not (output.get("diagnoses") or note))
    return report


def apply_checked_output(
    store: Store,
    output: dict[str, Any],
    brief: dict[str, Any],
    pack: ExamPack,
    backend: str = "coach",
    check_only: bool = False,
) -> CheckReport:
    """Check and selectively apply passing diagnoses and coach note to SQLite."""
    current_count = len(store.fetch_attempts(pack.id))
    report = check_coach_output(output, brief, pack, current_attempt_count=current_count)
    if check_only or report.global_errors:
        return report

    pending_by_id = {m["attempt_id"]: m for m in brief.get("pending_misses") or []}
    for dx in report.accepted_diagnoses:
        miss = pending_by_id[dx["attempt_id"]]
        d_row = validate_diagnosis({**dx, "by": backend}, pack, section_id=miss["section"])
        store.upsert_diagnosis(d_row)

    if report.accepted_note:
        n = report.accepted_note
        store.save_coach_note(
            note_id=f"note-{brief['run_id']}",
            day=n["day"],
            summary=n["summary"],
            do_next=n["do_next"],
            tokens=n["tokens"],
            raw_template=n["raw_template"],
            backend=backend,
        )

    return report
