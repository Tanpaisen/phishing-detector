param(
    [Parameter(Mandatory=$true)][ValidateSet('ai','api')][string]$Role,
    [Parameter(Mandatory=$true)][string]$ConfigPath,
    [switch]$Web
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
. (Join-Path $PSScriptRoot 'profile-integrity.ps1')
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
# Compatibility for private config created before the functional directory rename.
# Resolve only the known old profile path; keep tokens and config file unchanged.
$oldProfile = [IO.Path]::GetFullPath((Join-Path $repoRoot 'docs/g1-19/research-profile.example.json'))
$newProfile = Join-Path $repoRoot 'docs/research-serving/research-profile.example.json'
if (-not [string]::IsNullOrWhiteSpace($config.RESEARCH_PROFILE_PATH)) {
    if ([IO.Path]::GetFullPath($config.RESEARCH_PROFILE_PATH) -eq $oldProfile -and !(Test-Path -LiteralPath $oldProfile)) {
        if (!(Test-Path -LiteralPath $newProfile)) { throw 'RESEARCH_PROFILE_MISSING' }
        if (!(Test-ResearchProfilePin -Path $newProfile)) { throw 'RESEARCH_PROFILE_PIN_MISMATCH' }
        $config.RESEARCH_PROFILE_PATH = $newProfile
    }
}
$keys = @('RESEARCH_INFERENCE_ENABLED','RESEARCH_SERVICE_TOKEN','RESEARCH_CLIENT_TOKEN','RESEARCH_PROFILE_PATH','RESEARCH_ARTIFACT_RUN','RESEARCH_AI_URL')
foreach ($key in $keys) {
    $value = $config.$key
    if ($value -isnot [string] -or [string]::IsNullOrWhiteSpace($value)) { throw 'RESEARCH_CONFIG_INVALID' }
    [Environment]::SetEnvironmentVariable($key, $value, 'Process')
}
if ($Web -and $Role -ne 'api') { throw 'Web switch is only valid for api role' }
[Environment]::SetEnvironmentVariable('RESEARCH_WEB_ENABLED', $(if ($Web) { '1' } else { '0' }), 'Process')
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
    [Environment]::SetEnvironmentVariable('RESEARCH_WEB_ENABLED', $null, 'Process')
    # Tokens remain in the private config; do not print them.
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $null, 'Process') }
}
exit $resultCode
