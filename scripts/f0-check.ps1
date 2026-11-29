# Fase 0 — validação do ambiente JARBAS
# Uso: .\scripts\f0-check.ps1
$ErrorActionPreference = "Stop"
# W2-10: zero caminho hardcoded — converte a raiz do repo (Windows) para WSL.
$repo = Split-Path $PSScriptRoot -Parent
$repoPosix = $repo -replace '\\', '/'
$mnt = "/mnt/" + $repoPosix.Substring(0, 1).ToLowerInvariant() + $repoPosix.Substring(2)
$script:total = 0
$pass = 0; $fail = 0
function Check([string]$name, [bool]$ok, [string]$hint = "") {
    $script:total++
    if ($ok) { $script:pass++; Write-Host "[OK]   $name" -ForegroundColor Green }
    else     { $script:fail++; Write-Host "[FAIL] $name" -ForegroundColor Red
               if ($hint) { Write-Host "       -> $hint" -ForegroundColor Yellow } }
}

Write-Host "=== JARBAS Fase 0 check ===" -ForegroundColor Cyan

# 1. WSL presente?
$wslOk = $false
try { $null = & wsl.exe --status 2>&1; $wslOk = ($LASTEXITCODE -eq 0) } catch {}
Check "WSL instalado" $wslOk "rode: wsl --install --no-distribution (requer admin + reboot)"

# 2. Distribuição NixOS registrada?
$distros = ""
if ($wslOk) {
    $distros = (& wsl.exe -l -q 2>&1 | Out-String) -replace "`0", ""
}
$hasNixOS = $distros -match "NixOS"
Check "Distribuicao NixOS no WSL" $hasNixOS `
    "baixe: github.com/nixos/NixOS-WSL/releases -> wsl --import NixOS <dir> <tarball>"

# 3. Nix dentro do NixOS?
$nixVer = ""
if ($hasNixOS) {
    $nixVer = (& wsl.exe -d NixOS -u root -- nix --version 2>&1 | Out-String) -replace "`0", ""
}
Check "Nix dentro do NixOS" ($nixVer -match "nix") "instale com: sh <(curl -L https://nixos.org/nix/install)"

# 4. Flake do JARBAS avaliável?
$flakePath = Join-Path (Split-Path $PSScriptRoot -Parent) "flake.nix"
Check "flake.nix existe" (Test-Path $flakePath)
if ($hasNixOS -and (Test-Path $flakePath)) {
    $check = & wsl.exe -d NixOS -- bash -lc "cd '$mnt' && nix flake check 2>&1" | Out-String
    Check "nix flake check" ($LASTEXITCODE -eq 0) ($check.Substring(0, [Math]::Min(300, $check.Length)))
}

# 5. Ollama (serviço declarado no módulo nixosModules.jarbas)
$ollama = ""
if ($hasNixOS) { $ollama = (& wsl.exe -d NixOS -u root -- systemctl is-active ollama 2>&1 | Out-String) -replace "`0","" }
Check "servico ollama ativo" ($ollama -match "active") "nixos-rebuild switch com o modulo jarbas"

Write-Host "`n=== $pass/$($script:total) passaram, $fail falharam ===" -ForegroundColor Cyan
exit $fail
