# NoteX：用 Windows 內建的手寫辨識把筆跡認成文字，輸出 JSON 給 notex/inkocr.py。
# 跟 winocr.ps1 一樣一定要存成「UTF-8 含 BOM」（PowerShell 5.1 才不會讀壞中文註解）。
#
# 用 InkAnalyzer（Windows.UI.Input.Inking.Analysis）：它會先分行、分詞，也會把圖（箭頭、框、圖表）跟字分開，
# 一頁寫好幾行才不會被當成一長串。舊版 Windows 沒有它時，退回 InkRecognizerContainer（整頁當成一行）。
# 用哪一種語言認看 Windows 的手寫辨識器（設定 → 時間與語言 → 語言 → 語言選項 → 手寫）。
#
# 用法：
#   winink.ps1 -List                只列出這台電腦裝了哪些手寫辨識器
#   winink.ps1 -Json pages.json     pages.json = [{"key": 頁, "strokes": [[[x, y], …], …]}, …]
# 輸出每頁的詞：{"t": [候選字…（第一個最可能）], "b": [x0, y0, x1, y1], "l": 第幾行}（與輸入同一個座標系）。
param([string]$Json = '', [switch]$List)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.UI.Input.Inking.InkRecognizerContainer, Windows.UI.Input.Inking, ContentType = WindowsRuntime]
$null = [Windows.UI.Input.Inking.InkStrokeBuilder, Windows.UI.Input.Inking, ContentType = WindowsRuntime]
$null = [Windows.UI.Input.Inking.InkStrokeContainer, Windows.UI.Input.Inking, ContentType = WindowsRuntime]
$analysis = $true
try {
    $null = [Windows.UI.Input.Inking.Analysis.InkAnalyzer, Windows.UI.Input.Inking.Analysis, ContentType = WindowsRuntime]
} catch { $analysis = $false }

$container = [Windows.UI.Input.Inking.InkRecognizerContainer]::new()
$names = @($container.GetRecognizers() | ForEach-Object { $_.Name })
if ($List) {
    @{ recognizers = $names; analyzer = $analysis } | ConvertTo-Json -Depth 3 -Compress
    exit 0
}

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) {
    $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}
# 注意：PowerShell 的逗號比 + 優先，算式要各自包括號
function Box($r) { @([double]$r.X, [double]$r.Y, [double]($r.X + $r.Width), [double]($r.Y + $r.Height)) }

$builder = [Windows.UI.Input.Inking.InkStrokeBuilder]::new()
function Strokes($page) {
    $list = @()
    foreach ($s in $page.strokes) {
        $pts = New-Object 'System.Collections.Generic.List[Windows.Foundation.Point]'
        foreach ($p in $s) { $pts.Add([Windows.Foundation.Point]::new([double]$p[0], [double]$p[1])) }
        if ($pts.Count -gt 0) { $list += , $builder.CreateStroke($pts) }
    }
    return , $list
}

$pages = @()
# PowerShell 5.1 的 ConvertFrom-Json 不會把陣列展開：先存進變數再 foreach
$jobs = Get-Content -Raw -Encoding UTF8 $Json | ConvertFrom-Json
foreach ($page in $jobs) {
    $strokes = Strokes $page
    $words = @()
    if ($strokes.Count -eq 0) { $pages += , @{ key = $page.key; words = $words }; continue }
    if ($analysis) {
        $analyzer = [Windows.UI.Input.Inking.Analysis.InkAnalyzer]::new()
        foreach ($s in $strokes) { $analyzer.AddDataForStroke($s) }
        $null = Await ($analyzer.AnalyzeAsync()) ([Windows.UI.Input.Inking.Analysis.InkAnalysisResult])
        $kind = [Windows.UI.Input.Inking.Analysis.InkAnalysisNodeKind]
        $l = 0
        foreach ($line in $analyzer.AnalysisRoot.FindNodes($kind::Line)) {
            foreach ($w in $line.Children) {
                if ($w.Kind -ne $kind::InkWord) { continue }
                $alts = @($w.TextAlternates)
                if ($alts.Count -eq 0) { $alts = @($w.RecognizedText) }
                $words += , @{ t = $alts; b = (Box $w.BoundingRect); l = $l }
            }
            $l += 1
        }
    } else {
        $ink = [Windows.UI.Input.Inking.InkStrokeContainer]::new()
        foreach ($s in $strokes) { $ink.AddStroke($s) }
        $type = [System.Collections.Generic.IReadOnlyList[Windows.UI.Input.Inking.InkRecognitionResult]]
        $res = Await ($container.RecognizeAsync($ink, [Windows.UI.Input.Inking.InkRecognitionTarget]::All)) $type
        foreach ($r in $res) { $words += , @{ t = @($r.GetTextCandidates()); b = (Box $r.BoundingRect); l = 0 } }
    }
    $pages += , @{ key = $page.key; words = $words }
}
@{ recognizers = $names; analyzer = $analysis; pages = $pages } | ConvertTo-Json -Depth 8 -Compress
