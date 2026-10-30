param([int]$ServiceProcessId = 37608, [string]$RunLabel = '')
$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$outputPath = Join-Path $projectPath 'outputs\subject_policy_fix_20261030'
$pythonPath = Join-Path $projectPath '.venv-real\Scripts\python.exe'
New-Item -ItemType Directory -Path $outputPath -Force | Out-Null
$serviceProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ServiceProcessId"
if ($null -eq $serviceProcess -or $serviceProcess.CommandLine -notmatch 'run_backend4_real\.py' -or $serviceProcess.CommandLine -notmatch 'deepseek-run') {
    throw 'Expected backend process identity was not confirmed'
}
$baseArguments = @('-I', '-B', '-u', '-X', 'utf8', 'scripts/run_backend4_real.py', '--backend-root', 'local-real/backend-runtime', '--env-file', 'local-real/.env')
$checkOut = Join-Path $outputPath 'readiness.stdout.log'
$checkErr = Join-Path $outputPath 'readiness.stderr.log'
Write-Output 'Checking model readiness before stopping the existing service.'
$checkProcess = Start-Process -FilePath $pythonPath -ArgumentList ($baseArguments + @('--check-only')) -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput $checkOut -RedirectStandardError $checkErr -PassThru
$checkProcess.WaitForExit()
$checkProcess.Refresh()
if ($checkProcess.ExitCode -ne 0) {
    Get-Content -LiteralPath $checkOut -Tail 2
    throw 'Readiness check failed; original service was retained'
}
Push-Location -LiteralPath $projectPath
try {
    $snapshotArguments = @('-I', '-B', '-X', 'utf8', 'scripts/subject_rollout_snapshot.py', 'before')
    if ($RunLabel) { $snapshotArguments += $RunLabel }
    & $pythonPath @snapshotArguments
    if ($LASTEXITCODE -ne 0) { throw 'Snapshot check failed; original service was retained' }
    Write-Output 'Readiness passed and backup saved. Restarting the verified local service.'
    Stop-Process -Id $ServiceProcessId -ErrorAction Stop
    Wait-Process -Id $ServiceProcessId -Timeout 15 -ErrorAction SilentlyContinue
    $launchOut = Join-Path $outputPath 'service.stdout.log'
    $launchErr = Join-Path $outputPath 'service.stderr.log'
    $serveArguments = $baseArguments + @('--work-dir', 'local-real/deepseek-run', '--movie-source', '../../远端分支/feat-strategy-recommendation/data/movie_matching/redial_v33.db', '--port', '8002', '--resume')
    $newProcess = Start-Process -FilePath $pythonPath -ArgumentList $serveArguments -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput $launchOut -RedirectStandardError $launchErr -PassThru
    $deadline = (Get-Date).AddMinutes(4)
    $ready = $false
    do {
        Start-Sleep -Seconds 2
        $newProcess.Refresh()
        if ($newProcess.HasExited) { break }
        try {
            $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8002/api/v1/health' -TimeoutSec 2
            $startLog = Get-Content -LiteralPath $launchOut -Raw
            $ready = $health.dependency_mode -eq 'real' -and $startLog.Contains('session-exclusions-count-and-subjects-v2') -and $startLog.Contains('subject_policy_sha256')
        } catch { $ready = $false }
    } until ($ready -or (Get-Date) -gt $deadline)
    if (-not $ready) {
        Get-Content -LiteralPath $launchOut -Tail 3
        throw 'New service did not become ready; inspect saved startup logs'
    }
    $snapshotArguments[5] = 'after'
    & $pythonPath @snapshotArguments
    if ($LASTEXITCODE -ne 0) { throw 'Business data verification failed' }
    $result = [ordered]@{ status = 'activated'; policy = 'session-exclusions-count-and-subjects-v2'; launcher_process_id = $newProcess.Id; original_process_id = $ServiceProcessId; business_tables_unchanged = $true }
    $result | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $outputPath 'activation.json') -Encoding utf8
    $result | ConvertTo-Json -Compress
} finally {
    Pop-Location
}
