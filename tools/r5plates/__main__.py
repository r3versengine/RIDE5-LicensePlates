"""CLI:
  build    --game "<RIDE 5 folder>" --plate plate.png [--mode fit|fill] [--out DIR] [--dry-run]
  remove   --game "<RIDE 5 folder>" [--out DIR]
  coverage                                   (list the bikes the tool covers)
No arguments -> GUI.
"""
import argparse
import os
import sys


class _SafeOut:
    """stdout wrapper that never raises (closed pipe / invalid handle at exit)."""
    def __init__(self, f):
        self.f = f

    def write(self, s):
        try:
            return self.f.write(s)
        except (OSError, ValueError):
            return 0

    def flush(self):
        try:
            self.f.flush()
        except (OSError, ValueError):
            pass


def _attach_console():
    """Windowed exe started from a terminal: print to that terminal."""
    if sys.stdout is not None:
        return
    try:
        import ctypes
        import msvcrt
        k = ctypes.windll.kernel32
        k.GetStdHandle.restype = ctypes.c_void_p
        h = k.GetStdHandle(-11)                        # inherited stdout (pipe/file redirect)
        if h and h != ctypes.c_void_p(-1).value and k.GetFileType(ctypes.c_void_p(h)) in (1, 3):   # disk or pipe
            fd = msvcrt.open_osfhandle(h, os.O_WRONLY)
            sys.stdout = _SafeOut(open(fd, "w", encoding="utf-8", errors="replace", closefd=False))
            sys.stderr = sys.stdout
            return
        if k.AttachConsole(-1):
            sys.stdout = _SafeOut(open("CONOUT$", "w", encoding="utf-8", errors="replace"))
            sys.stderr = sys.stdout
            return
    except Exception:
        pass
    sys.stdout = open(os.devnull, "w"); sys.stderr = sys.stdout


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] == "gui" or argv[0].startswith("--"):
        from .gui import run_gui
        return run_gui([x for x in argv if x != "gui"])
    _attach_console()
    ap = argparse.ArgumentParser(prog="RIDE5-LicensePlates", description="RIDE 5 license plate pack builder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the plate pak and install it into ~mods")
    b.add_argument("--game", required=True, help="RIDE 5 install folder (the one containing ride5.exe)")
    b.add_argument("--plate", required=True, help="your plate image (PNG or JPG, at least 100 px)")
    b.add_argument("--mode", choices=("fit", "fill"), default="fill",
                   help="fill = cover the whole plate area (default); fit = keep image shape, dark bars")
    b.add_argument("--out", help="write the pak here instead of installing it into ~mods")
    b.add_argument("--dry-run", action="store_true", help="check everything, write nothing")
    b.add_argument("--work", help="temp folder (default: system temp)")
    b.add_argument("--workers", type=int, help="parallel workers (default: CPU count - 1)")
    for hidden in ("--table", "--ddstools", "--repak"):
        b.add_argument(hidden, help=argparse.SUPPRESS)
    b.add_argument("--limit", type=int, help=argparse.SUPPRESS)
    b.add_argument("--keep-work", action="store_true", help=argparse.SUPPRESS)
    r = sub.add_parser("remove", help="delete the plate pak")
    r.add_argument("--game", help="RIDE 5 install folder")
    r.add_argument("--out", help="folder to remove it from instead of ~mods")
    sub.add_parser("coverage", help="list covered bikes")
    a = ap.parse_args(argv)

    from . import build as engine
    if a.cmd == "coverage":
        t = engine.load_table()
        for n in sorted(engine.covered_bikes(t)):
            print(n)
        return 0
    if a.cmd == "remove":
        if not a.game and not a.out:
            print("ERROR: give --game or --out"); return 2
        try:
            rm = engine.remove(a.game, a.out)
        except engine.BuildError as e:
            print(f"ERROR: {e}"); return 2
        print("\n".join(f"removed: {p}" for p in rm) or "nothing to remove")
        return 0
    log = engine.new_log("build")
    try:
        res = engine.build(vars(a), log)
        if res.get("pak"):
            print(f"Done - {res['bikes_done']} bikes, {res['patched']} textures. Pak: {res['pak']}")
        return 0
    except engine.BuildError as e:
        log(f"\nERROR: {e}")
        return 2
    finally:
        log(f"  log: {log.path}")
        log.close()


if __name__ == "__main__":
    sys.exit(main())
