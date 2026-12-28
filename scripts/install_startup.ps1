# Starts the agent in the background each time you sign in to Windows. No admin rights needed.
# Undo with: scripts\uninstall_startup.ps1
# The Gmail address is kept only in the shortcut on this computer.
param(
    [Parameter(Mandatory)][ValidatePattern('^[^\s"@]+@[^\s"@]+\.[^\s"@]+$')][string]$Account,
    [string]$StartupDir = [Environment]::GetFolderPath("Startup")
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) { throw "Python environment not found. Do step 1 of the README first." }

$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $StartupDir "Gmail Triage Agent.lnk"))
$shortcut.TargetPath = $python
$shortcut.Arguments = "-m gmail_triage serve --no-browser --account $Account"
$shortcut.WorkingDirectory = $root
$shortcut.Save()
Write-Host "Installed. The agent will start the next time you sign in to Windows."
