"""PyInstaller entry point for RIDE5-LicensePlates.exe (GUI without arguments, CLI with build/remove/coverage)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()          # worker processes of the frozen exe
    from r5plates.__main__ import main
    sys.exit(main())
