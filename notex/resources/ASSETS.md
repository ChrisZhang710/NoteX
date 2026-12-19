# 介面素材來源

| 檔案 | 來源 | 授權 |
| --- | --- | --- |
| textures/wood.jpg | ambientCG [Wood066](https://ambientcg.com/view?id=Wood066)（Color 貼圖，調成 skin.py 色票） | CC0 1.0 |
| textures/plank.jpg | ambientCG [Wood092](https://ambientcg.com/view?id=Wood092)（轉 90 度成橫紋） | CC0 1.0 |
| textures/linen.jpg | ambientCG [Fabric036](https://ambientcg.com/view?id=Fabric036) | CC0 1.0 |
| icons/tools/*.svg | [Lucide](https://lucide.dev) v1.94.0（lucide-static）：hand、pen-line、highlighter、shapes、eraser、lasso、type、sticky-note、scissors。只拿掉第一行的註解，其餘原樣 | ISC（全文在 icons/tools/LICENSE-lucide.txt，隨程式散布） |
| textures/leather.jpg | ambientCG [Leather030](https://ambientcg.com/view?id=Leather030) | CC0 1.0 |

處理方式見 `tools/build_textures.py`（重新下載原圖後可重跑）。CC0 不需要標示出處，這裡記下來方便日後換素材。
其餘圖示（`icons/*.svg`、`icons/tools/translate.svg`、程式圖示）都是 NoteX 自己畫的。
要加新的工具圖示：從 https://unpkg.com/lucide-static@<版本>/icons/<名稱>.svg 下載放進 icons/tools/，在 pencil_case.ICONS 對應。
