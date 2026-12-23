# Lance l'API et le portail sur des ports LIBRES, choisis automatiquement :
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -NoAI      # sans le modèle
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -ApiPort 9000 -PortalPort 9001
#
# Si un port est déjà pris (par exemple par un autre projet), le suivant est essayé.
# Le portail reçoit automatiquement l'adresse de l'API (API_BASE_URL) ; l'adresse est
# aussi écrite dans .run\api_url.txt pour scripts\demo_burst.py.
# Arrêt : powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
param(
    [switch]$NoAI,
    [int]$ApiPort = 8800,
    [int]$PortalPort = 8600
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RunDir = Join-Path $Root ".run"

if (-not (Test-Path "$Root\.env")) { throw ".env absent : lancer d'abord scripts\setup.ps1" }
if (Test-Path "$RunDir\pids.txt") {
    Write-Host "Une instance semble déjà lancée : exécuter d'abord scripts\stop.ps1" -ForegroundColor Yellow
    exit 1
}

function Test-PortFree([int]$Port) {
    # Occupé si un programme écoute dessus, quelle que soit l'adresse (127.0.0.1, 0.0.0.0, ::)
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { return $false }
    try {
        $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
        $l.Start(); $l.Stop(); return $true
    } catch { return $false }
}

function Find-FreePort([int]$Start, [int[]]$Exclude = @()) {
    for ($p = $Start; $p -lt $Start + 100; $p++) {
        if ($Exclude -notcontains $p -and (Test-PortFree $p)) { return $p }
        if ($Exclude -notcontains $p) { Write-Host "  port $p occupé, essai du suivant" -ForegroundColor DarkGray }
    }
    throw "Aucun port libre entre $Start et $($Start + 99)"
}

Write-Host "Recherche de ports libres..."
$api = Find-FreePort $ApiPort
$portal = Find-FreePort $PortalPort @($api)
$apiUrl = "http://127.0.0.1:$api/api/v1"

New-Item -ItemType Directory -Force $RunDir | Out-Null
Set-Content -Path "$RunDir\api_url.txt" -Value $apiUrl -Encoding ascii

$ai = if ($NoAI) { '$env:AI_ENABLED="false"; ' } else { '' }
$apiProc = Start-Process powershell -PassThru -WorkingDirectory "$Root\backend" -ArgumentList @(
    "-NoExit", "-Command",
    "$ai`$host.UI.RawUI.WindowTitle='API :$api'; ..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port $api"
)
# Le portail n'écoute que sur cette machine (pas d'accès depuis le Wi-Fi)
# Lancé depuis frontend\ : Streamlit n'y lit .streamlit\config.toml (thème, réglages) que là
$portalProc = Start-Process powershell -PassThru -WorkingDirectory "$Root\frontend" -ArgumentList @(
    "-NoExit", "-Command",
    "`$env:API_BASE_URL='$apiUrl'; `$host.UI.RawUI.WindowTitle='Portail :$portal'; ..\.venv-frontend\Scripts\python -m streamlit run app.py --server.port $portal --server.address localhost --server.headless true"
)
Set-Content -Path "$RunDir\pids.txt" -Value @($apiProc.Id, $portalProc.Id) -Encoding ascii

# Vérifie que c'est bien NOTRE API qui répond (format { success, data })
Write-Host "Démarrage de l'API sur le port $api..."
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    try {
        $h = Invoke-RestMethod -Uri "$apiUrl/health" -TimeoutSec 2
        if ($h.success -eq $true) { $ok = $true; break }
    } catch { }
}
if (-not $ok) { throw "L'API ne répond pas sur $apiUrl : voir la fenêtre « API :$api »" }

Write-Host ""
Write-Host "Projet lancé" -ForegroundColor Green
Write-Host "  Portail       : http://localhost:$portal"
Write-Host "  API (Swagger) : http://localhost:$api/docs"
Write-Host "  Santé         : $apiUrl/health"
Write-Host "Le modèle IA se charge en arrière-plan ($apiUrl/ai/info -> ready)."
Write-Host "Arrêt : powershell -ExecutionPolicy Bypass -File scripts\stop.ps1"
