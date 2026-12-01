$ErrorActionPreference = 'Stop'

$appDir = 'D:\Project_Screen_translate\screen-snip-translator'
$pythonw = 'D:\Project_Screen_translate\venv\Scripts\pythonw.exe'
$mainPy = Join-Path $appDir 'main.py'
$iconPath = Join-Path $appDir 'app.ico'

$desktopDir = [Environment]::GetFolderPath('Desktop')
$startupDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'

$desktopShortcutPath = Join-Path $desktopDir 'Screen Snip Translator.lnk'
$startupShortcutPath = Join-Path $startupDir 'Screen Snip Translator.lnk'

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($desktopShortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$mainPy`""
$shortcut.WorkingDirectory = $appDir
$shortcut.IconLocation = "$iconPath,0"
$shortcut.Description = 'Screen Snip Translator'
$shortcut.Save()

Copy-Item -Path $desktopShortcutPath -Destination $startupShortcutPath -Force

Write-Output "[OK] Desktop shortcut: $desktopShortcutPath"
Write-Output "[OK] Startup shortcut: $startupShortcutPath"
