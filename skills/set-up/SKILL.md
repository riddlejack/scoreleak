---
name: set-up
description: Initialize ScoreLeak for a student preparing for the LSAT, GRE, GMAT, SAT, or ACT, keeping personal records outside the repository.
---

# Set Up ScoreLeak

Run the deterministic installer and initializer first. Do not improvise custom scripts when the built-in CLI already handles setup.

## Steps

1. Confirm Python 3.11+ is available (`python3 --version`). ScoreLeak uses only the Python standard library and SQLite — never compile native packages or ask for prep-site passwords.
2. Verify installation or run directly:
   - Demo first (no account needed): `uvx scoreleak demo` or `python3 -m scoreleak demo`
   - Initialize the student's own profile (stored outside the repo at `~/.scoreleak` or `$SCORELEAK_HOME`):
     ```bash
     scoreleak init --exam <lsat|gre|gmat|sat|act> --target "<target score>" --test-date YYYY-MM-DD --timezone "<IANA tz>"
     ```
3. Ask only for missing fields (exam, target score, test date, hours/week, timezone). "Not sure" is allowed for target and test date.
4. Connect MCP if the user is running Claude Code or Codex:
   ```json
   {
     "mcpServers": {
       "scoreleak": {
         "command": "scoreleak",
         "args": ["mcp"]
       }
     }
   }
   ```
5. Hand off to `import-session` to load the student's first practice session and verify row counts before saving.
