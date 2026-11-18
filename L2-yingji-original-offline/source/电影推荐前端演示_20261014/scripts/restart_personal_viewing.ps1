param([Parameter(Mandatory=$true)][int]$ServiceProcessId)
$ErrorActionPreference = 'Stop'
$projectPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$logPath = Join-Path $projectPath 'local-real\viewing-activation'
$pythonPath = Join-Path $projectPath '.venv-real\Scripts\python.exe'
$listener = @(Get-NetTCPConnection -LocalPort 8002 -State Listen)
$serviceProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ServiceProcessId"
if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1' -or $listener[0].OwningProcess -ne $ServiceProcessId -or
    $null -eq $serviceProcess -or $serviceProcess.CommandLine -notmatch 'run_backend4_real\.py' -or
    $serviceProcess.CommandLine -notmatch 'deepseek-run') { throw 'Expected local backend identity not confirmed; service retained' }
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$baseArguments = @('-I','-B','-u','-X','utf8','scripts/run_backend4_real.py','--backend-root','local-real/backend-runtime','--env-file','local-real/.env')
$checkProcess = Start-Process -FilePath $pythonPath -ArgumentList ($baseArguments + @('--check-only')) -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'readiness.stdout.log') -RedirectStandardError (Join-Path $logPath 'readiness.stderr.log') -PassThru
$checkProcess.WaitForExit()
$checkProcess.Refresh()
if ($checkProcess.ExitCode -ne 0) { throw 'Readiness check failed; existing service retained' }
Push-Location -LiteralPath $projectPath
try {
    & $pythonPath -I -B -X utf8 scripts/viewing_rollout_snapshot.py before
    if ($LASTEXITCODE -ne 0) { throw 'Backup or active-request check failed; existing service retained' }
    Stop-Process -Id $ServiceProcessId -ErrorAction Stop
    Wait-Process -Id $ServiceProcessId -Timeout 15 -ErrorAction SilentlyContinue
    $serveArguments = $baseArguments + @('--work-dir','local-real/deepseek-run','--movie-source','../../远端分支/feat-strategy-recommendation/data/movie_matching/redial_v33.db','--port','8002','--resume')
    $newProcess = Start-Process -FilePath $pythonPath -ArgumentList $serveArguments -WorkingDirectory $projectPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'service.stdout.log') -RedirectStandardError (Join-Path $logPath 'service.stderr.log') -PassThru
    $newProcess.Id | Set-Content -LiteralPath (Join-Path $logPath 'service.pid')
    [pscustomobject]@{status='starting';launcher_process_id=$newProcess.Id} | ConvertTo-Json -Compress
} finally { Pop-Location }
