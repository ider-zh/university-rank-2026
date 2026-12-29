param([ValidateRange(1, 65535)][int]$Port = 4321)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root '.cache/preview'
$cli = Join-Path $root 'node_modules/astro/bin/astro.mjs'
if (!(Test-Path -LiteralPath $cli)) { throw 'Run npm ci in this worktree first.' }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port is in use. Choose another port with -Port."
}
$lock = Join-Path $root '.astro/dev.json'
if (Test-Path -LiteralPath $lock) {
    $server = Get-Content -LiteralPath $lock -Raw -Encoding UTF8 | ConvertFrom-Json
    if (Get-Process -Id $server.pid -ErrorAction SilentlyContinue) {
        throw "Check this worktree's existing Astro process (PID $($server.pid)) first."
    }
}
New-Item -ItemType Directory -Path $logs -Force | Out-Null
# Start the Astro worker directly. The agent CLI's extra supervisor terminates
# a cold Windows process after 30 seconds, before it writes its dev lock.
$settings = @{
    ASTRO_DEV_BACKGROUND = '1'
    ASTRO_DISABLE_UPDATE_CHECK = 'true'
    ASTRO_TELEMETRY_DISABLED = '1'
    PUBLIC_PROFILE_API_BASE = $null
    PUBLIC_API_BASE = $null
    PUBLIC_NEWS_API_BASE = '/'
    PUBLIC_CAMPUS_API_BASE = '/'
}
$saved = @{}
try {
    foreach ($name in $settings.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $settings[$name])
    }
    $child = Start-Process -FilePath (Get-Command node.exe).Source -WindowStyle Hidden -PassThru `
        -WorkingDirectory $root -ArgumentList "node_modules/astro/bin/astro.mjs dev --host 0.0.0.0 --port $Port" `
        -RedirectStandardOutput (Join-Path $logs 'lan.out.log') -RedirectStandardError (Join-Path $logs 'lan.err.log')
    Write-Output "Starting Astro (PID $($child.Id)). Check $logs and verify http://127.0.0.1:$Port/zh/."
} finally {
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
}
