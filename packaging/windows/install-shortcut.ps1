param(
    [string]$Python = (Join-Path $PSScriptRoot "..\..\.venv\Scripts\pythonw.exe"),
    [switch]$Replace
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PythonPath = (Resolve-Path $Python).Path
$Icon = Join-Path $Root "assets\icons\reference-hub.ico"
$ShortcutPath = Join-Path ([Environment]::GetFolderPath("DesktopDirectory")) "Reference Hub.lnk"
if ((Test-Path $ShortcutPath) -and -not $Replace) {
    throw "A shortcut already exists at $ShortcutPath. Use -Replace to replace it."
}
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonPath
$Shortcut.Arguments = '"' + (Join-Path $Root "main.py") + '"'
$Shortcut.WorkingDirectory = $Root
$Shortcut.IconLocation = $Icon
$Shortcut.Description = "Reference Hub"
$Shortcut.Save()
Write-Output "Created $ShortcutPath"
