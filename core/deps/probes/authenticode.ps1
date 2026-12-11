# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
#
# authenticode.ps1: prints the Authenticode signature of one file, for an install step that checks it before
# running a vendor's installer (core/deps/dependencies.json, the AWS CLI on Windows). Read-only: it opens the file,
# changes nothing and needs no administrator rights.
#
# Usage (setup runs it with the file's path as the only argument):
#   powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File authenticode.ps1 <file>
# Output, one field per line: "Status: <Valid|NotSigned|HashMismatch|...>", "Subject: <signer subject>",
# "Issuer: <signer issuer>". The step's expect patterns decide what is accepted; the exit code is 0 only for Valid.
# -ExecutionPolicy Bypass applies to this one process, never to the machine or the user.
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string] $Path
)
$ErrorActionPreference = 'Stop'
$signature = Get-AuthenticodeSignature -LiteralPath $Path
"Status: $($signature.Status)"
if ($null -ne $signature.SignerCertificate) {
    "Subject: $($signature.SignerCertificate.Subject)"
    "Issuer: $($signature.SignerCertificate.Issuer)"
}
if ($signature.Status -ne 'Valid') { exit 1 }
exit 0
