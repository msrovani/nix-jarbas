# Fase 0 — pós-reboot: importa NixOS-WSL e valida o devshell JARBAS
# Uso (após reboot com features habilitadas): .\scripts\f0-install-nixos.ps1
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$bundle = Join-Path $PSScriptRoot "nixos.wsl"

Write-Host "=== JARBAS Fase 0: instalando NixOS-WSL ===" -ForegroundColor Cyan

# 1. WSL atualizado (Store version exigido pelo NixOS-WSL >= 2411)
& wsl.exe --update
if ($LASTEXITCODE -ne 0) { Write-Host "wsl --update falhou — tente a Store version do WSL" -ForegroundColor Red; exit 1 }

# 2. Bundle presente?
if (-not (Test-Path $bundle)) {
    Write-Host "Bundle nao encontrado: $bundle" -ForegroundColor Yellow
    $url = "https://github.com/nix-community/NixOS-WSL/releases/download/2605.7.2/nixos.wsl"
    Write-Host "Baixando $url ..." -ForegroundColor Yellow
    Invoke-WebRequest -Uri $url -OutFile $bundle -UseBasicParsing
}

# 3. Import (idempotente: pula se ja registrado)
$distros = (& wsl.exe -l -q 2>&1 | Out-String) -replace "`0", ""
if ($distros -match "NixOS") {
    Write-Host "NixOS ja registrado — pulando import" -ForegroundColor Green
} else {
    $installDir = "$env:LOCALAPPDATA\wsl\JARBAS-NixOS"
    & wsl.exe --install --from-file $bundle --name NixOS --location $installDir
    if ($LASTEXITCODE -ne 0) { Write-Host "import falhou" -ForegroundColor Red; exit 1 }
    Write-Host "NixOS importado -> $installDir" -ForegroundColor Green
}

# 4. Nix disponivel?
$nixVer = (& wsl.exe -d NixOS -u root -- nix --version 2>&1 | Out-String) -replace "`0", ""
if ($nixVer -match "nix") { Write-Host "OK: $nixVer" -ForegroundColor Green }
else { Write-Host "Nix nao encontrado dentro do NixOS" -ForegroundColor Red; exit 1 }

# 5. Avalia o flake do JARBAS dentro do NixOS
Write-Host "Avaliando flake.nix ..." -ForegroundColor Cyan
# W2-10: raiz do repo derivada do proprio script (sem caminho hardcoded).
$repoPosix = $repo -replace '\\', '/'
$mnt = "/mnt/" + $repoPosix.Substring(0, 1).ToLowerInvariant() + $repoPosix.Substring(2)
$check = & wsl.exe -d NixOS -- bash -lc "cd $mnt && nix flake check 2>&1" | Out-String
if ($LASTEXITCODE -eq 0) {
    Write-Host "OK: nix flake check verde" -ForegroundColor Green
} else {
    Write-Host "flake check:" -ForegroundColor Red
    Write-Host $check
}

# 6. Entra no devshell (valida shellHook)
Write-Host "Testando devshell ..." -ForegroundColor Cyan
& wsl.exe -d NixOS -- bash -lc "cd $mnt && nix develop --command bash -c 'uv --version && cargo --version && node --version && ollama --version'" | ForEach-Object { $_ -replace "`0","" }

Write-Host "`n=== Fase 0 concluida. Proximo: Fase 1 (clone do OpenJarvis) ===" -ForegroundColor Cyan
