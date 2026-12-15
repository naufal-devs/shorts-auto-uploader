$ErrorActionPreference = "Stop"
$Py = if (Test-Path "$PSScriptRoot\.venv\Scripts\python.exe") { "$PSScriptRoot\.venv\Scripts\python.exe" } else { "python" }
& $Py "$PSScriptRoot\tiktok_upload.py" auth
exit $LASTEXITCODE
