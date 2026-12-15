# Start the API locally (http://127.0.0.1:8000, docs at /api/docs in development).
#   . .\scripts\env.ps1 ; .\scripts\db.ps1 start ; .\scripts\api.ps1
param([int]$Port = 8000, [switch]$Reload)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "env.ps1")
Set-Location $root
$argsList = @("-m", "uvicorn", "backend.app.main:create_app", "--factory", "--host", "127.0.0.1",
              "--port", "$Port", "--no-server-header")
if ($Reload) { $argsList += @("--reload", "--reload-dir", "backend", "--reload-dir", "ml") }
python @argsList
