$ErrorActionPreference = "Stop"
$Py = if (Test-Path "$PSScriptRoot\.venv\Scripts\python.exe") { "$PSScriptRoot\.venv\Scripts\python.exe" } else { "python" }
& $Py "$PSScriptRoot\youtube_upload.py" check-schedule
exit $LASTEXITCODE
