param(
    [Parameter(Mandatory=$true)][ValidateSet('ai','api')][string]$Role,
    [Parameter(Mandatory=$true)][string]$ConfigPath
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
$keys = @('RESEARCH_INFERENCE_ENABLED','RESEARCH_SERVICE_TOKEN','RESEARCH_CLIENT_TOKEN','RESEARCH_PROFILE_PATH','RESEARCH_ARTIFACT_RUN','RESEARCH_AI_URL')
foreach ($key in $keys) {
    $value = $config.$key
    if ($value -isnot [string] -or [string]::IsNullOrWhiteSpace($value)) { throw 'RESEARCH_CONFIG_INVALID' }
    [Environment]::SetEnvironmentVariable($key, $value, 'Process')
}
Push-Location $repoRoot
try {
    if ($Role -eq 'ai') {
        & '.\services\training\.venv\Scripts\python.exe' -m uvicorn research_main:app --app-dir services/ai --host 127.0.0.1 --port 8001 --workers 1 --no-access-log
    } else {
        Set-Location (Join-Path $repoRoot 'apps/api')
        & npm.cmd run dev
    }
    $resultCode = $LASTEXITCODE
} finally {
    Pop-Location
    # Tokens remain in the private config; do not print them.
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $null, 'Process') }
}
exit $resultCode
