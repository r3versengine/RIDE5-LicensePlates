"""RIDE 5 License Plates – one-window tkinter GUI.

Threads: the Tk main loop never does real work. ONE engine thread runs every texconv-related job (preview + build),
because texconv/COM is initialised per thread. The build itself uses worker processes (see build.py).
Errors are shown in plain English; tracebacks only go to the log files.
"""
import base64
import os
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import build as engine
from . import env, imgio, shape
from .art import probe_size

APP_TITLE = "RIDE 5 License Plates"
TILE = 170
GREEN, RED, GREY = "#1b8a3a", "#b3261e", "#666666"


def _gui_log():
    return engine.new_log("gui", echo=False)


class EngineThread(threading.Thread):
    """Serial job runner. submit(fn, on_done, on_error); callbacks are delivered on the Tk thread via the UI queue."""

    def __init__(self, ui_queue):
        super().__init__(daemon=True)
        self.jobs = queue.Queue()
        self.ui = ui_queue

    def submit(self, fn, on_done=None, on_error=None, tag=None):
        self.jobs.put((fn, on_done, on_error, tag))

    def run(self):
        while True:
            fn, ok, err, tag = self.jobs.get()
            try:
                res = fn()
                if ok:
                    self.ui.put((ok, (res,)))
            except Exception as e:
                if err:
                    self.ui.put((err, (e, traceback.format_exc())))


class App:
    def __init__(self, root, out=None, autotest=None, plate=None, game=None, limit=None, mode=None):
        self.root = root
        self.limit = limit                     # dev/test only
        self.out = out                         # test mode: write the pak here instead of ~mods
        self.autotest = autotest               # path of a result file -> automatic build then close
        self.log = _gui_log()
        self.ui = queue.Queue()
        self.engine = EngineThread(self.ui); self.engine.start()
        self.settings = env.load_settings()
        self.table = engine.load_table()
        self.covered = sorted(engine.covered_bikes(self.table))
        self.previewer = None
        self.preview_gen = 0
        self.building = False
        self.cancel = threading.Event()
        self.last_log = None
        self.photos = []

        root.title(APP_TITLE)
        k = max(1.0, root.winfo_fpixels("1i") / 96.0)          # DPI scale (window is DPI-aware)
        root.geometry(f"{int(780 * k)}x{int(640 * k)}")
        root.minsize(int(640 * k), int(560 * k))
        root.report_callback_exception = self._tk_error
        pad = {"padx": 8, "pady": 4}
        frm = ttk.Frame(root, padding=10); frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        # --- game folder
        ttk.Label(frm, text="RIDE 5 folder:").grid(row=0, column=0, sticky="w", **pad)
        self.game_var = tk.StringVar(value=game or "")
        ttk.Entry(frm, textvariable=self.game_var).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Browse…", command=self.browse_game).grid(row=0, column=2, **pad)
        self.game_ok = ttk.Label(frm, text="", width=14)
        self.game_ok.grid(row=0, column=3, sticky="w", **pad)
        self.game_var.trace_add("write", lambda *a: self.on_game_changed())

        # --- plate image
        ttk.Label(frm, text="Plate image:").grid(row=1, column=0, sticky="w", **pad)
        self.plate_var = tk.StringVar(value=plate or self.settings.get("plate", ""))
        ttk.Entry(frm, textvariable=self.plate_var).grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="Browse…", command=self.browse_plate).grid(row=1, column=2, **pad)
        ttk.Button(frm, text="Template", command=self.open_template).grid(row=1, column=3, sticky="w", **pad)
        self.plate_var.trace_add("write", lambda *a: (self.update_shape_hint(), self.request_preview()))
        self.best_w, self.best_h, _ = shape.recommended_size(self.table)
        self.shape_hint = ttk.Label(frm, text="", wraplength=int(660 * k), justify="left")
        self.shape_hint.grid(row=2, column=1, columnspan=3, sticky="w", padx=8)

        # --- mode
        mf = ttk.Frame(frm); mf.grid(row=3, column=1, columnspan=3, sticky="w", **pad)
        ttk.Label(frm, text="Mode:").grid(row=3, column=0, sticky="w", **pad)
        self.mode_var = tk.StringVar(value=mode or self.settings.get("mode", "fill"))
        ttk.Radiobutton(mf, text="Fill (covers the whole plate - recommended)", value="fill", variable=self.mode_var,
                        command=self.on_mode).pack(side="left")
        ttk.Radiobutton(mf, text="Fit (keep image shape, dark bars)", value="fit", variable=self.mode_var,
                        command=self.on_mode).pack(side="left", padx=12)

        # --- preview
        pf = ttk.LabelFrame(frm, text="Preview on 3 bikes (real game texture)", padding=8)
        pf.grid(row=4, column=0, columnspan=4, sticky="nsew", **pad)
        frm.rowconfigure(4, weight=1)
        self.prev_imgs, self.prev_names = [], []
        self.blank = tk.PhotoImage(width=TILE, height=TILE)        # fixed-size placeholder until the preview is ready
        for i in range(3):
            c = ttk.Frame(pf); c.grid(row=0, column=i, padx=10)
            pf.columnconfigure(i, weight=1)
            lb = tk.Label(c, image=self.blank, bg="#3c3c42"); lb.pack()
            nm = ttk.Label(c, text="", foreground=GREY); nm.pack()
            self.prev_imgs.append(lb); self.prev_names.append(nm)
        self.prev_status = ttk.Label(pf, text="Select your RIDE 5 folder to see the preview.", foreground=GREY)
        self.prev_status.grid(row=1, column=0, columnspan=3, pady=(6, 0))

        # --- actions
        af = ttk.Frame(frm); af.grid(row=5, column=0, columnspan=4, sticky="ew", **pad)
        self.build_btn = ttk.Button(af, text="Build & Install", command=self.on_build)
        self.build_btn.pack(side="left")
        ttk.Button(af, text="Remove plates", command=self.on_remove).pack(side="left", padx=6)
        ttk.Button(af, text="Open log", command=self.open_log).pack(side="left", padx=6)
        ttk.Button(af, text=f"Bikes included ({len(self.covered)})", command=self.show_coverage).pack(side="left", padx=6)

        self.progress = ttk.Progressbar(frm, maximum=1000)
        self.progress.grid(row=6, column=0, columnspan=4, sticky="ew", **pad)
        self.step = ttk.Label(frm, text="")
        self.step.grid(row=7, column=0, columnspan=4, sticky="w", **pad)
        self.result = ttk.Label(frm, text="", font=("Segoe UI", 10, "bold"), wraplength=600)
        self.result.grid(row=8, column=0, columnspan=4, sticky="w", **pad)
        if out:
            ttk.Label(frm, text=f"TEST MODE – output folder: {out}", foreground=RED).grid(
                row=9, column=0, columnspan=4, sticky="w", **pad)

        self.update_shape_hint()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(50, self.pump)
        if not self.game_var.get():
            self.game_ok.config(text="searching…", foreground=GREY)
            threading.Thread(target=self._detect, daemon=True).start()
        else:
            self.on_game_changed()
        if autotest:
            root.attributes("-topmost", True)

    # ------------------------------------------------------------------ plumbing
    def pump(self):
        try:
            while True:
                fn, args = self.ui.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        self.root.after(50, self.pump)

    def _tk_error(self, exc, val, tb):
        self.log("UI ERROR:\n" + "".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror(APP_TITLE, "Something went wrong in the window. Details are in the log.")

    def _detect(self):
        g = env.detect_game()
        self.ui.put((self._detected, (g,)))

    def _detected(self, g):
        if g and not self.game_var.get():
            self.game_var.set(g)
        elif not g:
            self.game_ok.config(text="not found", foreground=RED)

    # ------------------------------------------------------------------ game folder
    def browse_game(self):
        d = filedialog.askdirectory(title="Select the RIDE 5 folder (the one with ride5.exe)")
        if d:
            self.game_var.set(os.path.normpath(d))

    def on_game_changed(self):
        g = self.game_var.get().strip()
        try:
            game, _, _ = engine.find_game(g)
        except engine.BuildError:
            self.game_ok.config(text="✖ not valid", foreground=RED)
            self.previewer = None
            return
        self.game_ok.config(text="✔ found", foreground=GREEN)
        self.settings["game"] = game; env.save_settings(self.settings)
        self.prev_status.config(text="Loading preview bikes… (first time can take ~10 s)")
        self.previewer = None

        def load():
            from .preview import Previewer
            return Previewer(game)
        self.engine.submit(load, self._previewer_ready, self._preview_failed)

    def _previewer_ready(self, pv):
        self.previewer = pv
        self.request_preview()
        if self.autotest:
            self.root.after(500, self.on_build)

    def _preview_failed(self, e, tb):
        self.log("PREVIEW LOAD ERROR:\n" + tb)
        self.prev_status.config(text="Preview not available (see log). You can still build.")
        if self.autotest:
            self.root.after(500, self.on_build)

    # ------------------------------------------------------------------ plate + preview
    def browse_plate(self):
        f = filedialog.askopenfilename(title="Select your plate image",
                                       filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        if f:
            self.plate_var.set(os.path.normpath(f))

    def open_template(self):
        """Save a template at exactly the recommended size (with safe zone), then open it."""
        name = f"plate_template_{self.best_w}x{self.best_h}.png"
        f = filedialog.asksaveasfilename(title="Save the plate template", initialfile=name, defaultextension=".png",
                                         filetypes=[("PNG image", "*.png")])
        if not f:
            return
        try:
            shape.make_template(f, self.best_w, self.best_h)
            os.startfile(f)
        except Exception:
            self.log("TEMPLATE ERROR:\n" + traceback.format_exc())
            self._error("Could not save the template there. Choose another folder (e.g. Pictures).")

    def on_mode(self):
        self.update_shape_hint()
        self.request_preview()

    def update_shape_hint(self):
        p = self.plate_var.get().strip()
        base = f"Best size: {self.best_w} x {self.best_h} px (big bold text looks best in-game)."
        if not p or not os.path.isfile(p):
            return self.shape_hint.config(text=base, foreground=GREY)
        c = getattr(self, "content", None)
        if c and c.get("path") == p and c.get("size"):
            (w, h), trimmed = c["size"], any(c.get("trimmed", ()))      # visible size (transparent border removed)
        else:
            try:
                size = probe_size(p)                                    # header size until the preview has decoded it
            except OSError:
                size = None
            if not size:
                return self.shape_hint.config(text=base, foreground=GREY)
            (w, h), trimmed = size, False
        level, msg = shape.check_image(w, h, self.best_w, self.best_h, self.mode_var.get(), trimmed)
        self.shape_hint.config(text=msg, foreground={"ok": GREEN, "info": GREY, "warn": "#b26a00"}[level])

    def request_preview(self):
        self.settings["mode"] = self.mode_var.get(); env.save_settings(self.settings)
        pv = self.previewer
        if pv is None:
            return
        plate = self.plate_var.get().strip()
        self.preview_gen += 1
        gen = self.preview_gen
        mode = self.mode_var.get()
        if not plate or not os.path.isfile(plate):
            self.prev_status.config(text="Stock plates. Choose your plate image to preview it.")
            self.engine.submit(lambda: pv.stock(TILE), lambda r: self._show_preview(r, gen), self._render_failed)
            return
        self.settings["plate"] = plate; env.save_settings(self.settings)
        self.prev_status.config(text="Updating preview…")

        def render():
            if gen != self.preview_gen:       # a newer request is queued: skip this one
                return None
            return pv.render(plate, mode, TILE), dict(pv.last_info, path=plate)
        self.engine.submit(render, lambda r: self._rendered(r, gen), self._render_failed)

    def _rendered(self, r, gen):
        if r is None:
            return
        res, info = r
        self.content = info                   # visible size after trimming transparent margins
        self.update_shape_hint()
        self._show_preview(res, gen, done=True)

    def _show_preview(self, res, gen, done=False):
        if res is None or gen != self.preview_gen:
            return
        self.photos = []
        for i, (bike, (w, h, rows)) in enumerate(res[:3]):
            ph = tk.PhotoImage(data=base64.b64encode(imgio.png_bytes(w, h, rows)))
            self.photos.append(ph)
            self.prev_imgs[i].config(image=ph, width=TILE, height=TILE)
            self.prev_names[i].config(text=shape.friendly_name(bike))
        if done:
            self.prev_status.config(text="This is how your plate will look (upright).")

    def _render_failed(self, e, tb):
        from .art import PlateImageError
        if isinstance(e, PlateImageError):
            self.prev_status.config(text=str(e), foreground=RED)
            self.root.after(6000, lambda: self.prev_status.config(foreground=""))
        else:
            self.log("PREVIEW ERROR:\n" + tb)
            self.prev_status.config(text="Preview failed (see log). You can still try to build.")

    # ------------------------------------------------------------------ build
    def on_build(self):
        if self.building:
            self.cancel.set()
            self.step.config(text="Cancelling…")
            return
        game, plate = self.game_var.get().strip(), self.plate_var.get().strip()
        try:
            engine.find_game(game)
        except engine.BuildError as e:
            return self._error(str(e))
        if not plate:
            return self._error("Choose your plate image first (PNG or JPG).")
        self.building = True
        self.cancel.clear()
        self.build_btn.config(text="Cancel")
        self.result.config(text="", foreground="")
        self.progress["value"] = 0
        opts = {"game": game, "plate": plate, "mode": self.mode_var.get(), "out": self.out, "limit": self.limit}
        log = engine.new_log("build", echo=False)
        self.last_log = log.path

        def prog(step, frac):
            self.ui.put((self._progress, (step, frac)))

        def job():
            try:
                return engine.build(opts, log, prog, self.cancel)
            except engine.BuildError as e:
                log(f"\nERROR: {e}")
                raise
            finally:
                log.close()
        self.engine.submit(job, self._build_done, self._build_failed)

    def _progress(self, step, frac):
        self.step.config(text=step)
        if frac is not None:
            self.progress["value"] = int(frac * 1000)

    def _build_done(self, res):
        self.building = False
        self.build_btn.config(text="Build & Install")
        n = res.get("bikes_done", 0)
        where = "Start RIDE 5." if not self.out else f"Pak written to {res.get('pak')}"
        msg = f"Done – {n} bikes. {where}"
        if res.get("failed"):
            msg += f"\n({res['failed']} texture(s) could not be painted – see the log.)"
        if res.get("warning"):
            msg += "\nNote: " + res["warning"]
        self.result.config(text=msg, foreground=GREEN)
        self.step.config(text=f"Finished in {res.get('timings', {}).get('total', '?')} s")
        self._autotest_finish(0, res)

    def _build_failed(self, e, tb):
        self.building = False
        self.build_btn.config(text="Build & Install")
        self.progress["value"] = 0
        self.step.config(text="")
        if not isinstance(e, engine.BuildError):
            self.log("BUILD ERROR:\n" + tb)
            e = engine.BuildError("Unexpected error. Nothing was installed. Details are in the log.")
        self.result.config(text=str(e).split("\n")[0], foreground=RED)
        if self.autotest:
            return self._autotest_finish(2, {"error": str(e)})
        if not isinstance(e, engine.Cancelled):
            self._error(str(e))

    def _autotest_finish(self, code, res):
        if not self.autotest:
            return
        import json
        res = {k: v for k, v in res.items() if k != "tile"}
        json.dump({"code": code, **res}, open(self.autotest, "w", encoding="utf-8"), indent=1, default=str)
        self.root.after(1500, self.on_close)

    # ------------------------------------------------------------------ other buttons
    def on_remove(self):
        game = self.game_var.get().strip()
        try:
            d = engine.dest_dir_for(game, self.out)
        except engine.BuildError as e:
            return self._error(str(e))
        paks = engine.own_paks(d)
        if not paks:
            return messagebox.showinfo(APP_TITLE, "No plate pack is installed.")
        if not messagebox.askyesno(APP_TITLE, "Remove the license plates?\n\nThis deletes:\n" + "\n".join(paks)):
            return
        try:
            rm = engine.remove(game, self.out)
        except engine.BuildError as e:
            return self._error(str(e))
        self.log("removed: " + ", ".join(rm))
        self.result.config(text="Plates removed. The game will show its original plates.", foreground=GREEN)

    def open_log(self):
        p = self.last_log
        if not p or not os.path.isfile(p):
            logs = [os.path.join(env.logs_dir(), f) for f in os.listdir(env.logs_dir())
                    if f.startswith("build-")] if os.path.isdir(env.logs_dir()) else []
            p = max(logs, key=os.path.getmtime) if logs else None
        if p:
            os.startfile(p)
        else:
            messagebox.showinfo(APP_TITLE, "No log yet. Run a build first.")

    def show_coverage(self):
        w = tk.Toplevel(self.root); w.title(f"Bikes included ({len(self.covered)})"); w.geometry("420x520")
        ttk.Label(w, text="These bikes get your plate (all their road liveries):", padding=6).pack(anchor="w")
        lb = tk.Listbox(w); sb = ttk.Scrollbar(w, command=lb.yview); lb.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); lb.pack(fill="both", expand=True, padx=6, pady=6)
        for n in sorted(self.covered, key=shape.friendly_name):
            lb.insert("end", shape.friendly_name(n))
        nn = len(self.table["bikes"]) - len(self.covered)
        ttk.Label(w, text=f"{nn} other road bikes are not covered yet (see coverage_list.txt).", padding=6,
                  foreground=GREY).pack(anchor="w")

    def _error(self, msg):
        messagebox.showerror(APP_TITLE, msg)

    def on_close(self):
        if self.building and not self.autotest:
            if not messagebox.askyesno(APP_TITLE, "A build is running. Cancel it and quit?"):
                return
            self.cancel.set()
        try:
            if self.previewer:
                self.previewer.close()
            self.log.close()
        except Exception:
            pass
        self.root.destroy()


def run_gui(argv=None):
    import argparse
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--out"); ap.add_argument("--autotest"); ap.add_argument("--plate"); ap.add_argument("--game")
    ap.add_argument("--limit", type=int); ap.add_argument("--mode", choices=("fit", "fill"))
    a, _ = ap.parse_known_args(sys.argv[1:] if argv is None else argv)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w"); sys.stderr = sys.stdout
    try:                                   # sharp text on scaled displays
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root, out=a.out, autotest=a.autotest, plate=a.plate, game=a.game, limit=a.limit, mode=a.mode)
    root.mainloop()
    return 0
