param([Parameter(Mandatory=$true)][int]$ServiceProcessId, [switch]$ResumeBackup, [switch]$DiagnosticService)
$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$outputPath = Join-Path $projectPath 'outputs\recommendation_constraints_20261031\activation'
$pythonPath = Join-Path $projectPath '.venv-real\Scripts\python.exe'
New-Item -ItemType Directory -Path $outputPath -Force | Out-Null
$listener = @(Get-NetTCPConnection -LocalPort 8002 -State Listen)
$serviceProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ServiceProcessId"
$expectedLauncher = if ($DiagnosticService) { 'diagnose_constraints_startup\.py' } else { 'run_backend4_real\.py' }
if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1' -or
    $listener[0].OwningProcess -ne $ServiceProcessId -or $null -eq $serviceProcess -or
    $serviceProcess.CommandLine -notmatch $expectedLauncher -or
    $serviceProcess.CommandLine -notmatch 'deepseek-run') {
    throw 'Expected local backend identity was not confirmed; service retained'
}
$baseArguments = @('-I', '-B', '-u', '-X', 'utf8', 'scripts/run_backend4_real.py', '--backend-root', 'local-real/backend-runtime', '--env-file', 'local-real/.env')
Push-Location -LiteralPath $projectPath
try {
    & $pythonPath @baseArguments --check-only 1> (Join-Path $outputPath 'readiness.stdout.log') 2> (Join-Path $outputPath 'readiness.stderr.log')
    $checkExitCode = $LASTEXITCODE
} finally { Pop-Location }
if ($checkExitCode -ne 0) { throw 'Readiness check failed; original service retained' }
Push-Location -LiteralPath $projectPath
try {
    $snapshotAction = if ($ResumeBackup) { 'after' } else { 'before' }
    & $pythonPath -I -B -X utf8 scripts/constraints_rollout_snapshot.py $snapshotAction
    if ($LASTEXITCODE -ne 0) { throw 'Backup or active-request check failed; original service retained' }
    Stop-Process -Id $ServiceProcessId -ErrorAction Stop
    Wait-Process -Id $ServiceProcessId -Timeout 15 -ErrorAction SilentlyContinue
    $serveArguments = $baseArguments + @('--work-dir', 'local-real/deepseek-run', '--movie-source', '../../远端分支/feat-strategy-recommendation/data/movie_matching/redial_v33.db', '--port', '8002', '--resume')
    $newProcess = Start-Process -FilePath $pythonPath -ArgumentList $serveArguments -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $outputPath 'service.stdout.log') -RedirectStandardError (Join-Path $outputPath 'service.stderr.log') -PassThru
    $deadline = (Get-Date).AddMinutes(3)
    $ready = $false
    do {
        Start-Sleep -Seconds 1
        $newProcess.Refresh()
        if ($newProcess.HasExited) { break }
        try {
            $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8002/api/v1/health' -TimeoutSec 2
            $launchLog = Get-Content -LiteralPath (Join-Path $outputPath 'service.stdout.log') -Raw
            $ready = $health.dependency_mode -eq 'real' -and $launchLog.Contains('recommendation-constraints-v1')
        } catch { $ready = $false }
    } until ($ready -or (Get-Date) -gt $deadline)
    if (-not $ready) { throw 'Updated service did not become ready; inspect saved startup logs' }
    & $pythonPath -I -B -X utf8 scripts/constraints_rollout_snapshot.py after
    if ($LASTEXITCODE -ne 0) { throw 'Existing business data changed; review the backup' }
    $result = [ordered]@{status='activated'; feature='recommendation-constraints-v1'; launcher_process_id=$newProcess.Id; business_tables_unchanged=$true}
    $result | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputPath 'activation.json') -Encoding utf8
    $result | ConvertTo-Json -Compress
} finally { Pop-Location }
