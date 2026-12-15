function Stop-RouteMuMuFully([string]$InstallRoot,[string]$Index) {
    $base=[IO.Path]::GetFullPath($InstallRoot).TrimEnd('\','/')
    $cli=[IO.Path]::Combine($base,'nx_main','mumu-cli.exe')
    if(![IO.File]::Exists($cli) -or $Index -notmatch '^\d+$'){throw '无法确认待退出的 MuMu 安装目录或实例'}
    $all=(Invoke-RouteNative $cli @('info','--vmindex','all')).Stdout | ConvertFrom-Json
    $rows=if($all.PSObject.Properties.Name -contains 'index'){@($all)}else{@($all.PSObject.Properties.Value)}
    $others=@($rows | Where-Object {$_.is_process_started -and [string]$_.index -ne $Index})
    if($others.Count){throw '其他 MuMu 实例仍在运行，未关闭主程序或后台服务；请先处理其他实例。'}
    $target=@($rows | Where-Object {[string]$_.index -eq $Index})
    if($target.Count -ne 1){throw '待退出实例不存在；未终止任何后台进程'}
    $shutdown=Invoke-RouteNative $cli @('control','--vmindex',$Index,'shutdown')
    $reply=$shutdown.Stdout | ConvertFrom-Json
    if($reply.errcode -ne 0){throw ('实例退出失败：'+$shutdown.Stdout)}
    $deadline=[DateTime]::UtcNow.AddSeconds(30)
    do {
        $current=(Invoke-RouteNative $cli @('info','--vmindex',$Index)).Stdout | ConvertFrom-Json
        if(!$current.is_process_started){break}
        if([DateTime]::UtcNow -ge $deadline){throw '实例未退出，未强制终止后台服务'}
        Start-Sleep -Milliseconds 300
    }while($true)
    [void](Invoke-RouteNative $cli @('main','close'))
    $names=@('MuMuNxMain.exe','MuMuNxService.exe','MuMuNxDevice.exe')
    $terminated=@()
    $deadline=[DateTime]::UtcNow.AddSeconds(12)
    do {
        $owned=@(Get-CimInstance Win32_Process | Where-Object {
            $_.Name -in $names -and $_.ExecutablePath -and
            ([IO.Path]::GetFullPath($_.ExecutablePath)).StartsWith($base+'\',[StringComparison]::OrdinalIgnoreCase)
        })
        if(!$owned.Count){break}
        foreach($entry in $owned){
            $fresh=Get-CimInstance Win32_Process -Filter ('ProcessId='+$entry.ProcessId)
            if($fresh -and $fresh.ExecutablePath -eq $entry.ExecutablePath -and $fresh.CreationDate -eq $entry.CreationDate){
                Stop-Process -Id $entry.ProcessId -ErrorAction Stop
                $terminated+=@{pid=$entry.ProcessId;name=$entry.Name}
            }
        }
        Start-Sleep -Milliseconds 250
        if([DateTime]::UtcNow -ge $deadline){throw 'MuMu 进程仍在重建；完整退出未能确认'}
    }while($true)
    # Do not call the MuMu CLI after this point: it can restart the service.
    return @{complete=$true;instance=$Index;terminated=$terminated;data_deleted=$false}
}
