# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
#
# ps-ast.ps1: the approval gate's PowerShell parser helper. It reads one PowerShell command from standard input
# (UTF-8 bytes), parses it with the engine's own language parser and prints the syntax tree as one line of
# ASCII JSON on standard output. It never evaluates the command: the text is passed only to
# [System.Management.Automation.Language.Parser]::ParseInput, which builds a tree and runs nothing.
#
# Owner: the implement-from-spec plugin; this file lives in the plugin's core/gate/ directory. The gate
# (core/gate/ps_analysis.py, parse) runs it with a PowerShell engine found at a fixed install location, never on
# PATH, as `<engine> -NoProfile -NonInteractive -NoLogo -ExecutionPolicy Bypass -File ps-ast.ps1`, with a time
# and an output limit; the command text travels on standard input, never on the command line. Works in Windows
# PowerShell 5.1 and PowerShell 7.
#
# Output: {"format":1,"edition":"Core","version":"7.5.4","errors":[{"id":...,"message":...,"start":N}],
#          "ast":NODE}
# NODE: {"type":"<Ast class name>","start":N,"end":N,<property>:VALUE,...} for every public property of the node
# except Parent and Extent; VALUE is a NODE, a list, a scalar (string, number, boolean; an enum as its name),
# {"clr":"VariablePath","UserPath":...,"DriveName":...,"IsDriveQualified":...}, {"clr":"TypeName","FullName":...},
# {"clr":"Tuple","Item1":...,"Item2":...}, or {"clr":"<type>"} for any other object (the analysis refuses what it
# does not know). Null values and empty lists are left out, so the two editions' trees differ only where their
# grammars do. Every non-ASCII character is written as \uXXXX, so the console's code page cannot change the bytes.
# More than MaxNodes nodes or nesting deeper than MaxDepth (inside PowerShell's call-depth limit of 1000 frames) stops with {"format":1,"error":"too large"}.

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$MaxNodes = 20000
$MaxDepth = 150
$script:nodes = 0

function Write-JsonString([System.Text.StringBuilder]$sb, [string]$text) {
    [void]$sb.Append('"')
    foreach ($ch in $text.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '"') { [void]$sb.Append('\"') }
        elseif ($ch -eq '\') { [void]$sb.Append('\\') }
        elseif ($code -lt 32 -or $code -gt 126) { [void]$sb.Append(('\u{0:x4}' -f $code)) }
        else { [void]$sb.Append($ch) }
    }
    [void]$sb.Append('"')
}

function Write-Value([System.Text.StringBuilder]$sb, $value, [int]$depth) {
    if ($depth -gt $MaxDepth) { throw 'too large' }
    if ($null -eq $value) { [void]$sb.Append('null'); return }
    if ($value -is [System.Management.Automation.Language.Ast]) { Write-Node $sb $value ($depth + 1); return }
    if ($value -is [string] -or $value -is [char]) { Write-JsonString $sb ([string]$value); return }
    if ($value -is [bool]) { [void]$sb.Append($(if ($value) { 'true' } else { 'false' })); return }
    if ($value -is [enum]) { Write-JsonString $sb $value.ToString(); return }
    if ($value -is [int] -or $value -is [long] -or $value -is [int16] -or $value -is [byte] -or
        $value -is [uint32] -or $value -is [uint64] -or $value -is [decimal] -or $value -is [double] -or
        $value -is [single] -or $value -is [System.Numerics.BigInteger]) {
        Write-JsonString $sb ([System.Convert]::ToString($value, [System.Globalization.CultureInfo]::InvariantCulture))
        return
    }
    if ($value -is [System.Management.Automation.VariablePath]) {
        [void]$sb.Append('{"clr":"VariablePath","UserPath":')
        Write-JsonString $sb $value.UserPath
        [void]$sb.Append(',"DriveName":')
        if ($null -eq $value.DriveName) { [void]$sb.Append('null') } else { Write-JsonString $sb $value.DriveName }
        [void]$sb.Append(',"IsDriveQualified":')
        [void]$sb.Append($(if ($value.IsDriveQualified) { 'true' } else { 'false' }))
        [void]$sb.Append('}')
        return
    }
    if ($value -is [System.Management.Automation.Language.ITypeName]) {
        [void]$sb.Append('{"clr":"TypeName","FullName":')
        Write-JsonString $sb $value.FullName
        [void]$sb.Append('}')
        return
    }
    if ($value -is [System.Type]) { [void]$sb.Append('{"clr":"Type"}'); return }
    $typeName = $value.GetType().Name
    if ($typeName -like 'Tuple`*') {
        [void]$sb.Append('{"clr":"Tuple","Item1":')
        Write-Value $sb $value.Item1 ($depth + 1)
        [void]$sb.Append(',"Item2":')
        Write-Value $sb $value.Item2 ($depth + 1)
        [void]$sb.Append('}')
        return
    }
    if ($value -is [System.Collections.IEnumerable]) {
        [void]$sb.Append('[')
        $first = $true
        foreach ($item in $value) {
            if (-not $first) { [void]$sb.Append(',') }
            $first = $false
            Write-Value $sb $item ($depth + 1)
        }
        [void]$sb.Append(']')
        return
    }
    [void]$sb.Append('{"clr":')
    Write-JsonString $sb $value.GetType().FullName
    [void]$sb.Append('}')
}

function Test-Empty($value) {
    if ($null -eq $value) { return $true }
    if ($value -is [string]) { return $false }
    if ($value -is [System.Collections.ICollection]) { return $value.Count -eq 0 }
    return $false
}

function Write-Node([System.Text.StringBuilder]$sb, [System.Management.Automation.Language.Ast]$node, [int]$depth) {
    $script:nodes++
    if ($script:nodes -gt $MaxNodes -or $depth -gt $MaxDepth) { throw 'too large' }
    [void]$sb.Append('{"type":')
    Write-JsonString $sb $node.GetType().Name
    [void]$sb.Append(',"start":' + $node.Extent.StartOffset + ',"end":' + $node.Extent.EndOffset)
    $properties = $node.GetType().GetProperties([System.Reflection.BindingFlags]'Public, Instance') |
        Sort-Object -Property Name
    foreach ($property in $properties) {
        if ($property.Name -eq 'Parent' -or $property.Name -eq 'Extent' -or $property.Name -eq 'ErrorPosition' -or
            $property.GetIndexParameters().Length -gt 0) { continue }
        $value = $property.GetValue($node, $null)
        if (Test-Empty $value) { continue }
        [void]$sb.Append(',')
        Write-JsonString $sb $property.Name
        [void]$sb.Append(':')
        Write-Value $sb $value $depth
    }
    [void]$sb.Append('}')
}

$stdout = [System.Console]::OpenStandardOutput()
try {
    $stdin = [System.Console]::OpenStandardInput()
    $buffer = New-Object System.IO.MemoryStream
    $stdin.CopyTo($buffer)
    $text = (New-Object System.Text.UTF8Encoding($false, $true)).GetString($buffer.ToArray())
    $tokens = $null
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($text, [ref]$tokens, [ref]$errors)
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('{"format":1,"edition":')
    Write-JsonString $sb ([string]$PSVersionTable.PSEdition)
    [void]$sb.Append(',"version":')
    Write-JsonString $sb ([string]$PSVersionTable.PSVersion)
    [void]$sb.Append(',"errors":[')
    $first = $true
    foreach ($e in $errors) {
        if (-not $first) { [void]$sb.Append(',') }
        $first = $false
        [void]$sb.Append('{"id":')
        Write-JsonString $sb ([string]$e.ErrorId)
        [void]$sb.Append(',"message":')
        Write-JsonString $sb ([string]$e.Message)
        [void]$sb.Append(',"start":' + $e.Extent.StartOffset + '}')
    }
    [void]$sb.Append('],"ast":')
    Write-Node $sb $ast 0
    [void]$sb.Append("}`n")
    $out = $sb.ToString()
} catch {
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('{"format":1,"error":')
    Write-JsonString $sb ([string]$_.Exception.Message)
    [void]$sb.Append("}`n")
    $out = $sb.ToString()
}
$bytes = [System.Text.Encoding]::ASCII.GetBytes($out)
$stdout.Write($bytes, 0, $bytes.Length)
$stdout.Flush()
