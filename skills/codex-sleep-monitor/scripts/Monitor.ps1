#requires -Version 7.0
[CmdletBinding()]
param([ValidateSet('status','start','stop','open','tray')][string]$Action='status')
$ErrorActionPreference='Stop'
$exe=Join-Path $env:LOCALAPPDATA 'Programs/CodexSleepMonitor/CodexSleepMonitor.exe'
$folder=Join-Path $env:LOCALAPPDATA 'CodexSleepMonitor'

function Read-MonitorSnapshot {
    $running=@(Get-Process -Name CodexSleepMonitor -ErrorAction SilentlyContinue |
        Where-Object { $_.SessionId -eq [Diagnostics.Process]::GetCurrentProcess().SessionId -and $_.Path -eq $exe } |
        Sort-Object StartTime)
    $state=if($running.Count){'unknown'}else{'closed'}
    $last=$null
    $minutes=20
    $reply=0
    $autoStop=$true
    $log=Join-Path $folder '监控日志.txt'
    if(Test-Path -LiteralPath $log){
        foreach($line in Get-Content -LiteralPath $log -Encoding utf8 -Tail 500){
            if($line -match '^(?<at>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?<event>开启监控|监控结束)$'){
                if($running.Count -and [datetime]::ParseExact($Matches.at,'yyyy-MM-dd HH:mm:ss',$null) -ge $running[0].StartTime.AddSeconds(-1)){
                    $state=if($Matches.event -eq '开启监控'){'running'}else{'stopped'}
                }
                if($Matches.event -eq '开启监控'){$last=$null}
            }elseif($line -match '^(.{19}) 第 (\d+) 次，待处理 (\d+) 个 .*输入空闲 (\d+) 秒$'){
                $last=[ordered]@{at=$Matches[1];count=[int]$Matches[2];pending=[int]$Matches[3];idleSeconds=[int]$Matches[4]}
            }
        }
    }
    $path=Join-Path $folder 'interval.txt'
    if(Test-Path -LiteralPath $path){
        $n=0
        if([int]::TryParse((Get-Content $path -Raw),[ref]$n)){$minutes=[Math]::Clamp($n,1,1440)}
    }
    $path=Join-Path $folder 'policy.json'
    if(Test-Path -LiteralPath $path){
        try{
            $policy=Get-Content $path -Raw | ConvertFrom-Json
            if($policy.Count -eq 2 -and $policy[0] -in 0,1,2 -and $policy[1] -is [bool]){
                $reply=[int]$policy[0]
                $autoStop=$policy[1]
            }
        }catch{$reply=0;$autoStop=$true}
    }
    [pscustomobject]@{
        installed=Test-Path -LiteralPath $exe -PathType Leaf
        state=$state
        intervalMinutes=$minutes
        reply=@('暂缓，后续处理','你自己看着办','不自动回复')[$reply]
        stopOnError=$autoStop
        lastCheck=$last
    }
}

$result=Read-MonitorSnapshot
if($Action -ne 'status'){
    if(!$result.installed){throw "未找到安装版 $exe"}
    $skip=($Action -eq 'stop' -and $result.state -in 'stopped','closed') -or
          ($Action -eq 'start' -and $result.state -eq 'running') -or
          ($Action -eq 'tray' -and $result.state -ne 'closed')
    if(!$skip){
        $params=@{FilePath=$exe;WorkingDirectory=Split-Path $exe;WindowStyle='Hidden'}
        if($Action -ne 'open'){$params.ArgumentList=$Action.ToLowerInvariant()}
        else{$params.WindowStyle='Normal'}
        Start-Process @params
        $until=[datetime]::UtcNow.AddSeconds(12)
        do{
            Start-Sleep -Milliseconds 500
            $result=Read-MonitorSnapshot
            if($Action -eq 'start' -and $result.state -eq 'running'){break}
            if($Action -eq 'stop' -and $result.state -in 'closed','stopped'){break}
            if($Action -in 'open','tray' -and $result.state -ne 'closed'){break}
        }while([datetime]::UtcNow -lt $until)
    }
}
$result | ConvertTo-Json -Depth 3
