"""PyInstaller 的進入腳本。

不能直接拿 notex/__main__.py 當進入點：PyInstaller 會把它當獨立腳本執行，
裡面的相對 import（from .app import run）會失敗：
    ImportError: attempted relative import with no known parent package
所以這裡用絕對 import 把套件載入後再呼叫 main()。
"""

import sys

from notex.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
