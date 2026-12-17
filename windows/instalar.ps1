# Instala o PC Screen Helper para o usuario atual. Nao precisa de administrador,
# exceto na instalacao do Tailscale, se ele ainda nao existir.
param([switch]$SemTailscale)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$destino = Join-Path $env:LOCALAPPDATA 'PCScreenHelper'
$versaoPython = '3.13.17'
$hashPython = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
$python = Join-Path $destino 'python\python.exe'

function Rodar([string]$comando) {
    & $python (Join-Path $destino 'gerenciar.py') $comando
    if ($LASTEXITCODE -ne 0) { throw "Falhou a etapa: $comando" }
}

try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'E preciso Windows de 64 bits.' }
    New-Item -ItemType Directory -Force $destino | Out-Null
    if ((Test-Path $python) -and (Test-Path (Join-Path $destino 'gerenciar.py'))) { Rodar 'parar' }

    if (-not (Test-Path $python)) {
        Write-Host 'Baixando o Python portatil (python.org)...'
        $zip = Join-Path ([IO.Path]::GetTempPath()) ("psh-python-" + [guid]::NewGuid() + ".zip")
        Invoke-WebRequest -UseBasicParsing "https://www.python.org/ftp/python/$versaoPython/python-$versaoPython-embed-amd64.zip" -OutFile $zip
        if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $hashPython) { throw 'O Python baixado nao confere com o original.' }
        Expand-Archive $zip (Join-Path $destino 'python') -Force
        Remove-Item $zip
    }

    Get-ChildItem $PSScriptRoot -File | Copy-Item -Destination $destino -Force
    Rodar 'configurar'

    if (-not $SemTailscale) {
        $ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
        if (-not (Test-Path $ts) -and (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host 'Instalando o Tailscale, que cria o endereco de acesso. O Windows vai pedir permissao.'
            winget install --id Tailscale.Tailscale -e
        }
        Rodar 'conectar'
        Rodar 'dados'
    }
    Write-Host "Pronto. Comandos: $destino\pc-screen-helper.cmd status"
} catch {
    Write-Host "Erro: $_" -ForegroundColor Red
    exit 1
}
