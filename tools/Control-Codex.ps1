#requires -Version 5.1
# One transaction per process. Commands and conversation text travel only over stdin.
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$element=[Windows.Automation.AutomationElement]
$invoke=[Windows.Automation.InvokePattern]::Pattern
$value=[Windows.Automation.ValuePattern]::Pattern
$cache=[Windows.Automation.CacheRequest]::new()
foreach($key in 'Name','ControlType','ClassName','IsOffscreen','IsInvokePatternAvailable'){
    $cache.Add($element::("${key}Property"))
}
function Check-Parent($stage) {
    [Console]::WriteLine($stage)
    if([Console]::ReadLine() -cne 'ok'){throw 'cancelled'}
}
function Read-Window {
    $cache.Push()
    try {
        $script:nodes=$root.FindAll([Windows.Automation.TreeScope]::Descendants,
            [Windows.Automation.Condition]::TrueCondition)
    } finally {$cache.Pop()}
    $script:docs=@()
    $script:links=@()
    $script:anchors=@()
    foreach($node in $nodes){
        $c=$node.Cached
        switch($c.ControlType.ProgrammaticName) {
            'ControlType.Document' {$script:docs+=$node}
            'ControlType.Button' {
                if($c.Name -and $c.ClassName -match '\bsidebar-item\b' -and
                    $node.GetCachedPropertyValue($element::IsInvokePatternAvailableProperty)){$script:links+=$node}
            }
            'ControlType.Text' {
                if($spec.anchors -ccontains $c.Name){$script:anchors+=$node}
            }
        }
    }
    if($docs.Count -ne 1){throw 'document'}
}
function Get-Link($name){
    $matchesFound=@($links | Where-Object {$_.Cached.Name -ceq $name})
    if($matchesFound.Count -gt 1){throw 'ambiguous'}
    if($matchesFound.Count -eq 1){return $matchesFound[0]}
}
function Find-One($kind,$name) {
    $found=@(foreach($node in $nodes){
        if($node.Cached.ControlType.ProgrammaticName -eq "ControlType.$kind" -and
            $node.Cached.Name -ceq $name -and ($minimized -or !$node.Cached.IsOffscreen)){$node}
    })
    if($found.Count -ne 1){throw 'control'}
    return $found[0]
}
function Assert-Target {
    if($docs[0].Current.Name -cne $spec.title){throw 'page'}
    if(!($anchors | Where-Object {$spec.anchors -ccontains $_.Current.Name} | Select-Object -First 1)){throw 'anchor'}
}
function Assert-Card($editor) {
    # A matching question in the transcript alone is insufficient.
    $walker=[Windows.Automation.TreeWalker]::ControlViewWalker
    $parent=$editor
    $cond=[Windows.Automation.PropertyCondition]::new($element::NameProperty,[string]$spec.question)
    for($i=0;$i -lt 9;$i++){
        $parent=$walker.GetParent($parent)
        if(!$parent -or $parent.Current.ControlType -eq [Windows.Automation.ControlType]::Document){break}
        $scope=[Windows.Automation.TreeScope]::Descendants
        $editors=$parent.FindAll($scope,[Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty,[Windows.Automation.ControlType]::Edit))
        if($editors.Count -gt 1){break}
        $q=$parent.FindFirst($scope,$cond)
        if($q -and $q.Current.ControlType -eq [Windows.Automation.ControlType]::Text){return}
    }
    throw 'question'
}
function Click-Button($button,$name) {
    if(!$button.Current.IsEnabled -or $button.Current.Name -cne $name){throw 'disabled'}
    $button.GetCurrentPattern($invoke).Invoke()
}
$switched=$false
$putBack=$false
$result='failed'
try {
    $spec=[Console]::ReadLine() | ConvertFrom-Json
    $windows=@(Get-Process ChatGPT | Where-Object {$_.MainWindowHandle -ne 0})
    if($windows.Count -ne 1){throw 'window'}
    $root=$element::FromHandle($windows[0].MainWindowHandle)
    $win=$root.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern)
    $minimized=$win.Current.WindowVisualState -eq 'Minimized'
    if($minimized){
        Check-Parent 'navigate'
        $win.SetWindowVisualState('Normal')
        $putBack=$true
        Start-Sleep -Milliseconds 700
        $minimized=$win.Current.WindowVisualState -eq 'Minimized'
        if($minimized){throw 'minimized'}
        [Console]::WriteLine('unminimized')
    }
    Read-Window
    $before=$docs[0].Current.Name
    [Console]::WriteLine("state "+$win.Current.WindowVisualState)
    $target=Get-Link $spec.title
    if($before -cne $spec.title){
        Check-Parent 'navigate'
        if($docs[0].Current.Name -cne $before){throw 'page'}
        if($target){ Click-Button $target $spec.title }
        elseif($spec.question){ Click-Button (Find-One Button '等待输入') '等待输入' }
        else{throw 'missing'}
        $switched=$true
        for($attempt=0; $attempt -lt 6; $attempt++){
            Start-Sleep -Milliseconds 600
            Read-Window
            if($docs[0].Current.Name -ceq $spec.title -and $anchors.Count){break}
        }
    }
    Assert-Target
    if($spec.question){
        $editor=Find-One Edit '或自行撰写回复'
        Assert-Card $editor
        $pattern=$editor.GetCurrentPattern($value)
        if($pattern.Current.IsReadOnly){throw 'draft'}
        Check-Parent 'write'
        Assert-Target
        if($pattern.Current.Value.Trim() -and !($spec.resume -and $pattern.Current.Value.Trim() -ceq $spec.answer)){throw 'draft'}
        if(!$pattern.Current.Value.Trim()){ $pattern.SetValue($spec.answer); [Console]::WriteLine("typed") }
        for($attempt=0; $attempt -lt 8; $attempt++){
            Start-Sleep -Milliseconds 400
            if($pattern.Current.Value.Trim() -ceq $spec.answer){break}
        }
        Read-Window
        Assert-Target
        $editor=Find-One Edit '或自行撰写回复'
        Assert-Card $editor
        $button=Find-One Button '发送'
        $label='发送'
        $pattern=$editor.GetCurrentPattern($value)
        if($pattern.Current.Value.Trim() -cne $spec.answer){throw 'content'}
    } else {
        $button=Find-One Button '停止'
        $label='停止'
    }
    if(!$button.Current.IsEnabled){throw 'disabled'}
    Check-Parent 'commit'
    Assert-Target
    if($spec.question -and $pattern.Current.Value.Trim() -cne $spec.answer){throw 'content'}
    Click-Button $button $label
    $result='invoked'
    if($spec.question){
        Start-Sleep -Milliseconds 800
    } else {
        [Console]::WriteLine('invoked')
        [Console]::WriteLine('verify-stop')
        if([Console]::ReadLine() -ceq 'ok'){
            Read-Window
            Assert-Target
            $button=Find-One Button '停止'
            Check-Parent 'retry-stop'
            Assert-Target
            Click-Button $button '停止'
            $result='retried'
            Start-Sleep -Milliseconds 1200
        }else{$result='checked'}
    }
} catch {
    $reason=$_.Exception.Message
    if($reason -notmatch '^[a-z]+$'){$reason=$_.Exception.GetType().Name}
    $result="skip "+$reason
} finally {
    if($switched){
        try {
            Start-Sleep -Milliseconds 350
            Read-Window
            if($docs[0].Current.Name -ceq $spec.title){
                $back=Get-Link $before
                Check-Parent 'restore'
                if($docs[0].Current.Name -cne $spec.title){throw 'page'}
                if($back){Click-Button $back $before}
                else{Click-Button (Find-One Button '返回') '返回'}
                for($attempt=0; $attempt -lt 5; $attempt++){
                    Start-Sleep -Milliseconds 450
                    Read-Window
                    if($docs[0].Current.Name -ceq $before){break}
                }
                if($docs[0].Current.Name -cne $before){throw 'restore'}
                [Console]::WriteLine('restored')
            }
        }catch{[Console]::WriteLine('restore-failed')}
    }
    if($putBack){
        try{
            Check-Parent 'restore'
            $win.SetWindowVisualState('Minimized')
            [Console]::WriteLine('minimized')
        }catch{[Console]::WriteLine('restore-failed')}
    }
    [Console]::WriteLine($result)
}
