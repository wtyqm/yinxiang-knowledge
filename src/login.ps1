param([switch]$Stop)
$ErrorActionPreference='Stop'
$dir=Join-Path $HOME '.codex/yinxiang-auto-backup/knowledge'
$state=Join-Path $HOME 'Documents/Codex/.yinxiang-auto-backup/knowledge'
$pyw=Join-Path $HOME '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/pythonw.exe'
$shortcut=Join-Path ([Environment]::GetFolderPath('Startup')) 'Codex-Yinxiang-Knowledge.lnk'
$script=Join-Path $dir 'agent.py'
$argsLine='-I -X utf8 "'+$script+'"'
$ws=New-Object -ComObject WScript.Shell
$entry=$ws.CreateShortcut($shortcut)
if ((Test-Path -LiteralPath $shortcut) -and ($entry.TargetPath -ne $pyw -or $entry.Arguments -ne $argsLine)){throw 'Unrelated startup shortcut'}
$flag=Join-Path $state 'stop-agent'
if ($Stop) {
    [IO.File]::WriteAllText($flag,'stop')
    if (Test-Path -LiteralPath $shortcut) {Remove-Item -LiteralPath $shortcut}
    return
}
if (!(Test-Path -LiteralPath $script) -or !(Test-Path -LiteralPath $pyw)) {throw 'Missing worker'}
if (Test-Path -LiteralPath $flag) {Remove-Item -LiteralPath $flag}
$entry.TargetPath=$pyw
$entry.WorkingDirectory=$dir
$entry.Arguments=$argsLine
$entry.Description='印象笔记知识索引、提炼和同步。每 10 分钟检查本地队列。'
$entry.Save()
if (!(Test-Path -LiteralPath $shortcut)) {throw 'No login entry'}
$job=Start-Process -WindowStyle Hidden -FilePath $pyw -ArgumentList $argsLine -WorkingDirectory $dir -PassThru
$job.Id

