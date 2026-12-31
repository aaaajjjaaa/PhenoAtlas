param([string]$Python = (Join-Path $PSScriptRoot '.venv\Scripts\python.exe'))
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
Add-Type -AssemblyName System.Drawing
$img=[System.Drawing.Bitmap]::new(128,128)
$g=[System.Drawing.Graphics]::FromImage($img)
$g.SmoothingMode='AntiAlias'
$g.Clear([System.Drawing.ColorTranslator]::FromHtml('#112849'))
function Draw-HelixLine($color,$left,$right) {
    $pen=[Drawing.Pen]::new([Drawing.ColorTranslator]::FromHtml($color),14)
    $pen.StartCap='Round'
    $pen.EndCap='Round'
    $g.DrawBezier($pen,$left,20,$left,65,$right,63,$right,108)
    $pen.Dispose()
}
Draw-HelixLine '#67eadb' 31 97
Draw-HelixLine '#94baff' 97 31
$g.Dispose()
$icon=[Drawing.Icon]::FromHandle($img.GetHicon())
$stream=[IO.File]::Create("$PSScriptRoot\app.ico")
$icon.Save($stream)
$stream.Dispose()
$icon.Dispose()
$img.Dispose()
& $Python -m PyInstaller --noconfirm --windowed --onedir --noupx --name PhenoAtlas --icon app.ico --add-data 'web/index.html;web' --add-data 'web/logo.svg;web' --add-data 'web/app.js;web' --add-data 'web/style.css;web' --add-data 'web/vis-network.min.js;web' --add-data 'samples/graph-connection.example.json;samples' --add-data 'samples/simple_cases.json;samples' --add-data 'samples/test_data/demo.json;samples/test_data' --collect-data openai --exclude-module playwright --exclude-module tkinter service.py
if ($LASTEXITCODE -ne 0) {throw 'Build failed'}

