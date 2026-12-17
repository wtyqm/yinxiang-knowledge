# Called in the existing Hook process. Nothing here is required by the backup.
function Invoke-YxKnowledgePrompt($Sid,$Tid,$Cwd,$Prompt,$Binding,$Transcript="",$Closing=$false,$Choices=@()) {
    # Hidden Windows hook processes can default to CP936. Codex reads the
    # outer hook JSON as UTF-8, independently of the Python child's encoding.
    if ([Console]::IsOutputRedirected -and [Console]::OutputEncoding.CodePage -ne 65001) {
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    }
    if ($env:YX_KNOWLEDGE_WORKER) { return }
    $proc = $null
    try {
        $operation=if ($Closing) {'session-close'} else {'hook'}
        $info = [Diagnostics.ProcessStartInfo]::new()
        $info.FileName = Join-Path $HOME '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
        foreach ($arg in @('-I','-S','-X','utf8','-c','import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("kb",run_name="__main__")',$PSScriptRoot,$operation)) { $info.ArgumentList.Add($arg) }
        $info.UseShellExecute = $false
        $info.RedirectStandardInput = $info.RedirectStandardOutput = $info.RedirectStandardError = $true
        $info.CreateNoWindow = $true
        $info.StandardInputEncoding = $info.StandardOutputEncoding = [Text.UTF8Encoding]::new($false)
        $info.Environment['CODEX_YINXIANG_BACKUP_HOME']=$script:Root
        $info.Environment['YX_HOOK_START_MS']=[string][DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        $proc = [Diagnostics.Process]::Start($info)
        $result=$proc.StandardOutput.ReadToEndAsync()
        $errorsRead=$proc.StandardError.ReadToEndAsync()
        if ($Prompt.Length -gt 5000) {$Prompt=' ' + ('x'*3001)}
        $proc.StandardInput.WriteLine((@{bridge=$true;transcript=$Transcript;choices=$Choices;sid=$Sid;tid=$Tid;cwd=$Cwd;prompt=$Prompt;bound=[string]$Binding.project_name}|ConvertTo-Json -Compress))
        $proc.StandardInput.Close()
        if ($proc.WaitForExit(1350) -and $proc.ExitCode -eq 0) {
            $text=$result.GetAwaiter().GetResult().Trim()
            if ($text -match '^YX-ACK ([a-f0-9]{32})\r?\n' -and $Sid -match '^[a-f0-9-]{36}$' -and $Tid -match '^[a-f0-9-]{36}$') {
                $batch=$text.Substring(7,32)
                $text=$text.Substring($text.IndexOf([char]10)+1)
                $box=Join-Path $script:Root 'knowledge/session-receipts'
                [void][IO.Directory]::CreateDirectory($box)
                [IO.File]::WriteAllText((Join-Path $box "$($Sid)_$Tid.ack"),$batch)
            }
            return $text
        }
        if ($Closing) {return}
        if (Get-Command Write-YxObservation -ErrorAction SilentlyContinue) {
            $state=if ($proc.HasExited) {'检索异常'} else {'超时'}
            $progress='start'
            if (!$proc.HasExited) {try {$proc.Kill()} catch {}}
            if ($errorsRead.Wait(80)) {
                $marks=[regex]::Matches($errorsRead.Result,'(?m)^YXSTEP ([a-z]{2,15}) (\d{1,6})\r?$')
                if ($marks.Count) {$progress=$marks[-1].Groups[1].Value+' '+$marks[-1].Groups[2].Value}
            }
            Write-YxObservation $Sid $Tid '入口' $state $progress 0 $Cwd
            $diag=Join-Path $script:Root 'knowledge/diagnostics/options.json'
            $enabled=$true
            if ([IO.File]::Exists($diag)) {
                $settings=Get-Content -Raw -LiteralPath $diag | ConvertFrom-Json -AsHashtable
                foreach ($key in @('enabled','display','collect')) {if($settings.ContainsKey($key) -and !$settings[$key]){$enabled=$false}}
            }
            if ($enabled) {return "本轮知识库入口$state，未确认交付，请按需核对当前依据。"}
        }
    } catch {
        if ($Closing) {return}
        try {Write-YxObservation $Sid $Tid '入口' '入口异常' '' 0 $Cwd} catch {}
    } finally {
        if ($proc) {if (!$proc.HasExited) {$proc.Kill()};$proc.Dispose()}
    }
}
function Close-YxKnowledgeSession($Sid,$Tid,$Cwd,$Answer) {
    $choices=@()
    if ($Answer -match '(?s):::question_for_user\{[^}]*\}(.*?)\r?\n:::') {
        $choices=@([regex]::Matches($Matches[1],'(?m)^\d+\.\s+\*\*([^\r\n*]{1,90})\*\*') | ForEach-Object { $_.Groups[1].Value })
    }
    $null=Invoke-YxKnowledgePrompt $Sid $Tid $Cwd '' @{project_name=''} '' $true $choices
}
function Import-YxKnowledgeDraft($Sid,$Tid,$Cwd) {
    return # L3 paused
    if (!$Cwd -or $Sid -notmatch '^[a-f0-9-]{36}$' -or $Tid -notmatch '^[a-f0-9-]{36}$') {return}
    try {
        foreach ($offset in 0,-1) {
            $dir=Join-Path $Cwd ('.codex_tmp/'+(Get-Date).AddDays($offset).ToString('yyyyMMdd')+'-yx-drafts/'+$Sid)
            $path=Join-Path $dir "$Tid.json"
            if (![IO.File]::Exists($path)) {continue}
            $item=Get-Item -LiteralPath $path
            if ($item.Length -gt 32000 -or $item.LinkType) {return}
            $n=$item.Directory
            for ($i=0;$i -lt 3;$i++) {if ($n.LinkType) {return};$n=$n.Parent}
            $inbox=Join-Path $script:Root 'knowledge/inbox'
            [void][IO.Directory]::CreateDirectory($inbox)
            $target=Join-Path $inbox "$($Sid)_$Tid.json"
            [IO.File]::Copy($path,"$target.tmp",$true)
            [IO.File]::Move("$target.tmp",$target,$true)
            return
        }
    } catch {}
}
