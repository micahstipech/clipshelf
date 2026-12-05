#!/usr/bin/env bash
# Builds dist/ClipShelf-Setup.exe and dist/ClipShelf-portable-<ver>.zip on Linux.
# Needs: python3.12 (to precompile), msitools (msiextract), gcc-mingw-w64-x86-64, nsis (makensis), python3 + pip, zip, curl.
#   sudo apt install msitools gcc-mingw-w64-x86-64 nsis zip
set -euo pipefail
cd "$(dirname "$0")/.."
PYVER=3.12.8
VER=$(python3 -c "import re;print(re.search(r'VERSION = \"(.+?)\"', open('clipshelf/__init__.py').read()).group(1))")
OUT=build/ClipShelf
CACHE=build/cache
rm -rf "$OUT" && mkdir -p "$OUT/runtime" "$OUT/app" "$CACHE" dist

echo "== Windows Python $PYVER runtime (official python.org MSIs)"
for m in core exe lib tcltk; do
  [ -f "$CACHE/$m.msi" ] || curl -fsSL -o "$CACHE/$m.msi" "https://www.python.org/ftp/python/$PYVER/amd64/$m.msi"
  msiextract -C "$OUT/runtime" "$CACHE/$m.msi" > /dev/null
done
( cd "$OUT/runtime/Lib" && rm -rf idlelib ensurepip lib2to3 pydoc_data turtledemo test unittest/test \
    tkinter/test venv/scripts/posix distutils )
rm -rf "$OUT/runtime/tcl/tix"* "$OUT/runtime/NEWS.txt"
find "$OUT/runtime" -name "__pycache__" -type d -prune -exec rm -rf {} +

echo "== Python packages (Pillow, for thumbnails)"
mkdir -p "$OUT/runtime/Lib/site-packages"
python3 -m pip download -q --only-binary=:all: --no-deps --platform win_amd64 --python-version 3.12 \
    --implementation cp -d "$CACHE/wheels" "pillow>=11,<13"
python3 - "$CACHE/wheels" "$OUT/runtime/Lib/site-packages" <<'PY'
import sys, zipfile, glob
for w in glob.glob(sys.argv[1] + "/*.whl"):
    zipfile.ZipFile(w).extractall(sys.argv[2])
PY

echo "== App"
cp run.pyw "$OUT/app/"
mkdir -p "$OUT/app/clipshelf"
cp clipshelf/*.py clipshelf/icon.png clipshelf/icon.ico "$OUT/app/clipshelf/"

echo "== Precompile Python files (Program Files is read-only, so Python can't cache them itself)"
python3.12 -m compileall -q -j0 --invalidation-mode unchecked-hash "$OUT/runtime/Lib" "$OUT/app" >/dev/null || true

echo "== Launcher"
x86_64-w64-mingw32-windres packaging/launcher.rc -O coff -o build/launcher.res
x86_64-w64-mingw32-gcc -O2 -municode -mwindows -o "$OUT/ClipShelf.exe" packaging/launcher.c build/launcher.res
x86_64-w64-mingw32-strip "$OUT/ClipShelf.exe"

echo "== Installer"
( cd packaging && makensis -V2 -DVERSION="$VER" installer.nsi )
echo "== Portable zip"
rm -f "dist/ClipShelf-portable-$VER.zip"
( cd build && zip -qr9 "../dist/ClipShelf-portable-$VER.zip" ClipShelf )
ls -la dist
