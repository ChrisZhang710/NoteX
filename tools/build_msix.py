"""把 dist\\NoteX（PyInstaller 產生的資料夾）包成 Microsoft Store 用的 MSIX。

用法：
  .venv\\Scripts\\python tools\\build_msix.py            # 產生 dist\\NoteX-<版本>.msix（送商店用，不簽章：商店會幫忙簽）
  .venv\\Scripts\\python tools\\build_msix.py --layout   # 另外解開成資料夾 build\\msix\\layout，給本機測試用：
      Add-AppxPackage -Register build\\msix\\layout\\AppxManifest.xml   （要先開「開發人員模式」）

先跑 PyInstaller（dist\\NoteX\\NoteX.exe 要在）。MakeAppx／MakePri 來自 nuget 的 Microsoft.Windows.SDK.BuildTools，
解在 tools\\winsdk\\（不進 git，見 HANDOFF）。

送商店前：到 Partner Center 保留「NoteX」這個名稱，把「產品身分識別」頁的 Package/Identity/Name 與
Package/Identity/Publisher 填到下面 IDENTITY_NAME／PUBLISHER（或用 --name／--publisher），再打包一次。
理由與取捨見 docs/DECISIONS.md D49。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from notex import __version__  # noqa: E402

# ---- Partner Center「產品身分識別」給的身分（2026-12-22 保留；要跟商店完全一樣，上傳才會過）----
IDENTITY_NAME = "chriszhang.NoteX"
PUBLISHER = "CN=DAB69401-0246-4D34-A2E7-3CA89A198D93"
PUBLISHER_DISPLAY = "chriszhang"
DISPLAY_NAME = "NoteX 筆記"     # 商店保留的名稱；manifest 的 DisplayName 要一字不差（開始功能表也顯示這個）

DIST = ROOT / "dist" / "NoteX"
WORK = ROOT / "build" / "msix"
SDK = next((ROOT / "tools" / "winsdk" / "pkg" / "bin").glob("*/x64"), None) if (ROOT / "tools" / "winsdk").exists() else None

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:uap3="http://schemas.microsoft.com/appx/manifest/uap/windows10/3"
         xmlns:desktop="http://schemas.microsoft.com/appx/manifest/desktop/windows10"
         xmlns:desktop6="http://schemas.microsoft.com/appx/manifest/desktop/windows10/6"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap uap3 desktop desktop6 rescap">
  <Identity Name="{name}" Publisher="{publisher}" Version="{version}" ProcessorArchitecture="x64"/>
  <Properties>
    <DisplayName>{display_name}</DisplayName>
    <PublisherDisplayName>{publisher_display}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
    <!-- 設定、計算紙套件、學習紀錄寫在 %LOCALAPPDATA%\\NoteX：不要被 MSIX 轉到套件私有資料夾，
         否則「開啟資料夾」看到的是空的、用電腦上的 pip 裝的套件 NoteX 讀不到，移除時也會一起刪掉 -->
    <desktop6:FileSystemWriteVirtualization>disabled</desktop6:FileSystemWriteVirtualization>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0"/>
  </Dependencies>
  <Resources>
    <Resource Language="zh-TW"/>
    <Resource Language="en-US"/>
  </Resources>
  <Applications>
    <Application Id="NoteX" Executable="NoteX.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="{display_name}" Description="{display_name}"
                          BackgroundColor="transparent"
                          Square150x150Logo="Assets\\Square150x150Logo.png"
                          Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" Square71x71Logo="Assets\\SmallTile.png"
                         Square310x310Logo="Assets\\LargeTile.png"/>
      </uap:VisualElements>
      <Extensions>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="notexbook">
            <uap:SupportedFileTypes>
              <uap:FileType>.pdf</uap:FileType>
              <uap:FileType>.epub</uap:FileType>
            </uap:SupportedFileTypes>
            <uap:DisplayName>NoteX</uap:DisplayName>
          </uap:FileTypeAssociation>
        </uap:Extension>
        <uap3:Extension Category="windows.appExecutionAlias" Executable="NoteX.exe" EntryPoint="Windows.FullTrustApplication">
          <uap3:AppExecutionAlias>
            <desktop:ExecutionAlias Alias="NoteX.exe"/>
          </uap3:AppExecutionAlias>
        </uap3:Extension>
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust"/>
    <rescap:Capability Name="unvirtualizedResources"/>
  </Capabilities>
</Package>
"""


def msix_version(v: str) -> str:
    """0.1.0 → 0.1.0.0（MSIX 要四段；商店規定第四段是 0）。"""
    parts = [int(x) for x in v.split(".")][:3]
    parts += [0] * (3 - len(parts))
    return ".".join(map(str, parts)) + ".0"


def make_assets(out: Path) -> None:
    """開始功能表、工作列、磁磚、商店用的圖示。檔名帶 scale／targetsize，MakePri 會挑最合適的那張。"""
    from build_icon import draw
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter

    out.mkdir(parents=True, exist_ok=True)

    def icon_on(w: int, h: int, frac: float) -> QImage:
        """透明底，圖示置中、佔短邊的 frac。"""
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        s = round(min(w, h) * frac)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF((w - s) / 2, (h - s) / 2, s, s), draw(max(s, 64)))
        p.end()
        return img

    def save(img: QImage, name: str) -> None:
        img.save(str(out / name))

    for scale in (100, 125, 150, 200, 400):
        k = scale / 100
        save(icon_on(round(44 * k), round(44 * k), 1.0), f"Square44x44Logo.scale-{scale}.png")
        save(icon_on(round(150 * k), round(150 * k), 0.62), f"Square150x150Logo.scale-{scale}.png")
        save(icon_on(round(310 * k), round(150 * k), 0.62), f"Wide310x150Logo.scale-{scale}.png")
        save(icon_on(round(71 * k), round(71 * k), 0.7), f"SmallTile.scale-{scale}.png")
        save(icon_on(round(310 * k), round(310 * k), 0.55), f"LargeTile.scale-{scale}.png")
        save(icon_on(round(50 * k), round(50 * k), 1.0), f"StoreLogo.scale-{scale}.png")
    # 工作列、檔案總管、開始功能表清單用 targetsize；unplated＝不加底色方塊（Windows 11 工作列用這個）
    for size in (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256):
        img = draw(size) if size >= 32 else draw(64).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                                            Qt.TransformationMode.SmoothTransformation)
        save(img, f"Square44x44Logo.targetsize-{size}.png")
        save(img, f"Square44x44Logo.altform-unplated_targetsize-{size}.png")
        save(img, f"Square44x44Logo.altform-lightunplated_targetsize-{size}.png")


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout[-4000:], r.stderr[-4000:], sep="\n")
        raise SystemExit(f"失敗：{Path(cmd[0]).name}（{r.returncode}）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=IDENTITY_NAME)
    ap.add_argument("--publisher", default=PUBLISHER)
    ap.add_argument("--layout", action="store_true", help="另外解開成資料夾，給本機 Add-AppxPackage -Register 測試")
    args = ap.parse_args()

    if not (DIST / "NoteX.exe").exists():
        raise SystemExit("找不到 dist\\NoteX\\NoteX.exe：先用 PyInstaller 打包")
    if SDK is None or not (SDK / "makeappx.exe").exists():
        raise SystemExit("找不到 tools\\winsdk 裡的 makeappx.exe：見 docs/HANDOFF.md 的 MSIX 那段")

    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])  # QPainter 畫字要有 app

    if WORK.exists():
        shutil.rmtree(WORK)
    stage = WORK / "stage"          # 只放 manifest 與圖示：給 MakePri 建索引
    make_assets(stage / "Assets")
    version = msix_version(__version__)
    (stage / "AppxManifest.xml").write_text(
        MANIFEST.format(name=args.name, publisher=args.publisher, version=version, publisher_display=PUBLISHER_DISPLAY,
                       display_name=DISPLAY_NAME),
        encoding="utf-8")

    # resources.pri：讓 Windows 依縮放比例、工作列大小挑圖示
    run([str(SDK / "makepri.exe"), "createconfig", "/cf", str(WORK / "priconfig.xml"), "/dq", "zh-TW_en-US", "/pv", "10.0.0", "/o"])
    run([str(SDK / "makepri.exe"), "new", "/pr", str(stage), "/cf", str(WORK / "priconfig.xml"),
         "/mn", str(stage / "AppxManifest.xml"), "/of", str(stage / "resources.pri"), "/o"])

    # 對照表：dist\NoteX 原地打包，不用先複製 600 多 MB
    lines = ["[Files]"]
    for f in sorted(stage.rglob("*")):
        if f.is_file():
            lines.append(f'"{f}" "{f.relative_to(stage)}"')
    for f in sorted(DIST.rglob("*")):
        if f.is_file():
            lines.append(f'"{f}" "{f.relative_to(DIST)}"')
    mapping = WORK / "mapping.txt"
    mapping.write_text("\n".join(lines) + "\n", encoding="utf-8")

    out = ROOT / "dist" / f"NoteX-{__version__}.msix"
    print(f"打包 {len(lines) - 1} 個檔案 → {out.relative_to(ROOT)}（{args.name}，{args.publisher}，{version}）")
    run([str(SDK / "makeappx.exe"), "pack", "/f", str(mapping), "/p", str(out), "/o"])
    print(f"完成：{out.stat().st_size / 2**20:.1f} MB")

    if args.layout:
        layout = WORK / "layout"
        run([str(SDK / "makeappx.exe"), "unpack", "/p", str(out), "/d", str(layout), "/o"])
        print(f"本機測試資料夾：{layout.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
