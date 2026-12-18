# Big Data cluster control (WSL distro "BigData": HDFS, YARN; Hive and Spark later).
# Usage:  .\scripts\bigdata.ps1 start [storage|compute|hive] | stop | status | audit | smoke
#
# WSL stops a distro soon after its last wsl.exe session ends, so "start" keeps one
# hidden session open (PID in .wsl\keepalive.pid) and "stop" closes it and shuts the
# distro down, which gives its memory back to Windows. The API and frontend do not
# need the cluster: stop it whenever it is not in use, and before running Qwen.
param(
    [ValidateSet('start','stop','status','audit','smoke')][string]$Action = 'status',
    [ValidateSet('storage','compute','hive')][string]$Profile = 'compute'
)
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'
$distro  = 'BigData'
$root    = Split-Path $PSScriptRoot -Parent
$pidFile = Join-Path $root '.wsl\keepalive.pid'
$scripts = '/mnt/d/Big Data/bigdata/scripts'

function Invoke-Cluster([string[]]$CmdArgs) {
    & wsl.exe -d $distro -u hadoop -- bash "$scripts/$($CmdArgs[0])" @($CmdArgs | Select-Object -Skip 1)
    if ($LASTEXITCODE -ne 0) { throw "$($CmdArgs -join ' ') failed (exit $LASTEXITCODE)" }
}

function Get-KeepAlive {
    if (-not (Test-Path $pidFile)) { return $null }
    $p = Get-Process -Id ([int](Get-Content $pidFile)) -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -eq 'wsl') { return $p } else { return $null }
}

switch ($Action) {
    'start' {
        if (-not (Get-KeepAlive)) {
            $p = Start-Process wsl.exe -ArgumentList '-d', $distro, '-u', 'hadoop', '--', 'sleep', 'infinity' `
                     -WindowStyle Hidden -PassThru
            Set-Content $pidFile $p.Id
            Start-Sleep -Seconds 2
        }
        Invoke-Cluster @('cluster.sh', 'start', $Profile)
        Invoke-Cluster @('cluster.sh', 'audit')
    }
    'stop' {
        if (& wsl.exe -l --running -q 2>$null | Select-String -SimpleMatch $distro) {
            Invoke-Cluster @('cluster.sh', 'stop')
        }
        $p = Get-KeepAlive
        if ($p) { Stop-Process -Id $p.Id }
        Remove-Item $pidFile -ErrorAction SilentlyContinue
        & wsl.exe --terminate $distro | Out-Null
        Write-Host "distro $distro shut down; memory returned to Windows"
    }
    'status' { Invoke-Cluster @('cluster.sh', 'status') }
    'audit'  { Invoke-Cluster @('cluster.sh', 'audit') }
    'smoke'  { Invoke-Cluster @('smoke.sh', 'all') }
}
