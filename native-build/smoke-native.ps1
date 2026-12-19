# Actual patched Telegram Windows EXE on a private loopback backend. No stock client is started.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [string]$ProjectRoot = (Join-Path $PSScriptRoot '..\..'),
    [string]$Python = 'python',
    [string]$Proof = 'smoke-native.json',
    [int]$Port = 8765,
    [int]$TimeoutSeconds = 30,
    [switch]$MustBlockExternalEgress
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$proofPath = [IO.Path]::GetFullPath($Proof)
$work = Join-Path ([IO.Path]::GetTempPath()) ('gift-lab-native-smoke-' + [Guid]::NewGuid().ToString('N'))
$pythonServer = $app = $rule = $null
$sentinel = $null
$checks = [Collections.Generic.List[string]]::new()
$report = [ordered]@{
    status='failed'; checks=$checks; sha256=$null; expected_endpoint="http://127.0.0.1:$Port";
    native_ui=$false; network_guard='not_applied'; failure=$null
}
$startedAt=Get-Date

function Check([bool]$Test,[string]$Message) {
    if (!$Test) { throw $Message }
    [void]$checks.Add($Message)
}
function Wait-Until([scriptblock]$Probe,[string]$Name,[int]$Seconds = $TimeoutSeconds) {
    $stop = (Get-Date).AddSeconds($Seconds)
    do {
        $value = & $Probe
        if ($null -ne $value -and $value -ne $false) { return $value }
        Start-Sleep -Milliseconds 160
    } while ((Get-Date) -lt $stop)
    throw ('Timed out: ' + $Name)
}
function Get-GiftApi([string]$Route,[hashtable]$Body=$null,[string]$Token='') {
    $h=@{}
    if ($Token) { $h.Authorization='Bearer ' + $Token }
    $params=@{
        Uri = "$($report.expected_endpoint)/api/$Route"; Headers=$h; TimeoutSec=4;
        ErrorAction='Stop'; UseBasicParsing=$true
    }
    if ($null -ne $Body) {
        $params.Method='Post'; $params.ContentType='application/json';
        $params.Body=($Body | ConvertTo-Json -Compress)
    }
    return Invoke-RestMethod @params
}
function Find-Control([string[]]$Ids,[string[]]$Names,[string]$Kind='',[bool]$Visible=$true) {
    $search=@($window)
    foreach($d in @([Windows.Automation.AutomationElement]::RootElement.FindAll(
        [Windows.Automation.TreeScope]::Children,
        [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ProcessIdProperty,$app.Id)))) {
         if ($null -ne $d) {$search+=@($d)}
    }
    foreach($base in $search) {
        if ($null -eq $base) { continue }
        try {
            $elems=$base.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
            foreach($q in $elems) {
                try {
                    $c=$q.Current
                    if ($Visible -and $c.IsOffscreen) { continue }
                    if ($Kind -and $c.ControlType.ProgrammaticName -ne "ControlType.$Kind") { continue }
                    if (($c.AutomationId -and $Ids -contains $c.AutomationId) -or ($c.Name -and $Names -contains $c.Name)) {
                        return $q
                    }
                } catch [Windows.Automation.ElementNotAvailableException] { continue }
            }
        } catch [Windows.Automation.ElementNotAvailableException] { continue }
    }
    return $null
}
function Control([string[]]$Ids,[string[]]$Names,[string]$Kind='') {
    return Wait-Until { Find-Control $Ids $Names $Kind } ('native UI: ' + ($Ids -join ', '))
}
function Invoke-Control($Element) {
    $p=$null
    if ($Element.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern,[ref]$p)) {
        $p.Invoke(); return
    }
    if ($Element.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern,[ref]$p)) {
        $p.Select(); return
    }
    # Telegram's own RoundButton is a QWidget and may be exposed as a generic pane.
    $rect=$Element.Current.BoundingRectangle
    if ($rect.Width -le 0 -or $rect.Height -le 0) { throw 'Native action has no clickable bounds.' }
    if (![GiftLabSmokeInput]::SetCursorPos([int]($rect.X+$rect.Width/2),[int]($rect.Y+$rect.Height/2))) {
        throw 'Unable to click the native widget; an interactive desktop is required.'
    }
    Start-Sleep -Milliseconds 70
    [GiftLabSmokeInput]::mouse_event(2,0,0,0,[UIntPtr]::Zero)
    [GiftLabSmokeInput]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
}
function Set-NativeText($Element,[string]$Value) {
    if ($Value -notmatch '^[0-9]+$') { throw 'QA only enters synthetic numeric inputs.' }
    $p=$null
    if ($Element.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern,[ref]$p)) {
        $p.SetValue($Value); return
    }
    $Element.SetFocus()
    [Windows.Forms.SendKeys]::SendWait('^a')
    [Windows.Forms.SendKeys]::SendWait($Value)
}
function Stop-OwnedProcess($Proc) {
    if ($null -ne $Proc -and !$Proc.HasExited) { $Proc.Kill(); [void]$Proc.WaitForExit(5000) }
}
function Start-Child([string]$File,[string]$Arguments,[string]$WorkingDir,$Extra=@{}) {
    $info=[Diagnostics.ProcessStartInfo]::new()
    $info.FileName=$File
    $info.Arguments=$Arguments
    $info.WorkingDirectory=$WorkingDir
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$false
    foreach($k in $Extra.Keys) { $info.EnvironmentVariables[$k]=[string]$Extra[$k] }
    $info.EnvironmentVariables['APPDATA']=$roaming
    $info.EnvironmentVariables['LOCALAPPDATA']=$local
    $info.EnvironmentVariables['USERPROFILE']=$homeDir
    $info.EnvironmentVariables['HOME']=$homeDir
    $info.EnvironmentVariables['QT_ACCESSIBILITY']='1'
    return [Diagnostics.Process]::Start($info)
}
try {
    if ($env:OS -ne 'Windows_NT') { throw 'This is a Windows-native smoke, not a Linux fallback.' }
    $root=(Resolve-Path -LiteralPath $ProjectRoot).Path
    $native=(Resolve-Path -LiteralPath $Exe).Path
    $report.sha256=(Get-FileHash -LiteralPath $native -Algorithm SHA256).Hash.ToLowerInvariant()
    # Scan for the compile-time branch marker before starting any executable, ASCII and UTF-16LE.
    $enc=[Text.Encoding]::GetEncoding(28591)
    $pe=[IO.File]::ReadAllBytes($native)
    if ($pe.Length -lt 256 -or [BitConverter]::ToUInt16($pe,0) -ne 0x5a4d) { throw 'Expected a native Windows PE image.' }
    $peAt=[BitConverter]::ToInt32($pe,0x3c)
    Check ($peAt -ge 64 -and $peAt+8 -lt $pe.Length -and [BitConverter]::ToUInt32($pe,$peAt) -eq 0x4550 -and [BitConverter]::ToUInt16($pe,$peAt+4) -eq 0x8664) 'native Windows x64 PE verified'
    $image=$enc.GetString($pe)
    $marker='GiftLabNativeCI-v1'
    $wide=$enc.GetString([Text.Encoding]::Unicode.GetBytes($marker))
    Check ($image.Contains($marker) -or $image.Contains($wide)) 'patched branch marker verified before launch'
    $image=$null; $pe=$null
    if ($MustBlockExternalEgress) {
        if (!(Get-Command New-NetFirewallRule -ErrorAction SilentlyContinue)) { throw 'Windows firewall cmdlets unavailable; egress guard not installed.' }
        $principal=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
        if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Egress-guarded run requires administrator on the disposable VM.' }
        if (@(Get-NetFirewallProfile | Where-Object { !$_.Enabled }).Count) { throw 'Egress-guarded run requires enabled Windows Firewall profiles on the disposable VM.' }
        $rule='GiftLabNativeSmoke-' + [Guid]::NewGuid().ToString('N')
        New-NetFirewallRule -Name $rule -DisplayName $rule -Program $native -Direction Outbound -Enabled True -Profile Any -Action Block -RemoteAddress @('0.0.0.0-127.0.0.0','127.0.0.2-255.255.255.255','::/0') | Out-Null
        $report.network_guard='enforced non-loopback block for executable during smoke'
        [void]$checks.Add('native executable outbound firewall restricts it to IPv4 loopback during smoke')
    }
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class GiftLabSmokeInput {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
}
'@
    $homeDir=Join-Path $work 'User'
    $roaming=Join-Path $homeDir 'AppData\Roaming'
    $local=Join-Path $homeDir 'AppData\Local'
    $stock=Join-Path $roaming 'Telegram Desktop\tdata'
    $lab=Join-Path $work 'tdata-lab'
    $cwd=Join-Path $work 'NativeWorking'
    New-Item -ItemType Directory -Path @($stock,$local,$cwd) -Force | Out-Null
    $sentinel=Join-Path $stock 'qa-stock-sentinel.txt'
    [IO.File]::WriteAllText($sentinel,'do not touch')
    $stamp=(Get-Item -LiteralPath $sentinel).LastWriteTimeUtc
    $pythonPath=(Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $pythonServer=Start-Child $pythonPath ('run.py --no-browser --port '+$Port+' --data-dir "'+$lab+'"') $root
    $health=Wait-Until { try { Get-GiftApi 'health' } catch { $null } } 'sandbox backend readiness'
    Check ([bool]$health.sandbox) 'real loopback sandbox backend ready'
    $app=Start-Child $native '' $cwd
    $window=Wait-Until {
        $app.Refresh()
        if ($app.HasExited) { throw ("patched native process exited early: "+$app.ExitCode) }
        if ($app.MainWindowHandle -ne [IntPtr]::Zero) {
            return [Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
        }
    } 'native main window; runner must expose an interactive desktop'
    Check ($window.Current.Name -match '(?i)gift\s*lab|telegram\s*lab|sandbox') 'actual native process opens visibly labelled sandbox window'
    $report.native_ui=$true
    $alias='700019123'
    Invoke-Control (Control @('giftLabStart','giftLabWelcomeStart') @('Начать','Начать тестовый вход'))
    Set-NativeText (Control @('giftLabAlias') @('Тестовый номер','Тестовый номер профиля') 'Edit') $alias
    Invoke-Control (Control @('giftLabAliasContinue','giftLabAliasNext') @('Продолжить'))
    $pinField=Control @('giftLabPin','giftLabCode') @('Код песочницы','Тестовый код') 'Edit'
    Set-NativeText $pinField '890908'
    Invoke-Control (Control @('giftLabPinContinue','giftLabLogin','giftLabSubmitPin') @('Войти','Открыть профиль'))
    $wrongPin=Control @() @('Нужен показанный код песочницы, а не код Telegram.','Код тестового входа неверен или истёк.')
    Check ($null -ne $wrongPin -and $null -ne (Find-Control @('giftLabPin') @('Код песочницы') 'Edit')) 'incorrect public demo PIN stays on native lock screen'
    Set-NativeText $pinField '890909'
    Invoke-Control (Control @('giftLabPinContinue','giftLabLogin','giftLabSubmitPin') @('Войти','Открыть профиль'))
    $market=Control @('giftLabMarket') @('Маркет')
    Check ($null -ne $market) 'native labelled alias and test PIN authenticated via local provider'
    $challenge=Get-GiftApi 'auth/start' @{alias=$alias}
    $session=Get-GiftApi 'auth/verify' @{challenge=$challenge.challenge;code='890909'}
    $token=$session.token
    $before=Get-GiftApi 'me' $null $token
    Check ($before.alias -eq $alias -and $before.level -ge 1 -and $before.stars -gt 0) 'independent local API verifies same synthetic profile and balance'
    Invoke-Control (Control @('giftLabProfile') @('Профиль'))
    $profile=Control @('giftLabProfileLevel','giftLabProfileAlias') @("Номер: $alias  ·  Уровень $($before.level)")
    Check ($null -ne $profile) 'native profile view rendered after login'
    $stampUtc=(Get-Date).ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
    $fixture=@{schema=1;source='telegram_snapshot';as_of=$stampUtc;items=@(
        @{id='qa_native_snapshot_fixture';title='Native QA synthetic snapshot';collection='CI fixture';serial='51';price=37;currency='stars';art='gem'}
    )}
    $imp=Get-GiftApi 'catalog/import' $fixture $token
    Check ($imp.imported -eq 1) 'test fixture installed as synthetic snapshot for native local-only checkout'
    Invoke-Control (Control @('giftLabMarket') @('Маркет'))
    $catalog=Get-GiftApi 'catalog' $null $token
    Invoke-Control (Control @('giftLabOpenListing') @('Открыть лот'))
    $buyButton=Control @('giftLabPurchase') @('Купить локально')
    Invoke-Control $buyButton
    $inventory=Wait-Until {
        $inv=Get-GiftApi 'inventory' $null $token
        if (@($inv.items).Count -eq 1) { return $inv.items[0] }
        return $null
    } 'one item purchased using native control only'
    $after=Get-GiftApi 'me' $null $token
    $matching=@($catalog.items | Where-Object { $_.title -eq $inventory.title -and $_.serial -eq $inventory.serial })
    Check ($matching.Count -eq 1 -and $inventory.source -eq 'telegram_snapshot') 'native purchase issued exactly one synthetic snapshot item locally'
    $cur=$matching[0].currency
    $ledger=Get-GiftApi 'ledger' $null $token
    $charges=@($ledger.transactions | Where-Object { $_.kind -eq 'purchase' })
    Check ($charges.Count -eq 1 -and $charges[0].amount -eq -$matching[0].price -and ($before.$cur-$after.$cur) -eq $matching[0].price) 'one native purchase matches one local debit and one local ledger entry'
    $owned=Control @('giftLabOwnedGifts') @('Купленные подарки') 'List'
    Check ($null -ne $owned) 'native inventory view opens with the locally purchased gift'
    Stop-OwnedProcess $pythonServer
    Invoke-Control (Control @('giftLabProfile') @('Профиль'))
    $offlineFeedback=Control @() @('Локальный сервер не вернул данные Gift Lab.','Ошибка локального сервера.')
    Check ($null -ne $offlineFeedback -and $null -ne (Control @('giftLabStart') @('Начать'))) 'lost localhost connection fails closed on native welcome screen'
    Check ($app.CloseMainWindow() -and $app.WaitForExit(8000) -and $app.ExitCode -eq 0) 'native app closes gracefully without crash or lingering process'
    Check (([IO.File]::ReadAllText($sentinel) -eq 'do not touch') -and (Get-Item -LiteralPath $sentinel).LastWriteTimeUtc -eq $stamp -and @(Get-ChildItem -LiteralPath $stock -Force).Count -eq 1 -and !(Test-Path -LiteralPath (Join-Path $cwd 'tdata'))) 'stock-shaped Telegram/tdata sentinel untouched and no working-directory tdata created'
    $report.status='passed'
} catch {
    $report.failure=$_.Exception.Message
    try {
        if ($report.native_ui -and $window) {
            $report['ui_elements']=@($window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition) |
                Select-Object -First 60 | ForEach-Object {
                    [ordered]@{name=$_.Current.Name;automation_id=$_.Current.AutomationId;control_type=$_.Current.ControlType.ProgrammaticName}
                })
        }
    } catch { }
    Write-Error -ErrorAction Continue $report.failure
} finally {
    Stop-OwnedProcess $app
    Stop-OwnedProcess $pythonServer
    if ($rule) { Remove-NetFirewallRule -Name $rule -ErrorAction SilentlyContinue }
    $report['elapsed_seconds']=[Math]::Round(((Get-Date)-$startedAt).TotalSeconds,1)
    [IO.Directory]::CreateDirectory((Split-Path -Parent $proofPath)) | Out-Null
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $proofPath -Encoding UTF8
}
if ($report.status -ne 'passed') { exit 1 }
