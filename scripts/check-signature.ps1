# Is this file validly code-signed by this publisher? (D3: Ollama's installer changes with every release, so it is
# checked by its Authenticode signature instead of a pinned checksum.) Exit 0 when the signature is valid and the
# signer's name (CN) and organisation (O) are exactly the publisher; exit 1 otherwise, saying why.
#
#   .\check-signature.ps1 -Path OllamaSetup.exe -Publisher 'Ollama Inc.'
param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Publisher)
$ErrorActionPreference = 'Stop'
$signature = Get-AuthenticodeSignature -LiteralPath $Path
if ($signature.Status -ne 'Valid') {
    Write-Output "Not validly signed ($($signature.Status)): $Path"
    exit 1
}
# The subject decoded by Windows one attribute per line, values unquoted: a comma or "O=" inside a value stays part
# of that value instead of looking like another attribute (splitting the one-line form on commas could be fooled).
$flags = [Security.Cryptography.X509Certificates.X500DistinguishedNameFlags]
$lines = $signature.SignerCertificate.SubjectName.Decode($flags::UseNewLines -bor $flags::DoNotUsePlusSign -bor
    $flags::DoNotUseQuotes) -split "`r?`n"
$names = @($lines | Where-Object { $_ -like 'CN=*' } | ForEach-Object { $_.Substring(3) })
$organisations = @($lines | Where-Object { $_ -like 'O=*' } | ForEach-Object { $_.Substring(2) })
if ($names.Count -ne 1 -or $organisations.Count -ne 1 -or $names[0] -cne $Publisher -or $organisations[0] -cne $Publisher) {
    Write-Output "Signed by someone else ($($names -join ' + ') / $($organisations -join ' + ')), not $Publisher."
    exit 1
}
Write-Output "Signed by $Publisher (valid)."
exit 0
