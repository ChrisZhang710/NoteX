# NoteX：用 Windows 內建的文字辨識（Windows.Media.Ocr）認 PNG 圖片，輸出 JSON 給 notex/ocr.py。
# 這個檔一定要存成「UTF-8 含 BOM」：Windows PowerShell 5.1 把沒有 BOM 的檔當成本機編碼（cp950）讀，
# 中文註解會讀壞連帶弄壞程式碼（tests/test_ocr.py 會檢查）。
#
# 用法（-File 模式不會把逗號拆成陣列，所以多個值用 | 隔開）：
#   winocr.ps1 -List                                   只列出這台電腦能辨識的語言
#   winocr.ps1 -Path a.png|b.png -Languages zh-Hant-TW|en-US
# 每張圖、每個語言各認一次（只認有裝的語言；沒給 -Languages 就用繁中＋英文），每行附外框與每個字的外框（像素）。
param([string]$Path = '', [string]$Languages = '', [switch]$List)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]

$available = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
if ($List) {
    @{ available = $available } | ConvertTo-Json -Depth 3 -Compress
    exit 0
}

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}
function Rect($r) { @([double]$r.X, [double]$r.Y, [double]($r.X + $r.Width), [double]($r.Y + $r.Height)) }

$tags = @()
if ($Languages) {
    $tags = @($Languages.Split('|') | Where-Object { $_ -and ($available -contains $_) })
} else {
    $zh = $available | Where-Object { $_ -like 'zh-Hant*' -or $_ -like 'zh-TW' } | Select-Object -First 1
    $en = $available | Where-Object { $_ -like 'en*' } | Select-Object -First 1
    if ($zh) { $tags += $zh }
    if ($en) { $tags += $en }
}
if ($tags.Count -eq 0 -and $available.Count -gt 0) { $tags += $available[0] }
$engines = [ordered]@{}
foreach ($tag in $tags) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag))
    if ($null -ne $engine) { $engines[$tag] = $engine }
}

$images = @()
foreach ($p in $Path.Split('|')) {
    if (-not $p) { continue }
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $results = [ordered]@{}
    foreach ($tag in $engines.Keys) {
        $res = Await ($engines[$tag].RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @()
        foreach ($line in $res.Lines) {
            $words = @()
            foreach ($w in $line.Words) { $words += , @{ text = $w.Text; box = (Rect $w.BoundingRect) } }
            if ($words.Count -eq 0) { continue }
            $x0 = ($words | ForEach-Object { $_.box[0] } | Measure-Object -Minimum).Minimum
            $y0 = ($words | ForEach-Object { $_.box[1] } | Measure-Object -Minimum).Minimum
            $x1 = ($words | ForEach-Object { $_.box[2] } | Measure-Object -Maximum).Maximum
            $y1 = ($words | ForEach-Object { $_.box[3] } | Measure-Object -Maximum).Maximum
            $lines += , @{ text = $line.Text; box = @($x0, $y0, $x1, $y1); words = $words }
        }
        $results[$tag] = $lines
    }
    $stream.Dispose()
    $images += , $results
}
@{ available = $available; languages = @($engines.Keys); images = $images } | ConvertTo-Json -Depth 8 -Compress
