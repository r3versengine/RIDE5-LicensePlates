"""Live preview: paint the plate into mip 0 of 3 real liveries (same code path as the build) and crop it upright.
All texconv work must run on ONE thread (COM is initialised per thread) — the GUI uses a single engine thread."""
import os
import shutil
import tempfile

from . import art as artmod
from . import build as engine
from . import env, qa, texpatch
from .pak import read_ref
from .resolve import PakIndex

PREVIEW_BIKES = ("BMW_S-1000-R-2020", "Ducati_Monster-Plus-2021", "Yamaha_MT09-2020")


class Previewer:
    def __init__(self, game, ddstools=None, log=lambda m: None):
        _, paks_dir, _ = engine.find_game(game)
        ddst, _ = env.tool_paths(ddstools)
        texpatch.init_ddstools(ddst)
        os.makedirs(env.cache_dir(), exist_ok=True)
        self.work = tempfile.mkdtemp(prefix="r5plates_preview_")
        idx = PakIndex(paks_dir, cache_file=os.path.join(env.cache_dir(), "pak_index.pickle"), log=log)
        table = engine.load_table()
        cov = engine.covered_bikes(table)
        names = [n for n in PREVIEW_BIKES if n in cov] or list(cov)[:3]
        jobs, _, _, _ = engine.resolve_jobs(idx, {n: cov[n] for n in names})
        self.items = []
        for j in jobs:
            tx = j["textures"][0]
            base = os.path.join(self.work, tx["name"])
            for ext, ref in tx["files"].items():
                with open(base + ext, "wb") as f:
                    f.write(read_ref(ref))
            with engine.quiet():
                _, tex = texpatch.load_texture(base + ".uasset")
            self.items.append({"bike": j["bike"], "plate": j["plate"], "tex": tex,
                               "orig": tex.mipmaps[0].data, "rect": engine.plate_rect(tex, j["plate"]["uv"])})

    def render(self, plate_path, mode="fill", tile=180):
        """Returns [(bike name, (w, h, rows))]. Raises art.PlateImageError for bad images."""
        self.last_info = {}
        src = artmod.load_plate(plate_path, self.work, self.last_info)
        out = []
        for it in self.items:
            tex, p, rect = it["tex"], it["plate"], it["rect"]
            tex.mipmaps[0].data = it["orig"]
            rw, rh = rect[2] - rect[0], rect[3] - rect[1]
            a = artmod.bike_art(src, rw, rh, p["rotate_cw"], p["mirrored"], mode)
            texpatch.patch_rect(tex, rect, a, max_mips=1)
            out.append((it["bike"], qa.crop_upright(tex, p["uv"], p["rotate_cw"], p["mirrored"], self.work, tile=tile, mip=0)))
            tex.mipmaps[0].data = it["orig"]
        return out

    def stock(self, tile=180):
        out = []
        for it in self.items:
            it["tex"].mipmaps[0].data = it["orig"]
            p = it["plate"]
            out.append((it["bike"], qa.crop_upright(it["tex"], p["uv"], p["rotate_cw"], p["mirrored"], self.work, tile=tile, mip=0)))
        return out

    def close(self):
        shutil.rmtree(self.work, ignore_errors=True)
