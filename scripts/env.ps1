# Dot-source this file in a PowerShell session:  . .\scripts\env.ps1
# Keeps every tool, cache and temp file inside the project folder.

$ProjectRoot = Split-Path -Parent $PSScriptRoot

$env:PROJECT_ROOT      = $ProjectRoot
$env:PATH              = @(
    "$ProjectRoot\.venv\Scripts",
    "$ProjectRoot\tools\python312",
    "$ProjectRoot\tools\node",
    "$ProjectRoot\tools\pgsql\bin",
    "$ProjectRoot\tools\gh\bin",
    $env:PATH
) -join ';'

# Caches and temp files stay in the project
$env:TEMP              = "$ProjectRoot\.tmp"
$env:TMP               = "$ProjectRoot\.tmp"
$env:PIP_CACHE_DIR     = "$ProjectRoot\.cache\pip"
$env:npm_config_cache  = "$ProjectRoot\.cache\npm"
$env:HF_HOME           = "$ProjectRoot\.cache\hf"
$env:TORCH_HOME        = "$ProjectRoot\.cache\torch"
$env:PYTHONPYCACHEPREFIX = "$ProjectRoot\.cache\pycache"
$env:MPLCONFIGDIR      = "$ProjectRoot\.cache\matplotlib"
$env:GH_CONFIG_DIR     = "$ProjectRoot\.secrets\gh"   # GitHub CLI login stays in the project (gitignored)
$env:PGDATA            = "$ProjectRoot\.pgdata"
$env:PGPORT            = "5433"
$env:PGHOST            = "localhost"

foreach ($d in @($env:TEMP, $env:PIP_CACHE_DIR, $env:npm_config_cache, $env:HF_HOME, $env:TORCH_HOME, "$ProjectRoot\logs")) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Force $d | Out-Null }
}

Write-Host "Project environment loaded from $ProjectRoot"
