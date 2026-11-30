"""Find which pak provides each game file (load-order aware) and detect other mods.

Load order model (UE 4.27 FPakPlatformFile, from engine source; in-game confirmation pending):
- every pak under <Project>/Content/ gets base order 3 (base paks and ~mods alike),
- a name ending in "_P.pak" adds 100 * ChunkVersion, where ChunkVersion = N+1 if the name ends in "_<N>_P.pak", else 1,
- the highest order wins; equal orders = undefined winner (reported as a conflict).
"""
import glob
import os
import pickle
import re

from .pak import PakFile

OUR_TAG = "LicensePlates"
MARKER = "r5plates_build.json"        # written into every pak we build (harmless non-asset file)


def is_own_pak(path_or_pak):
    """True for a pak made by this tool: name contains 'LicensePlates' or it holds our marker entry.
    Never used as a texture source, so rebuilds always start from the original liveries."""
    if isinstance(path_or_pak, PakFile):
        pf, name = path_or_pak, path_or_pak.name
    else:
        pf, name = None, os.path.basename(path_or_pak)
    if OUR_TAG.lower() in name.lower():
        return True
    if pf is None:
        try:
            pf = PakFile(path_or_pak)
        except Exception:
            return False
    return any(k.endswith("/" + MARKER) or k == MARKER for k in pf.files)


def pak_order(name):
    order = 3
    if name.lower().endswith("_p.pak"):
        ver = 1
        m = re.search(r"_(\d+)_P\.pak$", name, re.I)
        if m and int(m.group(1)) >= 1:
            ver = int(m.group(1)) + 1
        order += 100 * ver
    return order


def list_paks(paks_dir):
    base = sorted(glob.glob(os.path.join(paks_dir, "*.pak")))
    mods = sorted(glob.glob(os.path.join(paks_dir, "~mods", "**", "*.pak"), recursive=True))
    return base, mods


class PakIndex:
    """All paks of the game, with a pickle cache keyed by (path, size, mtime)."""

    def __init__(self, paks_dir, cache_file=None, log=print):
        self.paks = []          # PakFile objects
        self.errors = []
        self.ignored = []       # our own paks (never a source)
        cache = {}
        if cache_file and os.path.isfile(cache_file):
            try:
                cache = pickle.load(open(cache_file, "rb"))
            except Exception:
                cache = {}
        base, mods = list_paks(paks_dir)
        new_cache = {}
        for p in base + mods:
            st = os.stat(p); key = (os.path.abspath(p), st.st_size, int(st.st_mtime))
            pf = cache.get(key)
            if pf is None:
                try:
                    pf = PakFile(p)
                except Exception as e:
                    self.errors.append(f"{os.path.relpath(p, paks_dir)}: {e}"); continue
            if not hasattr(pf, "lower"):
                pf.lower = {k.lower(): k for k in pf.files}      # UE paths are case-insensitive
            pf.is_mod = p in mods
            if is_own_pak(pf):
                self.ignored.append(os.path.basename(p))
                new_cache[key] = pf
                continue
            pf.order = pak_order(pf.name)
            new_cache[key] = pf
            self.paks.append(pf)
        if cache_file:
            try:
                pickle.dump(new_cache, open(cache_file, "wb"))
            except Exception:
                pass
        self.paks_dir = paks_dir

    def providers(self, path):
        lp = path.lower()
        return [p for p in self.paks if lp in p.lower]

    def resolve(self, path):
        """Case-insensitive. Returns (winner PakFile or None, real path in that pak, equal-order competitors whose
        content differs)."""
        cands = self.providers(path)
        if not cands:
            return None, None, []
        lp = path.lower()
        top = max(p.order for p in cands)
        best = [p for p in cands if p.order == top]
        # equal order: prefer a mod over a base pak (mods are what the user installed on purpose)
        best.sort(key=lambda p: (p.is_mod, p.name))
        win = best[-1]; real = win.lower[lp]
        differ = []
        if len(best) > 1:
            mine = win.read(real)
            differ = [c for c in best[:-1] if c.read(c.lower[lp]) != mine]
        return win, real, differ

    def mods(self):
        return [p for p in self.paks if p.is_mod]
