"""Packs Rekkfy into dist/, without your own settings, logs and history:

    py make_zip.py             dist/Rekkfy-<version>.zip and dist/source/
    py make_zip.py --source    only dist/source/, the folder to publish as a repository
"""
import os, re, shutil, sys, zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
FILES = ("Rekkfy.bat", "README.md", "LICENSE", "make_zip.py")
TYPES = (".py", ".json", ".bin", ".png", ".ico")


def app_files():
    for folder, dirs, names in os.walk(os.path.join(ROOT, "app")):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        yield from (os.path.join(folder, n) for n in sorted(names) if n.endswith(TYPES))


def make_zip(paths):
    with open(os.path.join(ROOT, "app", "rekkfy.py"), encoding="utf-8") as f:
        version = re.search(r'APP_VERSION = "Rekkfy", "([\d.]+)"', f.read())[1]
    out = os.path.join(DIST, f"Rekkfy-{version}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in paths:
            z.write(p, os.path.join("Rekkfy", os.path.relpath(p, ROOT)))
    print(f"{out}: {len(paths)} files, {os.path.getsize(out) / 1e6:.1f} MB")


def make_source(paths):
    out = os.path.join(DIST, "source")
    if os.path.isdir(os.path.join(out, "app")):          # only app/: a .git in the folder stays
        shutil.rmtree(os.path.join(out, "app"))
    for p in paths:
        to = os.path.join(out, os.path.relpath(p, ROOT))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.copyfile(p, to)
    print(f"{out}: {len(paths)} files")


paths = [os.path.join(ROOT, n) for n in FILES] + list(app_files())
os.makedirs(DIST, exist_ok=True)
if "--source" not in sys.argv[1:]:
    make_zip(paths)
make_source(paths + [os.path.join(ROOT, ".gitignore")])
