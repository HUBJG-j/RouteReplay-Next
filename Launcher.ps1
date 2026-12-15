Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'NativeProcess.ps1')
. (Join-Path $PSScriptRoot 'MuMuDiscovery.ps1')
. (Join-Path $PSScriptRoot 'MuMuHost.ps1')
$script:jobs=@()
$script:stopping=$false
$script:closeAfterStop=$false
$script:runFolder=$null
$script:busy=$false
$script:failureReason=''
$script:stopStarted=[DateTime]::MinValue
$script:helperAttempted=$false
$script:helperFailed=$false
$script:lastHelperPid=''
$script:completedLogs=@()
$root=$PSScriptRoot
$form=New-Object Windows.Forms.Form
$form.Text='路线回放高级控制 0.8.1 · MuMu Android 12'
$form.Size=New-Object Drawing.Size(800,680)
$form.MinimumSize=$form.Size
$form.StartPosition='CenterScreen'
$form.Font=New-Object Drawing.Font('Microsoft YaHei UI',10)
function LabelAt($text,$x,$y,$width) {
    $v=New-Object Windows.Forms.Label
    $v.Text=$text; $v.Location=New-Object Drawing.Point($x,$y)
    $v.Size=New-Object Drawing.Size($width,25); $form.Controls.Add($v)
    return $v
}
function ButtonAt($text,$x,$y,$width,$action) {
    $b=New-Object Windows.Forms.Button
    $b.Text=$text; $b.Location=New-Object Drawing.Point($x,$y)
    $b.Size=New-Object Drawing.Size($width,36); $b.Add_Click($action)
    $form.Controls.Add($b); return $b
}
[void](LabelAt 'MuMu 安装目录（包含 nx_main 的目录）' 18 18 600)
$homeBox=New-Object Windows.Forms.TextBox
$homeBox.Location=New-Object Drawing.Point(18,48); $homeBox.Size=New-Object Drawing.Size(620,28)
$homeBox.Text=Find-RouteMuMu
$form.Controls.Add($homeBox)
[void](ButtonAt '浏览' 650 43 105 {
    if($busy -or $jobs.Count) { return }
    $picker=New-Object Windows.Forms.FolderBrowserDialog
    if($picker.ShowDialog() -eq 'OK') {
        try { $homeBox.Text=Resolve-RouteMuMu $picker.SelectedPath; Save-RouteMuMu $homeBox.Text; LoadInstances } catch { ShowError $_ }
    }
    $picker.Dispose()
})
$installButton=ButtonAt '安装 MuMu' 650 79 105 {
    if($busy -or $jobs.Count) { return }
    try {
        $installer=Join-Path $root 'installers/MuMu-Official-WebSetup.exe'
        if(!(Test-Path -LiteralPath $installer)) { throw '请完整解压整合包，或从 MuMu 官网安装。首次安装与 Android 12 引擎配置仍需在官方安装器中完成。' }
        Start-Process -FilePath $installer -WindowStyle Normal
        $status.Text='官方安装器已打开。完成安装后点击“刷新”，或用“浏览”指定目录；需要 Android 12。'
    } catch { ShowError $_ }
}
$installButton.Height=30
[void](LabelAt 'Android 12 实例' 18 90 180)
$instanceBox=New-Object Windows.Forms.ComboBox
$instanceBox.Location=New-Object Drawing.Point(18,120); $instanceBox.Size=New-Object Drawing.Size(340,28)
$instanceBox.DropDownStyle='DropDownList'; $form.Controls.Add($instanceBox)
[void](LabelAt '首次使用：选择实例 → 安装 APK → 自行打开并登录体育应用。' 18 168 740)
[void](LabelAt '日常使用：打开体育应用后，点击“启动全部”；出现两条 Ready 后再开始回放。' 18 197 750)
[void](LabelAt '退出前先在 APK 停止回放，再点击“停止全部”，等待清理完成。' 18 226 740)
$script:status=LabelAt '就绪。安装与回放不会复制任何账号。' 18 315 740
$script:logBox=New-Object Windows.Forms.TextBox
$logBox.Location=New-Object Drawing.Point(18,346); $logBox.Size=New-Object Drawing.Size(740,255)
$logBox.Multiline=$true; $logBox.ReadOnly=$true; $logBox.ScrollBars='Both'
$logBox.WordWrap=$false; $logBox.Font=New-Object Drawing.Font('Consolas',9)
$logBox.Anchor='Top,Bottom,Left,Right'; $form.Controls.Add($logBox)
function ShowError($errorValue) {
    $status.Text='未完成：'+$errorValue.Exception.Message
    [void][Windows.Forms.MessageBox]::Show($status.Text,'路线回放','OK','Error')
}
function CurrentMuMuHome {
    if(!$homeBox.Text) { $homeBox.Text=Find-RouteMuMu }
    if(!(Test-RouteMuMu $homeBox.Text)) { throw '未找到 MuMu。请点击“安装 MuMu”，或点“浏览”选择包含 nx_main 的安装目录。' }
    return $homeBox.Text
}
function CliPath { return [IO.Path]::Combine((CurrentMuMuHome),'nx_main','mumu-cli.exe') }
function AdbPath { return [IO.Path]::Combine((CurrentMuMuHome),'nx_main','adb.exe') }
function CliJson([string[]]$arguments) {
    $output=(Invoke-RouteNative -FilePath (CliPath) -ArgumentList $arguments -TimeoutSeconds 180).Stdout
    $result=$output | ConvertFrom-Json
    if($result.error_code -and $result.error_code -ne 0) { throw $output }
    if($result.errcode -and $result.errcode -ne 0) { throw $output }
    return $result
}
function LoadInstances {
    $instanceBox.Items.Clear()
    $result=CliJson @('info','--vmindex','all')
    $devices=if($result.PSObject.Properties.Name -contains 'index') { @($result) } else { @($result.PSObject.Properties.Value) }
    foreach($device in $devices) {
        if($device.android_version -eq '12.0') { [void]$instanceBox.Items.Add("$($device.index) : $($device.name)") }
    }
    if($instanceBox.Items.Count) { $instanceBox.SelectedIndex=0 }
    $version=CliJson @('version')
    $status.Text='MuMu '+$version.version+'；已读取 '+$instanceBox.Items.Count+' 个 Android 12 实例。'
}
function SelectedIndex {
    if($null -eq $instanceBox.SelectedItem) { throw '请选择 Android 12 实例，或点击“新建干净实例”。' }
    return [int](($instanceBox.SelectedItem -split ' : ',2)[0])
}
function RunningDevice {
    $index=SelectedIndex
    $device=CliJson @('info','--vmindex',"$index")
    if(!$device.is_android_started) {
        [void](CliJson @('control','--vmindex',"$index",'launch'))
        $deadline=[DateTime]::Now.AddSeconds(180)
        do {
            $status.Text='正在启动 Android 12，请稍候…'
            [Windows.Forms.Application]::DoEvents()
            Start-Sleep -Milliseconds 800
            $device=CliJson @('info','--vmindex',"$index")
        } until($device.is_android_started -or [DateTime]::Now -gt $deadline)
    }
    if(!$device.is_android_started -or $device.android_version -ne '12.0' -or $device.adb_host_ip -ne '127.0.0.1') {
        throw 'Android 12 尚未就绪，请等待 MuMu 启动后再试。'
    }
    return $device
}
function AdbRun($serial,[string[]]$arguments,[switch]$AllowNonZero) {
    return (Invoke-RouteNative -FilePath (AdbPath) -ArgumentList (@('-s',$serial)+$arguments) -TimeoutSeconds 180 -AllowNonZero:$AllowNonZero).Stdout
}
function StartChild($name,$file,$index) {
    if($name -eq 'exercise') {
        $script:helperAttempted=$true
        $device=CliJson @('info','--vmindex',"$index")
        $serial='127.0.0.1:'+$device.adb_port
        $targetPid=Get-RouteAppPid (AdbPath) $serial
        if($targetPid -notmatch '^\d+$') { throw '请先重新打开体育应用，再点击“重试辅助”；无需清除账号数据。' }
        if($helperFailed -and $targetPid -eq $lastHelperPid) { throw '请先退出并重新打开体育应用，再重试辅助，避免对同一进程重复连接。' }
    }
    $stop=Join-Path $runFolder ($name+'.stop')
    $stdout=Join-Path $runFolder ($name+'.log'); $stderr=Join-Path $runFolder ($name+'.err')
    $arguments='-NoLogo -NoProfile -ExecutionPolicy Bypass -File "'+(Join-Path $root $file)+'" -MuMuHome "'+$homeBox.Text+'" -Instance '+$index+' -StopFile "'+$stop+'"'
    $readyParameter=if($name -eq 'relay') { ' -CompatReadyFile ' } else { ' -ReadyFile ' }
    $arguments+=$readyParameter+'"'+(Join-Path $runFolder 'compat.ready')+'"'
    $p=Start-Process -FilePath 'powershell.exe' -ArgumentList $arguments -PassThru -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    # Retain the handle so Windows PowerShell 5.1 can read the exit code after exit.
    [void]$p.Handle
    if($name -eq 'exercise') { $script:lastHelperPid=$targetPid }
    $script:jobs+= [pscustomobject]@{Name=$name; Process=$p; Stop=$stop; Out=$stdout; Err=$stderr; Ready=$false}
    if($name -eq 'exercise') { $script:helperFailed=$false }
}
function StopChildren {
    if(!$jobs.Count -or $stopping) { return }
    $script:stopping=$true
    $script:stopStarted=[DateTime]::Now
    # Stop the process helper first; restoring adbd can break active relay sockets.
    $helper=@($jobs | Where-Object Name -eq 'exercise')
    foreach($job in $helper) { [IO.File]::WriteAllText($job.Stop,'stop') }
    if(!$helper.Count) {
        foreach($job in $jobs) { [IO.File]::WriteAllText($job.Stop,'stop') }
    }
    $status.Text='正在停止辅助与中继并恢复调试状态，请等待…'
}
[void](ButtonAt '刷新' 372 114 105 {
    if($busy -or $jobs.Count) { return }
    try { LoadInstances } catch { ShowError $_ }
})
[void](ButtonAt '新建干净实例' 488 114 150 {
    if($busy -or $jobs.Count) { return }
    try {
        $script:busy=$true
        [void](CliJson @('create','--number','1','--version','12','--mini'))
        LoadInstances
        if($instanceBox.Items.Count) { $instanceBox.SelectedIndex=$instanceBox.Items.Count-1 }
        $status.Text='已创建全新 Android 12 实例，不包含旧实例账号。'
    } catch { ShowError $_ } finally { $script:busy=$false }
})
$script:retryHelper=ButtonAt '重试辅助' 650 114 105 {
    if($busy -or $stopping) { return }
    if(@($jobs | Where-Object Name -eq 'exercise').Count) { return }
    $relay=@($jobs | Where-Object Name -eq 'relay')
    if(!$relay.Count -or !$relay[0].Ready -or $relay[0].Process.HasExited) { return }
    try { $script:busy=$true; $retryHelper.Enabled=$false; StartChild 'exercise' 'Start-HustGpsTest.ps1' (SelectedIndex) }
    catch { ShowError $_ }
    finally { $script:busy=$false }
}
$retryHelper.Enabled=$false
[void](ButtonAt '安装两款 APK' 18 267 165 {
    if($busy -or $jobs.Count) { return }
    try {
        $script:busy=$true
        $device=RunningDevice; $serial='127.0.0.1:'+$device.adb_port
        $status.Text='正在等待 Android 完成启动…'; [Windows.Forms.Application]::DoEvents()
        Wait-RouteAndroid -Adb (AdbPath) -Serial $serial -OnProgress { [Windows.Forms.Application]::DoEvents() }
        $status.Text='正在安装 APK…'; [Windows.Forms.Application]::DoEvents()
        $logBox.Clear()
        $results=@()
        $failures=@()
        foreach($app in @(
            @{File='route-replay-lab.apk'; Package='lab.route.replay'; Skip=$false; Hash=''},
            @{File='apps/hust-sports-1.1.0.apk'; Package='net.crigh.hzkjsport'; Skip=$true; Hash='6c90c289b056bc92df2099e6416e1b2eea1f513c91f5a783cdf44b8ea2cc8dc9'}
        )) {
            $status.Text='正在核对/安装：'+$app.Package
            [Windows.Forms.Application]::DoEvents()
            try {
                $result=Install-RouteApk -Cli (CliPath) -Adb (AdbPath) -Serial $serial -Index (SelectedIndex) -Apk (Join-Path $root $app.File) -Package $app.Package -SkipIfPresent:$app.Skip -ExpectedSha256 $app.Hash
                $results+=$result
                $logBox.AppendText($result.Package+' : '+$result.Status+[Environment]::NewLine+$result.Path+[Environment]::NewLine+$result.Output+[Environment]::NewLine)
            } catch {
                $failures+=$_.Exception.Message
                $logBox.AppendText($_.Exception.Message+[Environment]::NewLine)
            }
        }
        if($failures.Count) { throw ($failures -join [Environment]::NewLine) }
        $status.Text='已确认两款应用均已安装。体育应用已存在时保留原安装和账号数据。'
    } catch { ShowError $_ } finally { $script:busy=$false }
})
[void](ButtonAt '启动全部' 197 267 165 {
    if($busy -or $jobs.Count) { return }
    try {
        $script:busy=$true
        $device=RunningDevice; $index=SelectedIndex
        $serial='127.0.0.1:'+$device.adb_port
        [void](Invoke-RouteNative -FilePath (AdbPath) -ArgumentList @('connect',$serial))
        $appPid=Get-RouteAppPid (AdbPath) $serial
        if($appPid -notmatch '^\d+$') { throw '请先在所选实例打开体育应用并自行登录，然后再启动。' }
        $engineBuild=Get-RouteRendererBuild (CurrentMuMuHome)
        if(Get-NetTCPConnection -LocalPort 17331 -State Listen -ErrorAction SilentlyContinue) {
            throw '已有中继占用 17331。请先在旧窗口按 Ctrl+C 退出，再点击启动全部。'
        }
        $script:runFolder=Join-Path ([IO.Path]::GetTempPath()) ('RouteReplay-'+[Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($runFolder)
        $script:stopping=$false; $script:failureReason=''; $logBox.Clear()
        $logBox.AppendText('已识别引擎：'+$engineBuild.version+[Environment]::NewLine)
        $script:helperAttempted=$false; $script:helperFailed=$false; $script:lastHelperPid=''; $script:completedLogs=@()
        StartChild 'relay' 'Start-MuMuReplay.ps1' $index
        $homeBox.Enabled=$false; $instanceBox.Enabled=$false
        $status.Text='正在启动中继；中继 Ready 后自动启动起跑辅助…'
    } catch { ShowError $_ } finally { $script:busy=$false }
})
[void](ButtonAt '停止全部' 376 267 165 { StopChildren })
[void](ButtonAt '安装与使用文档' 555 267 203 {
    Start-Process -FilePath 'notepad.exe' -ArgumentList ('"'+(Join-Path $root '安装与使用.txt')+'"')
})
$timer=New-Object Windows.Forms.Timer
$timer.Interval=700
$timer.Add_Tick({
    if(!$jobs.Count) { return }
    $lines=@($completedLogs)
    foreach($job in @($jobs)) {
        $text=if(Test-Path -LiteralPath $job.Out) { Get-Content -LiteralPath $job.Out -Encoding UTF8 -Raw -ErrorAction SilentlyContinue } else { '' }
        $errors=if(Test-Path -LiteralPath $job.Err) { Get-Content -LiteralPath $job.Err -Encoding UTF8 -Raw -ErrorAction SilentlyContinue } else { '' }
        $job.Ready=$text -match '(?m)^Ready:'
        $section='['+$job.Name+']'+[Environment]::NewLine+$text+$errors
        $lines+=$section
        if(!$stopping -and $job.Name -eq 'exercise' -and $job.Process.HasExited) {
            $script:completedLogs+=$section
            $script:helperFailed=$true
            $script:jobs=@($jobs | Where-Object { $_ -ne $job })
        }
    }
    $logBox.Text=$lines -join [Environment]::NewLine
    $logBox.SelectionStart=$logBox.TextLength; $logBox.ScrollToCaret()
    $relay=@($jobs | Where-Object Name -eq 'relay')
    $helper=@($jobs | Where-Object Name -eq 'exercise')
    if(!$stopping -and $relay.Count -and $relay[0].Ready -and !$relay[0].Process.HasExited -and !$helper.Count -and !$helperAttempted) {
        try { StartChild 'exercise' 'Start-HustGpsTest.ps1' (SelectedIndex) }
        catch { $script:helperFailed=$true; $script:completedLogs+=$_.Exception.Message }
    }
    if(!$stopping -and $relay.Count -and $relay[0].Process.HasExited) {
        $script:failureReason='组件意外退出，请查看日志；若体育应用重启，请重新打开后再次启动全部。'
        StopChildren
    }
    if(!$stopping -and $jobs.Count -eq 2 -and @($jobs | Where-Object { $_.Ready }).Count -eq 2) {
        $status.Text='两项组件均 Ready。可进入起跑页，然后在 APK 开始回放。'
    }
    $retryHelper.Enabled=(!$stopping -and $helperFailed -and $relay.Count -gt 0 -and $relay[0].Ready -and !$relay[0].Process.HasExited -and !$helper.Count)
    if(!$stopping -and $helperFailed -and $relay.Count -and !$relay[0].Process.HasExited -and !$helper.Count) {
        $status.Text='定位中继已就绪；兼容辅助失败。请查看日志，重新打开体育应用后点击“重试辅助”。'
    }
    if($stopping) {
        if(([DateTime]::Now-$stopStarted).TotalSeconds -gt 45) {
            $script:failureReason='清理超时，已请求结束电脑端组件。请重启所选 MuMu 实例后再使用；不能确认客体调试状态已恢复。'
            foreach($job in @($jobs)) {
                if(!$job.Process.HasExited) {
                    Start-Process -FilePath 'taskkill.exe' -ArgumentList ('/PID '+$job.Process.Id+' /T /F') -WindowStyle Hidden -Wait
                }
            }
        }
        if(!$helper.Count -or $helper[0].Process.HasExited) {
            foreach($job in $relay) { if(!(Test-Path -LiteralPath $job.Stop)) { [IO.File]::WriteAllText($job.Stop,'stop') } }
        }
        if(!@($jobs | Where-Object { !$_.Process.HasExited }).Count) {
            $codes=@($jobs | ForEach-Object { $_.Process.ExitCode })
            $script:jobs=@(); $script:stopping=$false
            $retryHelper.Enabled=$false
            $homeBox.Enabled=$true; $instanceBox.Enabled=$true
            $status.Text=if($failureReason) { $failureReason } elseif(@($codes | Where-Object { $_ -ne 0 }).Count) { '组件退出时出现错误，请查看日志；必要时重启所选实例后再启动。' } else { '已停止并完成清理。' }
            if($closeAfterStop) { $form.Close() }
        }
    }
})
$form.Add_FormClosing({
    param($sender,$eventArgs)
    if($busy) { $eventArgs.Cancel=$true; return }
    if($jobs.Count) { $eventArgs.Cancel=$true; $script:closeAfterStop=$true; StopChildren }
})
$form.Add_Shown({ try { if(Test-RouteMuMu $homeBox.Text) { LoadInstances } else { $status.Text='未找到 MuMu。请先安装，或浏览选择安装目录；不会因缺少某个盘符退出。' } } catch { ShowError $_ } })
$timer.Start()
[void]$form.ShowDialog()
$timer.Stop(); $timer.Dispose(); $form.Dispose()
