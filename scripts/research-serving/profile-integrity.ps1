# Only the text profile accepts BOM and CRLF/LF differences. Binary artifact pins stay unchanged.
function Test-ResearchProfilePin {
    param([Parameter(Mandatory=$true)][string]$Path)
    $expected = '20bb6b9721d178ecb46584204ece071a0496e7a6d3907f35846db0e18164821e'
    $utf8 = New-Object System.Text.UTF8Encoding($false, $true)
    $text = [IO.File]::ReadAllText($Path, $utf8)
    $bytes = $utf8.GetBytes($text.Replace("`r`n", "`n"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $actual = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant()
        return $actual -ceq $expected
    } finally {
        $sha.Dispose()
    }
}
