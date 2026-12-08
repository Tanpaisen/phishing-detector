param([Parameter(Mandatory=$true)][string]$ConfigPath)
$ErrorActionPreference = 'Stop'
$config = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ([string]::IsNullOrWhiteSpace($config.RESEARCH_CLIENT_TOKEN)) { throw 'RESEARCH_CONFIG_INVALID' }
$headers = @{ 'X-Research-Token' = $config.RESEARCH_CLIENT_TOKEN }
Invoke-RestMethod -Uri 'http://127.0.0.1:3001/api/v1/research/ready' -Headers $headers -TimeoutSec 15 | ConvertTo-Json -Depth 8
$body = @{ url = 'https://example.com/' } | ConvertTo-Json -Compress
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:3001/api/v1/research/url/predict' -Headers $headers `
    -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 15 |
    ConvertTo-Json -Depth 8
