"""商店版 MSIX 的設定（tools/build_msix.py）：版本號格式、manifest 是合法 XML、該有的宣告都在。"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import build_msix  # noqa: E402

from notex import __version__  # noqa: E402


def test_msix_version_has_four_parts_and_zero_revision():
    assert build_msix.msix_version("0.1.0") == "0.1.0.0"
    assert build_msix.msix_version("1.2") == "1.2.0.0"
    assert build_msix.msix_version(__version__).endswith(".0")


def test_manifest_is_valid_and_declares_what_notex_needs():
    xml = build_msix.MANIFEST.format(name="ChrisZhang.NoteX", publisher="CN=Chris Zhang",
                                     version=build_msix.msix_version(__version__), publisher_display="Chris Zhang",
                                     display_name=build_msix.DISPLAY_NAME)
    root = ET.fromstring(xml.encode("utf-8"))
    ns = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
          "d6": "http://schemas.microsoft.com/appx/manifest/desktop/windows10/6",
          "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
          "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"}
    assert root.find("m:Identity", ns).get("Version") == build_msix.msix_version(__version__)
    # 商店會檢查顯示名稱是不是保留過的名稱
    assert root.find("m:Properties/m:DisplayName", ns).text == build_msix.DISPLAY_NAME
    # 設定與計算紙套件要寫在真正的 %LOCALAPPDATA%\NoteX（D49）
    assert root.find("m:Properties/d6:FileSystemWriteVirtualization", ns).text == "disabled"
    caps = {c.get("Name") for c in root.findall("m:Capabilities/rescap:Capability", ns)}
    assert caps == {"runFullTrust", "unvirtualizedResources"}
    app = root.find("m:Applications/m:Application", ns)
    assert app.get("Executable") == "NoteX.exe"
    types = {t.text for t in app.iter("{%s}FileType" % ns["uap"])}
    assert types == {".pdf", ".epub"}
