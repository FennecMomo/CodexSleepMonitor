#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateSet('status','start','check','config','stop','exit','open','tray')]
    [string]$Action='status',
    [ValidateSet('hibernate','shutdown')][string]$PowerAction,
    [ValidateSet('true','false')][string]$Antigravity,
    [ValidateRange(1,1440)][int]$Interval,
    [ValidateSet('auto','defer','off')][string]$Reply,
    [ValidateSet('true','false')][string]$StopOnError
)
$ErrorActionPreference='Stop'
$exe=Join-Path $env:LOCALAPPDATA 'Programs/CodexSleepMonitor/CodexSleepMonitor.exe'
$marker=Join-Path $PSScriptRoot '../.managed.json'
if(Test-Path -LiteralPath $marker){
    $saved=(Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json).exe
    if($saved -and (Split-Path $saved -Leaf) -eq 'CodexSleepMonitor.exe' -and (Test-Path -LiteralPath $saved -PathType Leaf)){$exe=$saved}
}
if(!(Test-Path -LiteralPath $exe) -or [version](Get-Item -LiteralPath $exe).VersionInfo.FileVersion -lt [version]'1.1.0.0'){
    throw '请先启动 CodexSleepMonitor.exe 1.1.0.0 或更新版本。'
}
$cmd=@($Action.ToLowerInvariant())
if($PowerAction){$cmd+=@('--action',$PowerAction.ToLowerInvariant())}
if($Antigravity){$cmd+=@('--antigravity',$Antigravity.ToLowerInvariant())}
if($Interval){$cmd+=@('--interval',"$Interval")}
if($Reply){$cmd+=@('--reply',$Reply.ToLowerInvariant())}
if($StopOnError){$cmd+=@('--stop-on-error',$StopOnError.ToLowerInvariant())}
if($Action -in 'open','tray'){
    if($cmd.Count -gt 1){throw '打开窗口和托盘命令不接受配置参数'}
    $style=if($Action -eq 'open'){'Normal'}else{'Hidden'}
    Start-Process -FilePath $exe -ArgumentList $cmd -WindowStyle $style
    return
}
$result=Join-Path ([IO.Path]::GetTempPath()) ("codex-sleep-"+[guid]::NewGuid().ToString('N')+'.json')
try{
    $cmd+=@('--json','--output',('"' + $result + '"'))
    $proc=Start-Process -FilePath $exe -ArgumentList $cmd -WindowStyle Hidden -PassThru
    if(!$proc.WaitForExit(50000)){throw '命令超时，请检查监控状态'}
    $text=Get-Content -LiteralPath $result -Raw -Encoding utf8
    $data=$text|ConvertFrom-Json
    if(!$data.ok){throw $data.error}
    $text
}finally{
    Remove-Item -LiteralPath $result -ErrorAction SilentlyContinue
}
