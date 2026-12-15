param(
  [Parameter(Mandatory=$true)][string]$File,
  [string]$Title = "",
  [string]$Desc = "",
  [string[]]$Platforms = @("youtube"),
  [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$Py = if (Test-Path "$PSScriptRoot\.venv\Scripts\python.exe") { "$PSScriptRoot\.venv\Scripts\python.exe" } else { "python" }
$ArgsList = @("$PSScriptRoot\auto_publish.py", "--file", $File, "--platforms") + $Platforms
if ($Title) { $ArgsList += @("--title", $Title) }
if ($Desc) { $ArgsList += @("--desc", $Desc) }
if ($DryRun) { $ArgsList += "--dry-run" }
& $Py @ArgsList
