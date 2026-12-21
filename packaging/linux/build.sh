#!/usr/bin/env bash
# 在 WSL 的 Ubuntu 22.04（或任何 Ubuntu 22.04）裡編 Linux 版：PyInstaller → AppImage ＋ .deb。
#   wsl -d Ubuntu-22.04 -u root -- bash /mnt/c/Users/<你>/Desktop/NoteX/packaging/linux/build.sh
# 第一次會用 apt 裝 Python 3.12（deadsnakes PPA）與 Qt 需要的系統函式庫，並建 venv 裝 requirements.lock.txt。
# 用 22.04 編：glibc 2.35，比它新的 Ubuntu／Debian 12／Fedora 都能跑。輸出放回 Windows 那邊的 dist\。
# 理由與限制見 docs/DECISIONS.md D50。
set -euo pipefail

SRC="$(cd "$(dirname "$0")/../.." && pwd)"          # Windows 那份 repo（/mnt/c/...）
WORK="${NOTEX_LINUX_WORK:-$HOME/notex-build}"      # 在 Linux 檔案系統裡編，比 /mnt/c 快很多
VERSION="$(sed -n 's/^__version__ = "\(.*\)".*/\1/p' "$SRC/notex/__init__.py")"
echo "== NoteX $VERSION：$SRC → $WORK"

if ! command -v python3.12 >/dev/null || ! dpkg -s libpython3.12 >/dev/null 2>&1; then
  echo "== 安裝 Python 3.12 與系統套件"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y -q software-properties-common
  add-apt-repository -y ppa:deadsnakes/ppa
  apt-get update -q
  apt-get install -y -q python3.12 python3.12-venv python3.12-dev libpython3.12 rsync binutils file wget \
    libgl1 libegl1 libfontconfig1 libdbus-1-3 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
    libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
    libnss3 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libasound2 fonts-noto-cjk
fi

mkdir -p "$WORK"
# 只帶要編的東西：不帶 Windows 的 venv、輸出、訓練資料；模型只帶 notex.spec 會挑的那一個
rsync -a --delete \
  --exclude '.git/' --exclude '.venv/' --exclude '.venv-train/' --exclude 'dist/' --exclude 'build/' \
  --exclude 'devdata/' --exclude 'spikes/out/' --exclude 'tools/winsdk/' --exclude '__pycache__/' \
  --exclude 'models/notex-mfr-r2/' --exclude 'models/pix2text-mfr/' --exclude 'models/pix2text-mfr-1.5/' \
  --exclude 'venv/' --exclude 'out/' \
  "$SRC/" "$WORK/src/"
cd "$WORK"

if [ ! -x venv/bin/python ]; then
  echo "== 建 venv"
  python3.12 -m venv venv
fi
venv/bin/python -m pip install -q --upgrade pip
# 鎖定版本與 Windows 相同；Linux 的 keyring 後端（Secret Service）另外裝
venv/bin/python -m pip install -q -r src/requirements.lock.txt
venv/bin/python -m pip install -q secretstorage jeepney

echo "== PyInstaller"
rm -rf out && mkdir -p out
venv/bin/pyinstaller src/packaging/notex.spec --noconfirm --distpath out/dist --workpath out/build >out/pyinstaller.log 2>&1 \
  || { tail -40 out/pyinstaller.log; exit 1; }
APP="out/dist/NoteX"

echo "== 自我檢查（不開視窗）"
rm -f "$HOME/.local/share/NoteX/selftest.json"
QT_QPA_PLATFORM=offscreen "$APP/NoteX" --selftest >out/selftest.log 2>&1 || true
python3.12 - <<'PY'
import json, os, sys
p = os.path.expanduser("~/.local/share/NoteX/selftest.json")
r = json.load(open(p, encoding="utf-8"))
bad = {k: v for k, v in r.get("checks", r).items() if isinstance(v, dict) and v.get("ok") is False}
print("all_ok =", r.get("all_ok"), "| 失敗：", ", ".join(bad) or "無")
sys.exit(0 if r.get("all_ok") else 1)
PY

ICON="src/packaging/linux/notex.png"
DESKTOP="src/packaging/linux/notex.desktop"

echo "== AppImage"
APPDIR=out/AppDir
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a "$APP" "$APPDIR/usr/lib/notex"
install -m 755 src/packaging/linux/AppRun "$APPDIR/AppRun"
cp "$DESKTOP" "$APPDIR/notex.desktop"; cp "$DESKTOP" "$APPDIR/usr/share/applications/"
cp "$ICON" "$APPDIR/notex.png"; cp "$ICON" "$APPDIR/usr/share/icons/hicolor/256x256/apps/notex.png"
ln -sf notex.png "$APPDIR/.DirIcon"
if [ ! -x tools/appimagetool ]; then
  mkdir -p tools
  wget -q -O tools/appimagetool https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x tools/appimagetool
fi
APPIMAGE="out/NoteX-$VERSION-x86_64.AppImage"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 tools/appimagetool --no-appstream "$APPDIR" "$APPIMAGE" >out/appimage.log 2>&1 \
  || { tail -30 out/appimage.log; exit 1; }

echo "== .deb"
PKG=out/deb
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"
cp -a "$APP" "$PKG/opt/notex"
ln -sf /opt/notex/NoteX "$PKG/usr/bin/notex"
cp "$DESKTOP" "$PKG/usr/share/applications/notex.desktop"
cp "$ICON" "$PKG/usr/share/icons/hicolor/256x256/apps/notex.png"
SIZE=$(du -sk "$PKG" | cut -f1)
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" src/packaging/linux/control > "$PKG/DEBIAN/control"
DEB="out/notex_${VERSION}_amd64.deb"
dpkg-deb -Zxz --root-owner-group --build "$PKG" "$DEB" >/dev/null

mkdir -p "$SRC/dist"
cp "$APPIMAGE" "$DEB" "$SRC/dist/"
ls -la "$SRC/dist/$(basename "$APPIMAGE")" "$SRC/dist/$(basename "$DEB")"
echo "== 完成"
