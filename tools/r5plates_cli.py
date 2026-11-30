"""Launcher for the r5plates package (works with `python -I`): python -I tools/r5plates_cli.py build --game ... --plate ..."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    from r5plates.__main__ import main
    sys.exit(main())
