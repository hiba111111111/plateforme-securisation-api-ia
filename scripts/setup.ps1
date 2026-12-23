# Installation complète en une commande (Windows PowerShell) :
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#
# - .venv          : backend (FastAPI, modèle IA, tests)
# - .venv-frontend : portail Streamlit (environnement séparé : Streamlit récent
#                    impose une version de starlette incompatible avec FastAPI 0.115)
# - .env           : généré avec des secrets aléatoires s'il n'existe pas
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Invoke-Step($Message, [scriptblock]$Action) {
    Write-Host "==> $Message" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) { throw "Échec : $Message" }
}

$py = (Get-Command python -ErrorAction Stop).Source
$version = & $py -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ([version]$version -lt [version]"3.11" -or [version]$version -gt [version]"3.12") {
    throw "Python 3.11 ou 3.12 requis : torch 2.5.1 n'existe pas pour $version"
}

if (-not (Test-Path .venv)) { Invoke-Step "Création de .venv" { & $py -m venv .venv } }
Invoke-Step "Dépendances backend (dont PyTorch CPU, ~1 Go)" {
    .venv\Scripts\python -m pip install --quiet --upgrade pip
    .venv\Scripts\python -m pip install --quiet -r requirements.txt
}

if (-not (Test-Path .venv-frontend)) { Invoke-Step "Création de .venv-frontend" { & $py -m venv .venv-frontend } }
Invoke-Step "Dépendances du portail" {
    .venv-frontend\Scripts\python -m pip install --quiet --upgrade pip
    .venv-frontend\Scripts\python -m pip install --quiet -r frontend\requirements.txt
}

Invoke-Step "Fichier .env" { .venv\Scripts\python scripts\generate_env.py }

Invoke-Step "Tests backend (modèle simulé)" {
    Push-Location backend
    try { ..\.venv\Scripts\python -m pytest -q -p no:warnings } finally { Pop-Location }
}

Write-Host ""
Write-Host "Installation terminée. Lancer : powershell -ExecutionPolicy Bypass -File scripts\start.ps1" -ForegroundColor Green
