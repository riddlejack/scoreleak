"""Allow `python3 -m scoreleak ...`."""

from scoreleak.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
