# Arrête l'API et le portail lancés par scripts\start.ps1 (et seulement eux).
#   powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
$Root = Split-Path -Parent $PSScriptRoot
$Pids = Join-Path $Root ".run\pids.txt"

if (-not (Test-Path $Pids)) { Write-Host "Rien à arrêter (aucune instance lancée par start.ps1)."; exit 0 }

$Written = (Get-Item $Pids).LastWriteTime
foreach ($id in Get-Content $Pids) {
    $proc = if ($id) { Get-Process -Id $id -ErrorAction SilentlyContinue }
    # Après un redémarrage du PC, Windows peut redonner ce numéro à un autre programme
    if ($proc -and $proc.StartTime -le $Written) {
        # /T : arrête aussi uvicorn / streamlit lancés depuis la fenêtre
        taskkill /PID $id /T /F | Out-Null
        Write-Host "Arrêté : processus $id et ses enfants"
    }
}
Remove-Item $Pids, (Join-Path $Root ".run\api_url.txt") -ErrorAction SilentlyContinue
Write-Host "Terminé." -ForegroundColor Green
