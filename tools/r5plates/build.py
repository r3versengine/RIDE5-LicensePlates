"""r5plates engine: patch the plate area of every verified road livery and write ONE pak.

Never touches game files: sources are read from the paks, work happens in a temp folder, the finished pak is verified
and only then moved to ~mods (or `out`). Our own previous pak is never used as a source (rebuilds start from originals).

API (used by the CLI and the GUI):
    build(opts, log, progress=None, cancel=None) -> result dict      raises BuildError (plain-English message)
    remove(game, out=None) -> list of removed files
"""
import contextlib
import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

from . import art as artmod
from . import env, qa, sheet, texpatch
from .pak import PakFile, read_ref
from .resolve import PakIndex, pak_order, is_own_pak, MARKER

PAK_NAME = "pakchunk99-WindowsNoEditor-LicensePlates_9_P.pak"   # _9_P -> order 1003, beats plain _P mods (confirmed in-game)
GAME_EXES = ("ride5-win64-shipping.exe", "ride5.exe")
CHASSIS_REL = "ride5/Content/assets/graphics/vehicles/bikes/Chassis"


class BuildError(Exception):
    pass


class Cancelled(BuildError):
    def __init__(self):
        super().__init__("Build cancelled. Nothing was installed.")


# ---------------------------------------------------------------------------------------------------------- logging
class Log:
    def __init__(self, path, echo=True):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.echo = echo and sys.stdout is not None
        self.f = open(path, "w", encoding="utf-8")

    def __call__(self, msg=""):
        if self.echo:
            try:
                print(msg, flush=True)
            except Exception:
                pass
        self.f.write(msg + "\n"); self.f.flush()

    def close(self):
        self.f.close()


def new_log(kind="build", echo=True):
    return Log(os.path.join(env.logs_dir(), f"{kind}-{time.strftime('%Y%m%d-%H%M%S')}.log"), echo)


@contextlib.contextmanager
def quiet():
    with contextlib.redirect_stdout(io.StringIO()):
        yield


# ---------------------------------------------------------------------------------------------------------- preflight
def find_game(game):
    if not game:
        raise BuildError("Select your RIDE 5 folder first.")
    game = os.path.abspath(game)
    if os.path.basename(game).lower() == "ride5" and os.path.isdir(os.path.join(game, "Content", "Paks")):
        game = os.path.dirname(game)
    paks = os.path.join(game, "ride5", "Content", "Paks")
    exe = os.path.join(game, "ride5", "Binaries", "Win64", "ride5-Win64-Shipping.exe")
    if not os.path.isdir(paks):
        raise BuildError(f"This does not look like the RIDE 5 folder:\n{game}\n\n"
                         "Select the folder that contains 'ride5.exe' and the 'ride5' subfolder.")
    if not any(n.lower().startswith("pakchunk") and n.lower().endswith(".pak") for n in os.listdir(paks)):
        raise BuildError(f"No game files (paks) found in\n{paks}\n\nIs the game fully installed?")
    return game, paks, exe


def game_running():
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
    except Exception:
        return False
    return any(f'"{e}"' in out for e in GAME_EXES)


def free_bytes(path):
    p = os.path.abspath(path)
    while not os.path.exists(p):
        p = os.path.dirname(p)
    return shutil.disk_usage(p).free


def avail_ram():
    """Free physical memory in bytes (Windows), or None."""
    try:
        import ctypes
        class MS(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                        ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
        m = MS(); m.len = ctypes.sizeof(MS)
        return m.avail if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None
    except Exception:
        return None


RAM_PER_WORKER = 300 * 2**20        # measured worker peak: 129 MB (4K DXT1 + decode buffers); ~2x margin


def worker_count(n_jobs, requested=None):
    if requested:
        return max(1, requested)
    n = max(1, (os.cpu_count() or 2) - 1)
    ram = avail_ram()
    if ram:
        n = min(n, max(1, int((ram - 1.0 * 2**30) // RAM_PER_WORKER)))
    return max(1, min(n, 8, n_jobs))


def can_write(d):
    try:
        os.makedirs(d, exist_ok=True)
        t = os.path.join(d, f".r5plates_write_test_{os.getpid()}")
        open(t, "wb").close(); os.remove(t)
        return True
    except Exception:
        return False


def dest_dir_for(game, out=None):
    if out:
        return os.path.abspath(out)
    _, paks, _ = find_game(game)
    return os.path.join(paks, "~mods")


def load_table(path=None):
    return json.load(open(path or env.table_path(), encoding="utf-8"))


def covered_bikes(table):
    return {n: b for n, b in table["bikes"].items() if b.get("verified")}


# ---------------------------------------------------------------------------------------------------------- worker
_W = {}


def _init_worker(ddst_root, src, mode):
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    sys.setrecursionlimit(10000)
    texpatch.init_ddstools(ddst_root)
    _W.update(src=src, mode=mode)


def plate_rect(tex, uv):
    """Rect in mip-0 pixels from UV x REAL stored size (the header size can differ)."""
    W0, H0 = tex.mipmaps[0].width, tex.mipmaps[0].height
    u0, v0, u1, v1 = uv
    x0, y0 = max(0, int(u0 * W0)), max(0, int(v0 * H0))
    return (x0, y0, max(x0 + 1, min(W0, math.ceil(u1 * W0))), max(y0 + 1, min(H0, math.ceil(v1 * H0))))


def peak_rss():
    """Peak working set of this process in bytes (Windows), or 0."""
    try:
        import ctypes
        from ctypes import wintypes
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("Peak", ctypes.c_size_t),
                        ("WS", ctypes.c_size_t)] + [(f"x{i}", ctypes.c_size_t) for i in range(6)]
        c = PMC(); c.cb = ctypes.sizeof(PMC)
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = wintypes.HANDLE
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(k.GetCurrentProcess()), ctypes.byref(c), c.cb)
        return c.Peak if ok else 0
    except Exception:
        return 0


def _patch_bike(job):
    """Runs in a worker process. Returns list of per-texture results."""
    res = []
    plate = job["plate"]; arts = {}
    for tx in job["textures"]:
        t0 = time.time()
        r = {"bike": job["bike"], "chassis": job["chassis"], "texture": tx["name"], "ok": False}
        td = tempfile.mkdtemp(dir=job["work"])
        try:
            base = os.path.join(td, tx["name"])
            for ext, ref in tx["files"].items():
                with open(base + ext, "wb") as f:
                    f.write(read_ref(ref))
            with quiet():
                ua, tex = texpatch.load_texture(base + ".uasset")
            rect = plate_rect(tex, plate["uv"])
            rw, rh = rect[2] - rect[0], rect[3] - rect[1]
            if (rw, rh) not in arts:
                arts[(rw, rh)] = artmod.bike_art(_W["src"], rw, rh, plate["rotate_cw"], plate["mirrored"], _W["mode"])
            st = texpatch.patch_rect(tex, rect, arts[(rw, rh)])
            out = os.path.join(job["stage"], tx["game_path"].replace("/", os.sep) + ".uasset")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with quiet():
                texpatch.save_texture(ua, out)
            r["tile"] = qa.crop_upright(tex, plate["uv"], plate["rotate_cw"], plate["mirrored"], td)
            r.update(ok=True, mips=len(tex.mipmaps), size=tex.mipmaps[0].width, fmt=tex.pixel_format, rect=rect,
                     blocks=st["blocks_changed"], source=tx["source"])
        except Exception as e:
            r["error"] = f"{type(e).__name__}: {e}"
            r["trace"] = traceback.format_exc()
        finally:
            shutil.rmtree(td, ignore_errors=True)
        r["sec"] = round(time.time() - t0, 2)
        r["peak"] = peak_rss()
        res.append(r)
    return res


# ---------------------------------------------------------------------------------------------------------- build
def build(opts, log, progress=None, cancel=None):
    """opts: game, plate, mode ('fit'|'fill'), out, dry_run, work, workers, limit, table, ddstools, repak, keep_work."""
    o = dict(mode="fill", out=None, dry_run=False, work=None, workers=None, limit=None, table=None,
             ddstools=None, repak=None, keep_work=False)
    o.update({k: v for k, v in opts.items() if v is not None})
    prog = progress or (lambda step, frac: None)
    def check():
        if cancel is not None and cancel.is_set():
            raise Cancelled()
    t_all = time.time()
    timings = {}
    work = None
    T = lambda k, t0: timings.__setitem__(k, round(time.time() - t0, 1))
    result = {"log": log.path}
    try:
        log(f"r5plates build  {time.strftime('%Y-%m-%d %H:%M:%S')}")
        log(f"  plate: {o['plate']}  mode: {o['mode']}  {'(dry run)' if o['dry_run'] else ''}")
        # ---- preflight
        prog("Checking the game folder", 0.01)
        t0 = time.time()
        ddst, repak = env.tool_paths(o["ddstools"], o["repak"])
        game, paks_dir, exe = find_game(o["game"])
        log(f"  game: {game}")
        if not os.path.isfile(repak):
            raise BuildError(f"A program file is missing (repak.exe):\n{repak}\n\nRe-extract the tool's zip.")
        try:
            texpatch.init_ddstools(ddst)
        except Exception as e:
            raise BuildError(f"The texture tools could not be loaded ({e}). Re-extract the tool's zip.")
        if game_running():
            raise BuildError("RIDE 5 is running. Close the game, then build again.")
        dest_dir = dest_dir_for(game, o["out"])
        if not o["dry_run"] and not can_write(dest_dir):
            raise BuildError(f"Cannot write to\n{dest_dir}\n\nTry running the tool as administrator, "
                             "or move the game out of 'Program Files'.")
        table = load_table(o["table"])
        fp = table.get("game_fingerprint", {})
        if fp.get("exe_size") and os.path.isfile(exe) and os.path.getsize(exe) != fp["exe_size"]:
            result["warning"] = ("Your game version differs from the one this tool was made for (game update?). "
                                 "Plates may be misplaced on some bikes.")
            log("  WARNING: " + result["warning"])
        bikes = covered_bikes(table)
        if o["limit"]:
            bikes = dict(list(bikes.items())[:o["limit"]])
        log(f"  bikes in table: {len(table['bikes'])}, covered (will be patched): {len(bikes)}")
        T("preflight", t0)
        check()

        # ---- plate image
        prog("Reading your plate image", 0.03)
        t0 = time.time()
        if o["work"]:
            os.makedirs(o["work"], exist_ok=True)
        work = tempfile.mkdtemp(prefix="r5plates_", dir=o["work"])
        try:
            pinfo = {}
            src = artmod.load_plate(o["plate"], work, pinfo)
        except artmod.PlateImageError as e:
            raise BuildError(str(e))
        log(f"  plate image OK: {pinfo['orig'][0]}x{pinfo['orig'][1]}, visible {pinfo['size'][0]}x{pinfo['size'][1]} "
            f"(transparent margins trimmed l,t,r,b = {pinfo['trimmed']}), working copy {src[1]}x{src[2]}")
        T("image", t0)
        check()

        # ---- index paks + resolve sources
        prog("Reading the game files", 0.05)
        t0 = time.time()
        os.makedirs(env.cache_dir(), exist_ok=True)
        idx = PakIndex(paks_dir, cache_file=os.path.join(env.cache_dir(), "pak_index.pickle"), log=log)
        for e in idx.errors:
            log(f"  WARNING: could not read pak {e}")
        jobs, missing, from_mods, conflicts = resolve_jobs(idx, bikes)
        report_mods(idx, table, from_mods, conflicts, missing, log)
        ntex = sum(len(j["textures"]) for j in jobs)
        need = sum(ref[3].usize for j in jobs for t in j["textures"] for ref in t["files"].values())
        log(f"  textures to patch: {ntex} (source data {need / 2**30:.2f} GB)")
        result.update(bikes=len(jobs), textures=ntex, mods_overriding=sorted(from_mods))
        T("index+resolve", t0)

        # ---- disk space
        free_w = free_bytes(work); free_d = free_bytes(dest_dir)
        if free_w < need * 1.3:
            raise BuildError(f"Not enough free disk space for temporary files: {free_w / 2**30:.1f} GB free, "
                             f"{need * 1.3 / 2**30:.1f} GB needed on the drive of\n{work}")
        if free_d < 0.5 * 2**30:
            raise BuildError(f"Not enough free disk space at\n{dest_dir}\n(about 0.5 GB needed).")
        if o["dry_run"]:
            log("  dry run: nothing written.")
            prog("Dry run OK", 1.0)
            return result
        check()

        # ---- patch (parallel)
        t0 = time.time()
        stage = os.path.join(work, "stage")
        os.makedirs(stage)
        for j in jobs:
            j.update(stage=stage, work=work)
        nw = worker_count(len(jobs), o["workers"])
        ram = avail_ram()
        log(f"  free RAM: {ram / 2**30:.1f} GB" if ram else "  free RAM: unknown")
        results = []
        log(f"  patching with {nw} worker(s)...")
        prog(f"Painting plates (0/{len(jobs)} bikes)", 0.08)
        ex = ProcessPoolExecutor(max_workers=nw, initializer=_init_worker, initargs=(ddst, src, o["mode"]))
        try:
            futs = [ex.submit(_patch_bike, j) for j in jobs]
            done = 0
            for f in as_completed(futs):
                results += f.result(); done += 1
                prog(f"Painting plates ({done}/{len(jobs)} bikes)", 0.08 + 0.80 * done / len(jobs))
                if done % 20 == 0 or done == len(futs):
                    log(f"    {done}/{len(futs)} bikes")
                if cancel is not None and cancel.is_set():
                    for x in futs:
                        x.cancel()
                    raise Cancelled()
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
        bad = [r for r in results if not r["ok"]]
        if bad:
            log(f"  {len(bad)} texture(s) failed in parallel; retrying them one at a time...")
            prog(f"Retrying {len(bad)} plate(s)", 0.88)
            failed_keys = {(r["bike"], r["texture"]) for r in bad}
            results = [r for r in results if r["ok"]]
            retry = []
            for j in jobs:
                tx = [t for t in j["textures"] if (j["bike"], t["name"]) in failed_keys]
                if tx:
                    retry.append(dict(j, textures=tx))
            with ProcessPoolExecutor(max_workers=1, initializer=_init_worker, initargs=(ddst, src, o["mode"])) as ex1:
                for j in retry:
                    check()
                    results += ex1.submit(_patch_bike, j).result()
            bad = [r for r in results if not r["ok"]]
        okr = [r for r in results if r["ok"]]
        for r in bad:
            log(f"  ERROR patching {r['bike']} / {r['texture']}: {r['error']}\n{r.get('trace', '')}")
        for r in okr:
            if r["mips"] < 2 or r["fmt"] != "PF_DXT1":
                log(f"  note: {r['texture']}: {r['fmt']}, {r['mips']} mip(s), {r['size']}px - patched")
        log(f"  patched {len(okr)}/{len(results)} textures; worker peak memory {max(r.get('peak', 0) for r in results) / 2**20:.0f} MB")
        result.update(patched=len(okr), failed=len(bad), bikes_done=len({r['bike'] for r in okr}))
        T("patch", t0)
        if bad:
            mem = any("MemoryError" in r["error"] for r in bad)
            raise BuildError(f"{len(bad)} of {len(results)} plates could not be painted, so nothing was installed."
                             + ("\nYour PC ran out of memory: close other programs and build again." if mem else
                                "\nSee the log for details."))
        check()

        # ---- marker (lets us recognise our pak even if renamed) + pack
        prog("Packing", 0.90)
        t0 = time.time()
        root = os.path.join(stage, CHASSIS_REL.replace("/", os.sep))
        json.dump({"tool": "r5plates", "built": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": o["mode"],
                   "plate": os.path.basename(o["plate"]), "bikes": result["bikes_done"], "textures": len(okr)},
                  open(os.path.join(root, MARKER), "w", encoding="utf-8"), indent=1)
        mount = "../../../" + CHASSIS_REL + "/"
        tmp_pak = os.path.join(work, PAK_NAME)
        r = subprocess.run([repak, "pack", "--version", "V11", "--compression", "Zlib", "-m", mount, "-q", root, tmp_pak],
                           capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or not os.path.isfile(tmp_pak):
            log(f"  repak stderr: {r.stderr}")
            raise BuildError("Packing failed. See the log for details.")
        T("pack", t0)

        # ---- verify
        prog("Checking the result", 0.94)
        t0 = time.time()
        staged = []
        for dp, _, fs in os.walk(stage):
            for fn in fs:
                staged.append(os.path.relpath(os.path.join(dp, fn), stage).replace(os.sep, "/"))
        pk = PakFile(tmp_pak)
        if set(pk.files) != set(staged):
            raise BuildError(f"Self-check failed: the pak has {len(pk.files)} files, {len(staged)} were prepared. "
                             "Nothing was installed.")
        pool = [x for x in staged if x.endswith(".ubulk")] or staged
        for pth in random.sample(pool, min(3, len(pool))):
            if pk.read(pth) != open(os.path.join(stage, pth), "rb").read():
                raise BuildError(f"Self-check failed on {pth}. Nothing was installed.")
        log(f"  verified: {len(pk.files)} entries, 3 random files re-read OK, mount {pk.mount}, V{pk.version}")
        T("verify", t0)

        # ---- contact sheet
        prog("Making the preview sheet", 0.96)
        t0 = time.time()
        sheet_png = os.path.join(env.logs_dir(), f"contact-sheet-{time.strftime('%Y%m%d-%H%M%S')}.png")
        try:
            items = [(rr["tile"], f"{rr['chassis'][7:]} {rr['bike']} {rr['texture'][-6:-2]}", "")
                     for rr in sorted(okr, key=lambda x: (x["bike"], x["texture"]))]
            sheet.contact_sheet(items, sheet_png)
            result["sheet"] = sheet_png
            log(f"  contact sheet: {sheet_png}")
        except Exception as e:
            log(f"  WARNING: contact sheet failed: {e}\n{traceback.format_exc()}")
        T("contact sheet", t0)
        check()

        # ---- install / output (replace any older copy of our pak in the destination)
        prog("Installing", 0.98)
        t0 = time.time()
        os.makedirs(dest_dir, exist_ok=True)
        for old in own_paks(dest_dir):
            if os.path.basename(old) != PAK_NAME:
                log(f"  removing older plate pak: {old}")
                os.remove(old)
        final = os.path.join(dest_dir, PAK_NAME)
        shutil.move(tmp_pak, final)
        log(f"  OUTPUT: {final}  ({os.path.getsize(final) / 2**20:.1f} MB, load order {pak_order(PAK_NAME)})")
        result.update(pak=final, size_mb=round(os.path.getsize(final) / 2**20, 1))
        T("install", t0)
        prog("Done", 1.0)
        return result
    except BuildError:
        raise
    except Exception as e:
        log("UNEXPECTED ERROR:\n" + traceback.format_exc())
        raise BuildError(f"Unexpected error ({type(e).__name__}). Nothing was installed.\nDetails are in the log.")
    finally:
        timings["total"] = round(time.time() - t_all, 1)
        result["timings"] = timings
        log(f"  timings (s): {timings}")
        if work and not o["keep_work"]:
            shutil.rmtree(work, ignore_errors=True)


def resolve_jobs(idx, bikes):
    jobs, missing, from_mods, conflicts = [], [], {}, []
    for name, b in bikes.items():
        texs = []
        for lv in b["liveries"]:
            gp = lv["texture"]; tname = gp.rsplit("/", 1)[-1]
            files, srcs = {}, set()
            for ext in (".uasset", ".uexp", ".ubulk"):
                pk, real, comp = idx.resolve(gp + ext)
                if pk is None:
                    if ext != ".ubulk":
                        files = None; break
                    continue
                if ext == ".uasset":
                    gp = real[:-len(ext)]; tname = gp.rsplit("/", 1)[-1]     # keep the pak's real casing
                files[ext] = pk.ref(real); srcs.add(pk.name)
                if pk.is_mod:
                    from_mods.setdefault(pk.name, set()).add(name)
                if comp:
                    conflicts.append((gp + ext, pk.name, [c.name for c in comp]))
            if not files:
                missing.append(f"{name}: {tname}"); continue
            texs.append({"name": tname, "game_path": gp, "files": files, "source": sorted(srcs)})
        if texs:
            jobs.append({"bike": name, "chassis": b["chassis"], "plate": b["plate"], "textures": texs})
    return jobs, missing, from_mods, conflicts


def report_mods(idx, table, from_mods, conflicts, missing, log):
    mods = idx.mods()
    log(f"  paks: {len(idx.paks) - len(mods)} base, {len(mods)} other mods in ~mods"
        + (f", ignored (ours): {', '.join(idx.ignored)}" if idx.ignored else ""))
    chassis_to_bikes = {}
    for n, b in table["bikes"].items():
        chassis_to_bikes.setdefault(b["chassis"], []).append(n)
    for m in mods:
        touched = set()
        for pth in m.files:
            for part in pth.split("/"):
                if part.lower().startswith(("chassis", "homologation")) and part[-3:].isdigit():
                    touched.add("chassis" + part[-3:])
        bikes_t = sorted({bn for c in touched for bn in chassis_to_bikes.get(c, [])})
        log(f"  mod: {m.name}  (order {m.order}, {len(m.files)} files)" +
            (f" -> touches bikes: {', '.join(bikes_t)}" if bikes_t else " -> no bike textures/meshes"))
    for mn, bs in from_mods.items():
        log(f"  NOTE: {mn} overrides livery textures of {len(bs)} bike(s); patching THAT version: {', '.join(sorted(bs))}")
    for c in conflicts[:10]:
        log(f"  WARNING: equal load order AND different content for {c[0]}: using {c[1]} over {c[2]} (game choice undefined)")
    for mi in missing:
        log(f"  WARNING: texture not found in any pak, skipped: {mi}")


# ---------------------------------------------------------------------------------------------------------- remove
def own_paks(d):
    if not os.path.isdir(d):
        return []
    out = []
    for n in os.listdir(d):
        p = os.path.join(d, n)
        if n.lower().endswith(".pak") and os.path.isfile(p) and is_own_pak(p):
            out.append(p)
    return out


def remove(game, out=None):
    """Delete our pak(s) from ~mods (or `out`). Returns the removed paths."""
    d = dest_dir_for(game, out)
    if game and not out and game_running():
        raise BuildError("RIDE 5 is running. Close the game first.")
    removed = []
    for p in own_paks(d):
        try:
            os.remove(p); removed.append(p)
        except OSError as e:
            raise BuildError(f"Could not delete\n{p}\n({e.strerror}). Close the game and try again.")
    return removed
