$ErrorActionPreference = "Stop"
$RepoDir = "C:\Users\gonza\sepa-precios-bot"
$LogFile = Join-Path $RepoDir "data\windows_task.log"
$SuccessFlagFile = Join-Path $RepoDir "data\last_success_run.txt"
$TodayStr = Get-Date -Format "yyyy-MM-dd"

# Lock de instancia unica para que nunca corran dos a la vez
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($false, "Global\SEPA-Precios-Bot-Diario-Lock", [ref]$createdNew)
$hasLock = $false
try {
    $hasLock = $mutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
    $hasLock = $true
}
if (-not $hasLock) {
    Add-Content -Path $LogFile -Value "=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Otra instancia en ejecucion. Saliendo. ==="
    exit 0
}

try {
    if (Test-Path $SuccessFlagFile) {
        $lastOkDay = (Get-Content $SuccessFlagFile -Raw).Trim()
        if ($lastOkDay -eq $TodayStr) {
            Add-Content -Path $LogFile -Value "=== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Hoy ($TodayStr) ya se actualizo con exito. No se vuelve a correr. ==="
            exit 0
        }
    }

function Show-WindowsAlert {
    param(
        [string]$Title,
        [string]$Message,
        [string]$IconType = "Warning"
    )
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.BalloonTipIcon = $IconType
        $notify.BalloonTipTitle = $Title
        $notify.BalloonTipText = $Message
        $notify.Visible = $true
        $notify.ShowBalloonTip(10000)
        Start-Sleep -Seconds 2
        $notify.Dispose()
    } catch {
        # Fallback silencioso si no hay sesion grafica activa
    }
}

Set-Location $RepoDir
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $LogFile -Value "=== Inicio corrida $ts ==="

$ghOut = Join-Path $RepoDir "data\_gh_out.txt"
if (Test-Path $ghOut) { Remove-Item $ghOut -Force }
$env:GITHUB_OUTPUT = $ghOut

$botExit = 0
try {
    $output = & python (Join-Path $RepoDir "scripts\run_sepa_bot.py") 2>&1
    $botExit = $LASTEXITCODE
    $output | ForEach-Object { Add-Content -Path $LogFile -Value $_ }
} catch {
    $botExit = 1
    Add-Content -Path $LogFile -Value "EXCEPCION: $_"
}

if ($botExit -ne 0) {
    $curHour = (Get-Date).Hour
    if ($curHour -eq 9 -or $curHour -eq 23) {
        Show-WindowsAlert -Title "SEPA Bot: Fallo la actualizacion" -Message "No se pudieron bajar/procesar los precios SEPA. Revisa data\windows_task.log." -IconType "Error"
    }
    exit $botExit
}

# Leer outputs de estado del bot
$outMap = @{}
if (Test-Path $ghOut) {
    Get-Content $ghOut | ForEach-Object {
        if ($_ -match "^([^=]+)=(.*)$") {
            $outMap[$matches[1]] = $matches[2]
        }
    }
    Remove-Item $ghOut -Force
}

$dataUpdated = $outMap["data_updated"]
$dataDate = $outMap["data_date"]
$stale = $outMap["stale"]
$ageDays = $outMap["age_days"]
$chainEvents = $outMap["chain_events"]

if ($dataUpdated -ne "true") {
    Add-Content -Path $LogFile -Value "=== Sin datos nuevos ($dataDate). No se publica ni se cierra el dia; seguira reintentando cada hora. ==="
    exit 0
}

if ($stale -eq "true") {
    Show-WindowsAlert -Title "SEPA Bot: Dato viejo ($ageDays dias)" -Message "El ultimo archivo SEPA disponible es del $dataDate." -IconType "Warning"
}
if ($chainEvents) {
    Show-WindowsAlert -Title "SEPA Bot: Novedad en cadenas" -Message $chainEvents -IconType "Info"
}

# Subir cambios a GitHub sin inflar historial ni chocar con promos-v2
$prevEAP = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    & git fetch origin main 2>&1 | ForEach-Object { Add-Content -Path $LogFile -Value "$_" }
    & git merge --no-edit -X ours origin/main 2>&1 | ForEach-Object { Add-Content -Path $LogFile -Value "$_" }

    & git add data/precios_menudata.json data/dp_catalog.json data/dp_sucursales.json data/dp_zonas data/zonas data/manifest.json data/chain_status.json 2>&1 | Out-Null
    if (Test-Path (Join-Path $RepoDir "data\precios_revision.json")) {
        & git add data/precios_revision.json 2>&1 | Out-Null
    }
    & git diff --cached --quiet
    if ($LASTEXITCODE -ne 0) {
        $lastMsg = (& git log -1 --pretty=%s 2>$null)
        if ($lastMsg -match "^chore\(sepa-snapshot\):") {
            & git commit --amend -m "chore(sepa-snapshot): $dataDate [skip ci]" 2>&1 | Out-Null
            $pushOut = & git push --force-with-lease origin main 2>&1
        } else {
            & git commit -m "chore(sepa-snapshot): $dataDate [skip ci]" 2>&1 | Out-Null
            $pushOut = & git push origin main 2>&1
        }
        $pushExit = $LASTEXITCODE
        $pushOut | ForEach-Object { Add-Content -Path $LogFile -Value "$_" }
        if ($pushExit -ne 0) {
            Show-WindowsAlert -Title "SEPA Bot: Fallo git push" -Message "Los precios se guardaron local, pero fallo la subida a GitHub." -IconType "Error"
            exit 1
        }
    }
    Set-Content -Path $SuccessFlagFile -Value $TodayStr -NoNewline
    Add-Content -Path $LogFile -Value "=== Fin OK ($dataDate) ==="
} catch {
    Add-Content -Path $LogFile -Value "EXCEPCION GIT: $_"
    Show-WindowsAlert -Title "SEPA Bot: Error subiendo a GitHub" -Message "$_" -IconType "Error"
    exit 1
} finally {
    $ErrorActionPreference = $prevEAP
}

} finally {
    if ($hasLock) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}

exit 0
