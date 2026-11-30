"""Paths and environment, valid both from source and as a PyInstaller one-folder build.

Source:  resources = tools/r5plates/, app dir (logs, cache, settings) = tools/r5plates/
Frozen:  resources = <dist>/_internal/r5plates/, app dir = folder of the exe (next to it: logs/, cache/, settings.json)
"""
import json
import os
import string
import sys
import time

FROZEN = getattr(sys, "frozen", False)
PKG = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else PKG
RES_DIR = PKG                      # data/, template, licenses travel with the package in both modes


def logs_dir():
    return os.path.join(APP_DIR, "logs")


def cache_dir():
    return os.path.join(APP_DIR, "cache")


def table_path():
    return os.path.join(RES_DIR, "data", "plate_table.json")


def tool_paths(ddstools=None, repak=None):
    """(ddstools_root or None if bundled/importable, repak.exe)."""
    cfg = {}
    p = os.path.join(PKG, "config.json")
    if os.path.isfile(p):
        try:
            cfg = json.load(open(p, encoding="utf-8"))
        except Exception:
            cfg = {}
    if FROZEN:
        return None, repak or os.path.join(APP_DIR, "bin", "repak.exe")
    ddst = ddstools or os.environ.get("R5PLATES_DDSTOOLS") or cfg.get("ddstools")
    rp = repak or os.environ.get("R5PLATES_REPAK") or cfg.get("repak") or os.path.join(APP_DIR, "bin", "repak.exe")
    return ddst, rp


# ------------------------------------------------------------------------------------------------ settings
def _settings_file():
    return os.path.join(APP_DIR, "settings.json")


def load_settings():
    try:
        return json.load(open(_settings_file(), encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d):
    try:
        json.dump(d, open(_settings_file(), "w", encoding="utf-8"), indent=1)
    except Exception:
        pass


# ------------------------------------------------------------------------------------------------ game detection
def is_game_dir(d):
    return bool(d) and os.path.isdir(os.path.join(d, "ride5", "Content", "Paks"))


def _steam_libraries():
    libs = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            libs.append(winreg.QueryValueEx(k, name)[0])
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    out = []
    for s in libs:
        vdf = os.path.join(s, "steamapps", "libraryfolders.vdf")
        out.append(s)
        try:
            for line in open(vdf, encoding="utf-8", errors="ignore"):
                if '"path"' in line:
                    out.append(line.split('"')[3].replace("\\\\", "\\"))
        except OSError:
            pass
    return out


SKIP = {"windows", "$recycle.bin", "system volume information", "programdata", "recovery", "perflogs", "msocache"}


def detect_game(time_limit=4.0):
    """Best guess for the RIDE 5 folder, or None. Order: last used, Steam libraries, common paths, shallow drive scan."""
    last = load_settings().get("game")
    if is_game_dir(last):
        return last
    cands = []
    for lib in _steam_libraries():
        cands.append(os.path.join(lib, "steamapps", "common", "RIDE 5"))
    drives = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    for d in drives:
        for rel in (r"Program Files (x86)\Steam\steamapps\common\RIDE 5", r"SteamLibrary\steamapps\common\RIDE 5",
                    r"Program Files\Epic Games\RIDE5", r"Program Files\Epic Games\RIDE 5", r"Games\RIDE 5", "RIDE 5"):
            cands.append(os.path.join(d, rel))
    for c in cands:
        if is_game_dir(c):
            return c
    # shallow scan (depth <= 3) for a folder whose name contains "ride 5"/"ride5"
    t_end = time.time() + time_limit
    frontier = [(d, 0) for d in drives]
    while frontier and time.time() < t_end:
        path, depth = frontier.pop(0)
        try:
            with os.scandir(path) as it:
                for e in it:
                    if not e.is_dir(follow_symlinks=False) or e.name.lower() in SKIP:
                        continue
                    n = e.name.lower().replace(" ", "")
                    if "ride5" in n and is_game_dir(e.path):
                        return e.path
                    if depth < 2:
                        frontier.append((e.path, depth + 1))
        except OSError:
            continue
    return None
