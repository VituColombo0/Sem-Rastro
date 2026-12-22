# Sem-Rastro: prepara o ambiente (só na primeira vez) e abre a página no navegador.
#
# Uso (PowerShell):  powershell -ExecutionPolicy Bypass -File scripts\iniciar.ps1 [-Leve] [-Reinstalar] [opções do semrastro-app]
#   -Leve        instala só a API (sem PyTorch). Limpa metadados, C2PA e ruído de câmera,
#                mas não tem o modo completo (regeneração com IA). Baixa bem menos.
#   -Reinstalar  refaz o ambiente mesmo que já esteja pronto.
#   Demais opções vão para o semrastro-app (ex.: --porta 8080, --sem-navegador).
#
# Não pede administrador: o uv e o Python ficam na pasta do usuário e as bibliotecas em .venv\.
[CmdletBinding(PositionalBinding = $false)]
param(
    [switch]$Leve,
    [switch]$Reinstalar,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsApp = @()
)
$ErrorActionPreference = "Stop"
$Raiz = Split-Path -Parent $PSScriptRoot
Set-Location $Raiz

# Aceita também --leve e --reinstalar (mesma sintaxe do iniciar.sh).
$resto = @()
foreach ($a in $ArgsApp) {
    switch ($a) {
        "--leve" { $Leve = $true }
        "--reinstalar" { $Reinstalar = $true }
        default { $resto += $a }
    }
}
$ArgsApp = $resto

$Extras = if ($Leve) { @("api") } elseif ($env:SEMRASTRO_EXTRAS) { $env:SEMRASTRO_EXTRAS -split "\s+" } else { @("api", "completo") }

# 1. uv (gerenciador de Python e pacotes da Astral), instalado na pasta do usuário.
$env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "==> Instalando o uv (https://astral.sh/uv) na sua pasta de usuário..."
    # Instalador oficial da Astral, versão fixa, por HTTPS; TLS 1.2 forçado para o PowerShell 5.1.
    $uvVersao = if ($env:UV_VERSAO) { $env:UV_VERSAO } else { "0.13.15" }
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; irm https://astral.sh/uv/$uvVersao/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error "O uv foi instalado, mas não está no PATH. Abra um terminal novo e rode de novo."
    }
}

# 2. GPU: o modo completo usa CUDA se houver placa NVIDIA.
$TemNvidia = $false
if ($Extras -contains "completo") {
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($smi) {
        # Sem Select-Object -First no pipeline: ele interrompe o comando antes do código de saída.
        # No PowerShell 5.1, com "Stop", qualquer linha no stderr redirecionado vira erro fatal.
        $ErrorActionPreference = "Continue"
        $saida = @(& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null)
        $codigo = $LASTEXITCODE
        $ErrorActionPreference = "Stop"
        $nome = if ($saida.Count -gt 0) { "$($saida[0])".Trim() } else { "" }
        if ($codigo -eq 0 -and $nome) {
            $TemNvidia = $true
            Write-Host "==> GPU NVIDIA encontrada: $nome"
        }
    }
    if (-not $TemNvidia) {
        Write-Host "==> Aviso: nenhuma GPU NVIDIA encontrada (nvidia-smi ausente ou sem placa)." -ForegroundColor Yellow
        Write-Host "    A limpeza de metadados funciona normalmente; o modo completo vai rodar na CPU (lento)."
        Write-Host "    Para instalar sem PyTorch, use: scripts\iniciar.bat --leve"
    }
}

# 3. Ambiente: uv sync a partir do uv.lock, só quando algo mudou.
$hashLock = (Get-FileHash uv.lock -Algorithm SHA256).Hash
$hashProj = (Get-FileHash pyproject.toml -Algorithm SHA256).Hash
$Assinatura = "extras=$($Extras -join ' ') lock=$hashLock proj=$hashProj gpu=$TemNvidia"
$Marca = ".venv\.semrastro-instalado"
$App = ".venv\Scripts\semrastro-app.exe"
$Python = ".venv\Scripts\python.exe"
$atual = if (Test-Path $Marca) { (Get-Content $Marca -Raw).Trim() } else { "" }
if ($Reinstalar -or -not (Test-Path $App) -or $atual -ne $Assinatura) {
    Write-Host "==> Preparando o ambiente (extras: $($Extras -join ' ')). Na primeira vez isso pode levar vários minutos."
    $argsSync = @("sync", "--frozen", "--no-dev", "--python", "3.12")
    foreach ($e in $Extras) { $argsSync += @("--extra", $e) }
    & uv @argsSync
    if ($LASTEXITCODE -ne 0) { Write-Error "uv sync falhou (código $LASTEXITCODE)." }

    # O PyTorch do PyPI para Windows é só CPU. Com placa NVIDIA, troca pela versão CUDA
    # do índice oficial do PyTorch, mantendo as mesmas versões do uv.lock.
    if ($TemNvidia) {
        $ErrorActionPreference = "Continue"  # avisos do PyTorch no stderr não podem abortar
        $cuda = @(& $Python -c "import torch; print(torch.cuda.is_available())" 2>$null)
        $ErrorActionPreference = "Stop"
        if ($cuda -notcontains "True") {
            $vt = & $Python -c "import torch; print(torch.__version__.split('+')[0])"
            $vv = & $Python -c "import torchvision; print(torchvision.__version__.split('+')[0])"
            Write-Host "==> Instalando o PyTorch $vt com CUDA (índice oficial do PyTorch)..."
            $ok = $false
            # Só torch e torchvision são trocados: um --reinstall geral buscaria também Pillow,
            # NumPy etc. no índice do PyTorch, que nem sempre tem as versões do uv.lock.
            foreach ($cu in @("cu132", "cu130", "cu128")) {
                & uv pip install --python $Python --reinstall-package torch --reinstall-package torchvision "torch==$vt" "torchvision==$vv" --index-url "https://download.pytorch.org/whl/$cu"
                if ($LASTEXITCODE -eq 0) { $ok = $true; Write-Host "==> PyTorch com CUDA instalado ($cu)."; break }
            }
            if (-not $ok) {
                Write-Host "==> Não consegui instalar o PyTorch com CUDA; o modo completo vai usar a CPU." -ForegroundColor Yellow
                Write-Host "    Atualize o driver da NVIDIA e rode de novo com -Reinstalar."
            }
        }
    }
    Set-Content -Path $Marca -Value $Assinatura -Encoding UTF8
} else {
    Write-Host "==> Ambiente pronto (extras: $($Extras -join ' '))."
}

# 4. Abre o Sem-Rastro.
& $App @ArgsApp
exit $LASTEXITCODE
