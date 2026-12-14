"""Run from the repository root with python -m showcase."""

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

    from .runner import main

    raise SystemExit(main())
