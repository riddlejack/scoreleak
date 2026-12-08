---
name: diagnose
description: Diagnose pending exam misses using ScoreLeak's structured cause codebook and code-checked JSON contract (zero hallucinated numbers).
---

# Diagnose Misses (Code-Checked)

ScoreLeak separates numbers (computed by code) from judgment (cause diagnosis and concise synthesis). Every output passes `scoreleak.coach.checker` before touching SQLite.

## Workflow

1. Generate the current brief containing pending misses, allowed cause codes, and verified fact tokens:
   ```bash
   scoreleak diagnose --backend paste --out /tmp/brief.txt
   ```
   Or inspect via MCP (`overview`, `search_problems` with `result: "open"`).
2. For each miss in `pending_misses`:
   - Work the question yourself first (if prompt text is present) to verify why the key is right and the student's choice fails.
   - Assign a `cause` (and optional `secondary_cause`) strictly from `allowed_causes` for that section, a valid `stage`, and `severity` (`slip`, `skill_gap`, or `hard_item`).
   - Write concrete `evidence` and an actionable `fix`. Any number in `evidence` or `fix` must come verbatim from the question, given answer, time, section budget, or an exact arithmetic equation.
   - Word inferences honestly ("likely", "consistent with", "suggests"). When a student overrides a diagnosis, the student's account wins.
3. For the optional `note` (`summary`, `do_next`):
   - NEVER type digits or spelled-out number words (`2`, `five`, `percent`).
   - Reference every number exclusively through `{{TOKEN}}` placeholders from `brief.tokens`.
4. Verify and apply through the checker:
   ```bash
   scoreleak diagnose --apply /tmp/result.json
   ```
   If any item is rejected, read the checker error, fix the specific violation, and re-apply.
