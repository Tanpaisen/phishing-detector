$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'profile-integrity.ps1')
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$profile = Join-Path $repoRoot 'docs/research-serving/research-profile.example.json'
$utf8 = New-Object System.Text.UTF8Encoding($false, $true)
$text = [IO.File]::ReadAllText($profile, $utf8).Replace("`r`n", "`n")
$temp = Join-Path ([IO.Path]::GetTempPath()) ([Guid]::NewGuid().ToString() + '.json')
try {
    foreach ($content in @($text, $text.Replace("`n", "`r`n"), ([string][char]0xFEFF + $text.Replace("`n", "`r`n")))) {
        [IO.File]::WriteAllText($temp, $content, $utf8)
        if (!(Test-ResearchProfilePin -Path $temp)) { throw 'EXPECTED_VALID_PROFILE' }
    }
    foreach ($content in @($text.Replace('0.9772642652329796', '0.5'), $text.Replace('character_lr', 'other_model'))) {
        [IO.File]::WriteAllText($temp, $content, $utf8)
        if (Test-ResearchProfilePin -Path $temp) { throw 'ACCEPTED_CHANGED_PROFILE' }
    }
    Write-Output 'PASS: LF, CRLF, UTF-8 BOM accepted; modified threshold/model rejected.'
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
}
