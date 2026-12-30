#requires -Version 7.0
<#
  PowerShell 7 / Windows. Inspect 只读，不打印聊天内容。
  其他操作只用于测试页 “UIA-XXXX 临时控件验证”，XXXX 是四位大写十六进制数。
  在独立 pwsh 进程中调用。不得把侧栏标题当作会话 ID。
#>
[CmdletBinding()]
param(
    [ValidateSet('Inspect','OpenTest','ReplyTest','StopTest')]
    [string]$Action='Inspect',
    [ValidatePattern('^UIA-[A-F0-9]{4}$')]
    [string]$Tag,
    [ValidateSet('你自己看着办','暂缓这个问题，等后续处理。请继续其他不依赖此问题的工作。')]
    [string]$Answer='你自己看着办'
)
$ErrorActionPreference='Stop'
if ($Action -ne 'Inspect' -and $Tag -cnotmatch '^UIA-[A-F0-9]{4}$') {
    throw '实测操作需要专用测试标记'
}
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$element=[Windows.Automation.AutomationElement]
$invoke=[Windows.Automation.InvokePattern]::Pattern
$value=[Windows.Automation.ValuePattern]::Pattern
$windows=@(Get-Process ChatGPT | Where-Object { $_.MainWindowHandle -ne 0 })
if ($windows.Count -ne 1) { throw '未找到唯一的 ChatGPT 主窗口' }
$root=$element::FromHandle($windows[0].MainWindowHandle)
$cache=[Windows.Automation.CacheRequest]::new()
foreach ($key in 'Name','ControlType','ClassName','IsOffscreen','IsInvokePatternAvailable','IsValuePatternAvailable') {
    $cache.Add($element::("${key}Property"))
}
$title="$Tag 临时控件验证"
$question="$Tag 测试颜色？"

function Read-Controls {
    $cache.Push()
    try {
        $script:nodes=$root.FindAll([Windows.Automation.TreeScope]::Descendants,
            [Windows.Automation.Condition]::TrueCondition)
    } finally { $cache.Pop() }
    $script:documents=@($nodes | Where-Object { $_.Cached.ControlType -eq [Windows.Automation.ControlType]::Document })
    $script:links=@($nodes | Where-Object {
        $_.Cached.ControlType -eq [Windows.Automation.ControlType]::Button -and
        $_.Cached.ClassName -match '\bsidebar-item\b' -and $_.Cached.Name -and
        $_.GetCachedPropertyValue($element::IsInvokePatternAvailableProperty)
    })
}

function Find-Controls([string]$Kind,[string]$Name) {
    $nodes | Where-Object {
        $_.Cached.ControlType.ProgrammaticName -eq "ControlType.$Kind" -and
        $_.Cached.Name -ceq $Name -and !$_.Cached.IsOffscreen
    }
}

function Assert-TestPage {
    if ($documents.Count -ne 1 -or $documents[0].Current.Name -cne $title) {
        throw '当前页面不匹配，取消操作'
    }
    if (@(Find-Controls Text $question).Count -lt 1) {
        throw '页面缺少可见的测试问题，取消操作'
    }
}

function Get-TestControl([string]$Kind,[string]$Name) {
    Assert-TestPage
    $found=@(Find-Controls $Kind $Name)
    if ($found.Count -ne 1 -or !$found[0].Current.IsEnabled -or $found[0].Current.IsOffscreen) {
        throw "目标控件不唯一、不可用或不可见：$Name"
    }
    return $found[0]
}

Read-Controls
switch ($Action) {
    Inspect {
        $edits=@(Find-Controls Edit '或自行撰写回复')
        $state=$root.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Current.WindowVisualState
        [pscustomobject]@{
            WindowState=$state.ToString()
            Documents=$documents.Count
            NamedSidebarButtons=$links.Count
            WaitingInputButtons=@(Find-Controls Button '等待输入').Count
            QuestionInputs=$edits.Count
            WritableQuestionInput=($edits.Count -eq 1 -and
                $edits[0].GetCachedPropertyValue($element::IsValuePatternAvailableProperty) -and
                !$edits[0].GetCurrentPattern($value).Current.IsReadOnly)
            StopButtons=@(Find-Controls Button '停止' | Where-Object {
                $_.GetCachedPropertyValue($element::IsInvokePatternAvailableProperty)
            }).Count
        } | ConvertTo-Json
    }
    OpenTest {
        $matching=@($links | Where-Object { $_.Cached.Name -ceq $title })
        if ($matching.Count -ne 1 -or $matching[0].Current.Name -cne $title) {
            throw '未找到唯一测试行，请先展开测试聊天所在分组'
        }
        $matching[0].GetCurrentPattern($invoke).Invoke()
        Start-Sleep -Milliseconds 700
        Read-Controls
        Assert-TestPage
        '已核对测试页面'
    }
    ReplyTest {
        $editor=Get-TestControl Edit '或自行撰写回复'
        $pattern=$editor.GetCurrentPattern($value)
        if ($pattern.Current.IsReadOnly -or $pattern.Current.Value.Trim()) { throw '不可覆盖已有输入' }
        Assert-TestPage
        $pattern.SetValue($Answer)
        Start-Sleep -Milliseconds 500
        Read-Controls
        $editor=Get-TestControl Edit '或自行撰写回复'
        if ($editor.GetCurrentPattern($value).Current.Value.Trim() -cne $Answer) {
            throw '回读内容不同，未发送'
        }
        $send=Get-TestControl Button '发送'
        Assert-TestPage
        $send.GetCurrentPattern($invoke).Invoke()
        '已调用发送，请独立核对结构化回答事件'
    }
    StopTest {
        $stop=Get-TestControl Button '停止'
        Assert-TestPage
        $stop.GetCurrentPattern($invoke).Invoke()
        '已调用停止，请独立核对目标轮次状态'
    }
}
