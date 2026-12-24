$ErrorActionPreference = "Stop"
$RepoDir = "C:\Users\gonza\sepa-precios-bot"
$LogFile = Join-Path $RepoDir "data\windows_task.log"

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
    Show-WindowsAlert -Title "SEPA Bot: Fallo la actualizacion" -Message "No se pudieron bajar/procesar los precios SEPA. Revisa data\windows_task.log." -IconType "Error"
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

$dataDate = $outMap["data_date"]
$stale = $outMap["stale"]
$ageDays = $outMap["age_days"]
$chainEvents = $outMap["chain_events"]

if ($stale -eq "true") {
    Show-WindowsAlert -Title "SEPA Bot: Dato viejo ($ageDays dias)" -Message "El ultimo archivo SEPA disponible es del $dataDate." -IconType "Warning"
}
if ($chainEvents) {
    Show-WindowsAlert -Title "SEPA Bot: Novedad en cadenas" -Message $chainEvents -IconType "Info"
}

# Subir cambios a GitHub sin inflar historial
try {
    & git add data/precios_menudata.json data/precios_dataprecios.json data/frescos_revision_manual.json data/dp_index.json data/dp_shards data/manifest.json data/chain_status.json 2>&1 | Out-Null
    if (Test-Path (Join-Path $RepoDir "data\precios_revision.json")) {
        & git add data/precios_revision.json 2>&1 | Out-Null
    }
    & git diff --cached --quiet
    if ($LASTEXITCODE -ne 0) {
        $lastMsg = (& git log -1 --pretty=%s 2>$null)
        if ($lastMsg -match "^chore\(sepa-snapshot\):") {
            & git commit --amend -m "chore(sepa-snapshot): $dataDate [skip ci]" 2>&1 | Out-Null
            & git push --force-with-lease origin main 2>&1 | ForEach-Object { Add-Content -Path $LogFile -Value $_ }
        } else {
            & git commit -m "chore(sepa-snapshot): $dataDate [skip ci]" 2>&1 | Out-Null
            & git push origin main 2>&1 | ForEach-Object { Add-Content -Path $LogFile -Value $_ }
        }
        if ($LASTEXITCODE -ne 0) {
            Show-WindowsAlert -Title "SEPA Bot: Fallo git push" -Message "Los precios se guardaron local, pero fallo la subida a GitHub." -IconType "Error"
            exit 1
        }
    }
    Add-Content -Path $LogFile -Value "=== Fin OK ($dataDate) ==="
} catch {
    Add-Content -Path $LogFile -Value "EXCEPCION GIT: $_"
    Show-WindowsAlert -Title "SEPA Bot: Error subiendo a GitHub" -Message "$_" -IconType "Error"
    exit 1
}

exit 0
