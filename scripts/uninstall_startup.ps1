param([string]$StartupDir = [Environment]::GetFolderPath("Startup"))
$link = Join-Path $StartupDir "Gmail Triage Agent.lnk"
if (Test-Path $link) { Remove-Item $link; Write-Host "Removed from startup." }
else { Write-Host "It was not installed." }
