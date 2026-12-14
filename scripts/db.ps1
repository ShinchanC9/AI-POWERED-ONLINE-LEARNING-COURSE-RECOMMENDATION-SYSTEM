# Local PostgreSQL control (portable install, data inside the project).
# Usage:  .\scripts\db.ps1 start | stop | status
param([ValidateSet('start','stop','status')][string]$Action = 'status')

. "$PSScriptRoot\env.ps1" | Out-Null
$pgctl = "$env:PROJECT_ROOT\tools\pgsql\bin\pg_ctl.exe"
$log   = "$env:PROJECT_ROOT\logs\postgres.log"

switch ($Action) {
    'start'  { & $pgctl -D $env:PGDATA -l $log -w start }
    'stop'   { & $pgctl -D $env:PGDATA -m fast -w stop }
    'status' { & $pgctl -D $env:PGDATA status }
}
