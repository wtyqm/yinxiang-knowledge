Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$runtime = Join-Path $HOME '.cache/codex-runtimes/codex-primary-runtime/dependencies'
$python = Join-Path $runtime 'python/python.exe'
$node = Join-Path $runtime 'node/bin/node.exe'
foreach ($file in Get-ChildItem -Path "$repo/src/*.ps1","$repo/scripts/*.ps1") {
    $issues = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$null, [ref]$issues)
    if ($issues) { throw "$file $issues" }
}
foreach ($file in Get-ChildItem -Path "$repo/src/*.js","$repo/src/*.cjs") {
    & $node --check $file.FullName
    if ($LASTEXITCODE) { throw "Node syntax error in $file" }
}
& $python -I -B -X utf8 "$PSScriptRoot/run_tests.py"
if ($LASTEXITCODE) { throw 'Knowledge tests failed' }
