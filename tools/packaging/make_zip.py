"""Zip the dist folder (folder name kept at the zip root). Retries files briefly locked by antivirus scans.
Usage: python -I make_zip.py <dist folder> <zip path>"""
import os, sys, time, zipfile
src, out = sys.argv[1], sys.argv[2]
base = os.path.dirname(os.path.abspath(src))
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for dp, _, fs in os.walk(src):
        for f in fs:
            p = os.path.join(dp, f)
            for attempt in range(20):
                try:
                    z.write(p, os.path.relpath(p, base)); break
                except PermissionError:
                    time.sleep(0.5)
            else:
                raise SystemExit(f"locked: {p}")
print(f"zip: {out} ({os.path.getsize(out) / 2**20:.1f} MB)")
