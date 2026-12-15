# Shared host-side installation helpers; no application is launched by these functions.
function Get-RouteFileSha256([string]$Path) {
    $hasher=[Security.Cryptography.SHA256]::Create();$stream=$null
    try {
        $stream=[IO.File]::OpenRead($Path)
        return [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','').ToLowerInvariant()
    } finally { if($stream){$stream.Dispose()};$hasher.Dispose() }
}
function Get-RouteAppPid {
    param([string]$Adb,[string]$Serial,[string]$Package='net.crigh.hzkjsport')
    $result=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','pidof',$Package) -AllowNonZero
    if(!$result.Stdout.Trim()) {
        if($result.Stderr.Trim()) { throw $result.Stderr }
        return ''
    }
    $ids=@($result.Stdout.Trim() -split '\s+')
    if(@($ids | Where-Object {$_ -notmatch '^\d+$'}).Count) { throw 'Invalid application process list' }
    if($ids.Count -eq 1) { return $ids[0] }
    $table=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','ps','-A','-o','PID,PPID')
    $parents=@{}
    foreach($line in ($table.Stdout -split '\r?\n')) {
        if($line -match '^\s*(\d+)\s+(\d+)\s*$') { $parents[$matches[1]]=$matches[2] }
    }
    $roots=@($ids | Where-Object {$parents.ContainsKey($_) -and $parents[$_] -notin $ids})
    if($roots.Count -ne 1) { throw 'Application main PID is ambiguous; no attach was attempted' }
    return $roots[0]
}
function Get-RouteRendererBuild {
    param([string]$Root)
    $renderer=Join-Path $Root 'nx_device/12.0/device/libRenderer.dll'
    if(![IO.File]::Exists($renderer)) { throw 'Android 12 renderer missing. Install the Android 12 engine first.' }
    $fingerprint=Get-RouteFileSha256 $renderer
    $manifest=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'mumu/renderer-builds.json')) | ConvertFrom-Json
    $known=$manifest.builds.PSObject.Properties | Where-Object Name -eq $fingerprint
    if(!$known) { throw ('Unsupported MuMu Android 12 engine. SHA256: '+$fingerprint) }
    return $known.Value
}
function Wait-RouteAndroid {
    param([string]$Adb,[string]$Serial,[scriptblock]$OnProgress={})
    [void](Invoke-RouteNative -FilePath $Adb -ArgumentList @('connect',$Serial) -TimeoutSeconds 20)
    [void](Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'wait-for-device') -TimeoutSeconds 120)
    $deadline=[DateTime]::UtcNow.AddSeconds(120)
    do {
        $boot=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','getprop','sys.boot_completed') -AllowNonZero
        if($boot.ExitCode -eq 0 -and $boot.Stdout.Trim() -eq '1') { return }
        & $OnProgress
        Start-Sleep -Milliseconds 500
    } while([DateTime]::UtcNow -lt $deadline)
    throw 'Android boot was not confirmed. Wait for the Android home screen and try again.'
}
function Get-RoutePackagePath {
    param([string]$Adb,[string]$Serial,[string]$Package)
    $result=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','pm','path',$Package) -AllowNonZero
    $paths=@($result.Stdout -split '\r?\n' | Where-Object { $_ -match '^package:.+' })
    if($result.ExitCode -eq 0 -and $paths.Count) { return ($paths -join [Environment]::NewLine) }
    if($result.ExitCode -in @(0,1) -and [string]::IsNullOrWhiteSpace($result.Stdout) -and [string]::IsNullOrWhiteSpace($result.Stderr)) { return '' }
    throw ('Package query failed: '+$Package+[Environment]::NewLine+$result.Stdout+$result.Stderr)
}
function Install-RouteApk {
    param([string]$Cli,[string]$Adb,[string]$Serial,[int]$Index,[string]$Apk,[string]$Package,[switch]$SkipIfPresent,[string]$ExpectedSha256='',[string]$Abi='')
    $before=Get-RoutePackagePath $Adb $Serial $Package
    if($Abi -and $Abi -notin @('arm64-v8a','armeabi-v7a')) { throw 'Unsupported requested ABI' }
    if($SkipIfPresent -and $before) {
        $matchesAbi=$true
        if($Abi) {
            $details=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','dumpsys','package',$Package)
            $matchesAbi=$details.Stdout -match ('primaryCpuAbi='+[regex]::Escape($Abi)+'\b')
        }
        if($matchesAbi) { return [pscustomobject]@{Package=$Package; Status='already installed'; Path=$before; Output='Existing app and data preserved.'} }
    }
    if(![IO.File]::Exists($Apk)) { throw ('APK missing. Extract the complete ZIP again: '+$Apk) }
    if($ExpectedSha256 -and (Get-RouteFileSha256 $Apk) -ne $ExpectedSha256) { throw ('APK integrity check failed: '+$Apk) }
    if($Abi) {
        $result=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'install','-r','--no-incremental','--abi',$Abi,$Apk) -TimeoutSeconds 240 -AllowNonZero
        $installed=Get-RoutePackagePath $Adb $Serial $Package
        $details=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'shell','dumpsys','package',$Package)
        if($result.ExitCode -ne 0 -or $result.Stdout -notmatch '(?m)^Success\s*$' -or !$installed -or $details.Stdout -notmatch ('primaryCpuAbi='+[regex]::Escape($Abi)+'\b')) {
            throw ('APK/ABI installation not confirmed: '+$Package+[Environment]::NewLine+$result.Stdout+$result.Stderr)
        }
        return [pscustomobject]@{Package=$Package;Status='installed';Path=$installed;Output=$result.Stdout+' ABI='+$Abi}
    }
    $messages=New-Object 'System.Collections.Generic.List[string]'
    $cliAccepted=$false
    try {
        $result=Invoke-RouteNative -FilePath $Cli -ArgumentList @('control','--vmindex',"$Index",'app','install','--apk',$Apk) -TimeoutSeconds 240 -AllowNonZero
        $messages.Add($result.Stdout+$result.Stderr)
        if($result.ExitCode -eq 0) {
            $parsed=$result.Stdout | ConvertFrom-Json
            # MuMu versions return either a package object or an indexed result.
            $rows=if($parsed.PSObject.Properties.Name -contains "$Index") { @($parsed."$Index") } else { @($parsed) }
            $cliAccepted=$true
            foreach($row in $rows) {
                foreach($field in @('errcode','error_code')) {
                    if($row.PSObject.Properties.Name -contains $field -and $row.$field -ne 0) { $cliAccepted=$false }
                }
            }
        }
    } catch { $messages.Add($_.Exception.Message) }
    if($cliAccepted) {
        $deadline=[DateTime]::UtcNow.AddSeconds(20)
        do {
            $installed=Get-RoutePackagePath $Adb $Serial $Package
            if($installed) { return [pscustomobject]@{Package=$Package; Status='installed'; Path=$installed; Output=($messages -join [Environment]::NewLine)} }
            Start-Sleep -Milliseconds 300
        } while([DateTime]::UtcNow -lt $deadline)
    }
    # Fall back to Android's package manager. Never uninstall, clear data or force a downgrade.
    $fallback=Invoke-RouteNative -FilePath $Adb -ArgumentList @('-s',$Serial,'install','-r','--no-incremental',$Apk) -TimeoutSeconds 240 -AllowNonZero
    $messages.Add($fallback.Stdout+$fallback.Stderr)
    if($fallback.ExitCode -eq 0 -and $fallback.Stdout -match '(?m)^Success\s*$') {
        $installed=Get-RoutePackagePath $Adb $Serial $Package
        if($installed) { return [pscustomobject]@{Package=$Package; Status='installed'; Path=$installed; Output=($messages -join [Environment]::NewLine)} }
    }
    throw ('APK installation not confirmed: '+$Package+[Environment]::NewLine+($messages -join [Environment]::NewLine))
}
