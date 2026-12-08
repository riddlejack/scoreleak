"""Code-checked AI coach: brief -> backend -> checker -> apply."""

from scoreleak.coach.brief import build_coach_brief, render_coach_prompt
from scoreleak.coach.checker import CheckReport, apply_checked_output, check_coach_output

__all__ = [
    "CheckReport",
    "apply_checked_output",
    "build_coach_brief",
    "check_coach_output",
    "render_coach_prompt",
]
