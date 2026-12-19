# NoteX：用 Windows 內建的文字辨識（Windows.Media.Ocr）認一張 PNG，輸出 JSON 給 notex/ocr.py。
# 繁體中文與英文各認一次（有裝的才認），每行附外框（像素）。不用網路、不用另外安裝。
# 這個檔一定要存成「UTF-8 含 BOM」：Windows PowerShell 5.1 把沒有 BOM 的檔當成本機編碼（cp950）讀，
# 中文註解會讀壞連帶弄壞程式碼（tests/test_ocr.py 會檢查）。
param([Parameter(Mandatory = $true)][string]$Path)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$available = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
$tags = @()
$zh = $available | Where-Object { $_ -like 'zh-Hant*' -or $_ -like 'zh-TW' } | Select-Object -First 1
$en = $available | Where-Object { $_ -like 'en*' } | Select-Object -First 1
if ($zh) { $tags += $zh }
if ($en) { $tags += $en }
if ($tags.Count -eq 0 -and $available.Count -gt 0) { $tags += $available[0] }

$results = [ordered]@{}
foreach ($tag in $tags) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag))
    if ($null -eq $engine) { continue }
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $lines = @()
    foreach ($line in $res.Lines) {
        $x0 = 1e9; $y0 = 1e9; $x1 = -1e9; $y1 = -1e9
        foreach ($w in $line.Words) {
            $r = $w.BoundingRect
            $x0 = [Math]::Min($x0, $r.X); $y0 = [Math]::Min($y0, $r.Y)
            $x1 = [Math]::Max($x1, $r.X + $r.Width); $y1 = [Math]::Max($y1, $r.Y + $r.Height)
        }
        $lines += , @{ text = $line.Text; box = @($x0, $y0, $x1, $y1) }
    }
    $results[$tag] = $lines
}
@{ available = $available; results = $results } | ConvertTo-Json -Depth 6 -Compress
