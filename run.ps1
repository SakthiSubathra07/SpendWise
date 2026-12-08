$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & python -m venv (Join-Path $PSScriptRoot '.venv')
    if ($LASTEXITCODE -ne 0) {
        throw 'Creating the project virtual environment failed.'
    }

    & $venvPython -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) {
        throw 'Installing project requirements failed.'
    }
}

$localEnv = Join-Path $PSScriptRoot '.env'
$hasLocalSecretKey = (Test-Path -LiteralPath $localEnv -PathType Leaf) -and
    (Select-String -Path $localEnv -Pattern '^\s*SECRET_KEY\s*=\s*\S' -Quiet)
if ([string]::IsNullOrWhiteSpace($env:SECRET_KEY) -and -not $hasLocalSecretKey) {
    $env:SECRET_KEY = 'spendwise-local-development-key'
}

$server = Start-Process -FilePath $venvPython -ArgumentList 'app.py' -WorkingDirectory $PSScriptRoot -NoNewWindow -PassThru
Write-Output "SpendWise server PID: $($server.Id)"
try {
    Start-Sleep -Seconds 2
    Start-Process 'http://127.0.0.1:5000'
    $server.WaitForExit()
}
finally {
    if (-not $server.HasExited) {
        Stop-Process -Id $server.Id
    }
}
