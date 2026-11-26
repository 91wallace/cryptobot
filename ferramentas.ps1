param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsRestantes
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$PythonVenv = Join-Path $Root ".venv_tools\Scripts\python.exe"
$CliScript = Join-Path $Root "tools_cli.py"

if (-not (Test-Path $PythonVenv)) {
    Write-Host "Ambiente '.venv_tools' nao encontrado em $PythonVenv." -ForegroundColor Red
    exit 1
}

if (-not $ArgsRestantes -or $ArgsRestantes.Count -eq 0) {
    $ArgsRestantes = @("status")
}

Push-Location $Root
try {
    & $PythonVenv $CliScript @ArgsRestantes
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
