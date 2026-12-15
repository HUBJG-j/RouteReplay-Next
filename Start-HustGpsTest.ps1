param(
    [string]$MuMuHome = '',
    [int]$Instance = 2,
    [string]$StopFile = '',
    [string]$ReadyFile = '',
    [ValidateRange(1024,65535)][int]$HostPort = 27052,
    [ValidateRange(1024,65535)][int]$RelayPort = 17331,
    [ValidateSet('auto','16','17')][string]$RuntimeVersion = 'auto',
    [ValidateSet('auto','actual','compat')][string]$BluetoothMode = 'auto'
)
$ErrorActionPreference = 'Stop'
if($ReadyFile -and (Test-Path -LiteralPath $ReadyFile)) { Remove-Item -LiteralPath $ReadyFile -Force }
. (Join-Path $PSScriptRoot 'NativeProcess.ps1')
. (Join-Path $PSScriptRoot 'MuMuDiscovery.ps1')
. (Join-Path $PSScriptRoot 'MuMuHost.ps1')
$MuMuHome=Resolve-RouteMuMu $MuMuHome
$portable = Test-Path -LiteralPath (Join-Path $PSScriptRoot 'runtime/python/python.exe')
$python = if ($portable) { Join-Path $PSScriptRoot 'runtime/python/python.exe' } else { 'python' }
if ($env:ROUTE_PYTHON -and (Test-Path -LiteralPath $env:ROUTE_PYTHON)) { $python=$env:ROUTE_PYTHON }
$work = if ($portable) { Join-Path $PSScriptRoot 'runtime' } else { Join-Path $PSScriptRoot '.build/mumu-gnss' }
$adb = Join-Path $MuMuHome 'nx_main/adb.exe'
$cli = Join-Path $MuMuHome 'nx_main/mumu-cli.exe'
$device = (Invoke-RouteNative -FilePath $cli -ArgumentList @('info','--vmindex',"$Instance")).Stdout | ConvertFrom-Json
if (!$device.is_android_started -or $device.android_version -ne '12.0' -or $device.adb_host_ip -ne '127.0.0.1') {
    throw "Start MuMu Android 12 instance $Instance first."
}
$serial = "127.0.0.1:$($device.adb_port)"
$port = 27052
$guestServer = '/data/local/tmp/route-hust-gps'
$guestServerLog = '/data/local/tmp/route-hust-gps.err'
function Adb {
    $result=Invoke-RouteNative -FilePath $adb -ArgumentList (@('-s',$serial)+$args)
    if($result.Stderr) { [Console]::Error.WriteLine($result.Stderr.TrimEnd()) }
    return $result.Stdout
}
function WaitAdb {
    $deadline=[DateTime]::UtcNow.AddSeconds(15)
    do {
        $state=Invoke-RouteNative -FilePath $adb -ArgumentList @('-s',$serial,'get-state') -TimeoutSeconds 3 -AllowNonZero
        if($state.ExitCode -eq 0 -and $state.Stdout.Trim() -eq 'device') { return }
        Start-Sleep -Milliseconds 250
    } while([DateTime]::UtcNow -lt $deadline)
    throw 'ADB did not reconnect after its restart; the helper was not attached.'
}
[void](Invoke-RouteNative -FilePath $adb -ArgumentList @('connect',$serial))
$package = (Adb shell dumpsys package net.crigh.hzkjsport | Out-String)
$legacy = $package -match 'versionName=1\.1\.0\b' -and $package -match 'primaryCpuAbi=armeabi-v7a\b'
$latest = $package -match 'versionName=1\.2\.1\b' -and $package -match 'primaryCpuAbi=arm64-v8a\b'
if ((!$legacy -and !$latest) -or $package -notmatch 'versionCode=11\b') {
    throw 'This helper requires Sports 1.1.0 ARM32 or 1.2.1 ARM64 (code 11).'
}
if ($latest) {
    $bridge=(Adb shell sha256sum /system/lib64/libnb.so | Out-String).Trim().Split(' ')[0]
    if ($bridge -ne 'c6a34b35bfa6e0c92f69030ff7e9a07498ecbea80cd568ee472812b251f92122') {
        throw 'Android 12 startup adapter is missing. Close the sports app and restart the desktop workflow.'
    }
}
$selectedRuntime=if($RuntimeVersion -eq 'auto'){if($latest){'16'}else{'17'}}else{$RuntimeVersion}
$selectedBluetooth=if($BluetoothMode -eq 'auto'){if($latest){'compat'}else{'actual'}}else{$BluetoothMode}
if($selectedBluetooth -eq 'compat' -and (!$latest -or $selectedRuntime -ne '16')) { throw 'Bluetooth state compatibility requires the latest ARM64 app and runtime 16.' }
Write-Output ('Diagnostic runtime selected: Frida '+$selectedRuntime)
$server = Join-Path $work ('frida'+$selectedRuntime+'-complete')
$py = Join-Path $work $(if ($portable) { 'frida'+$selectedRuntime } else { 'py'+$selectedRuntime })
if (!(Test-Path -LiteralPath $server) -or !(Test-Path -LiteralPath (Join-Path $py 'frida/__init__.py'))) {
    throw "The matching Android diagnostic server and Python runtime $selectedRuntime are required in $work."
}
$application = Get-RouteAppPid $adb $serial
if ($application -notmatch '^\d+$') { throw 'Open Hua Zhong Da Sports before starting this helper.' }
$initialRoot = ((Adb shell id | Out-String) -match '^uid=0')
$relayWasMapped = ((Adb reverse --list | Out-String) -match ('tcp:17331\s+tcp:'+[string]$RelayPort+'(?:\s|$)'))
$targetPid = ''
$uploaded = $false
$forward = $false
$previousPythonPath = $env:PYTHONPATH
$cleanupFailed=$false
function CleanupAdb([string[]]$arguments) {
    try {
        $result=Invoke-RouteNative -FilePath $adb -ArgumentList (@('-s',$serial)+$arguments) -TimeoutSeconds 8 -AllowNonZero
        if($result.ExitCode -ne 0) { throw $result.Stderr }
    } catch {
        $script:cleanupFailed=$true
        Write-Warning ('CLEANUP_WARNING: '+($arguments -join ' ')+' : '+$_.Exception.Message)
    }
}
try {
    if (!$initialRoot) {
        Adb root | Out-Null
        [void](Invoke-RouteNative -FilePath $adb -ArgumentList @('connect',$serial))
        WaitAdb
    }
    if ((Adb shell id | Out-String) -notmatch '^uid=0') { throw 'The MuMu guest did not permit diagnostic access.' }
    $application=Get-RouteAppPid $adb $serial
    if($application -notmatch '^\d+$') { throw 'Open the sports app before starting the helper.' }
    $bootIdentity=(Adb shell cat /proc/sys/kernel/random/boot_id | Out-String).Trim()
    $processStat=(Adb shell cat "/proc/$application/stat" | Out-String).Trim()
    $statFields=($processStat.Substring($processStat.LastIndexOf(')')+1).Trim() -split '\s+')
    if($statFields.Count -lt 20 -or !$bootIdentity) { throw 'Could not identify the target process lifetime. No attach was attempted.' }
    $identifiedApplication=$application
    $identity="$($device.created_timestamp)|$Instance|$serial|$bootIdentity|$application|$($statFields[19])"
    $hasher=[Security.Cryptography.SHA256]::Create()
    try { $identityHash=[BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($identity))).Replace('-','').ToLowerInvariant() }
    finally { $hasher.Dispose() }
    $history=Join-Path ([IO.Path]::GetTempPath()) 'RouteReplay-attach-history'
    [void][IO.Directory]::CreateDirectory($history)
    $attemptMarker=Join-Path $history ($identityHash+'.attempt')
    if(Test-Path -LiteralPath $attemptMarker) { throw 'COMPAT_ALREADY_ATTEMPTED: this process already had a helper connection attempt. Close and reopen the sports app, then use Retry helper. Login data is not cleared.' }
    $existing=(Invoke-RouteNative -FilePath $adb -ArgumentList @('-s',$serial,'shell','pidof','route-hust-gps') -AllowNonZero).Stdout.Trim()
    if ($existing -match '\d') { throw 'The GPS helper is already running. Stop the previous launcher or restart this dedicated MuMu instance first.' }
    Adb push $server $guestServer | Out-Null
    $uploaded = $true
    Adb shell chmod 700 $guestServer
    Adb shell "nohup $guestServer -l 127.0.0.1:$port >$guestServerLog 2>&1 </dev/null &"
    $targetPid = (Adb shell pidof route-hust-gps | Out-String).Trim()
    if ($targetPid -notmatch '^\d+$') { throw 'The GPS helper did not start.' }
    Adb forward --no-rebind "tcp:$HostPort" "tcp:$port" | Out-Null
    $forward = $true
    if ($relayWasMapped -and ((Adb reverse --list | Out-String) -notmatch ('tcp:17331\s+tcp:'+[string]$RelayPort+'(?:\s|$)'))) {
        Adb reverse --no-rebind tcp:17331 "tcp:$RelayPort" | Out-Null
    }
    $application = Get-RouteAppPid $adb $serial
    if ($application -notmatch '^\d+$' -or $application -ne $identifiedApplication) { throw 'Hua Zhong Da Sports restarted during setup; open it before retrying. No attach was attempted.' }
    $env:PYTHONPATH = $py
    $marker=[IO.File]::Open($attemptMarker,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
    $marker.Dispose()
    $stopArgument=if($StopFile) { $StopFile } else { '-' }
    $readyArgument=if($ReadyFile) { $ReadyFile } else { '-' }
    $processIdentity="$bootIdentity|$application|$($statFields[19])"
    & $python -B -c "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv.pop(1),run_name='__main__')" $py (Join-Path $PSScriptRoot 'mumu/hust_gps.py') $application $HostPort $stopArgument $readyArgument $adb $serial $processIdentity $selectedBluetooth
    $helperExit=$LASTEXITCODE
    if ($helperExit -eq 24) { throw 'COMPAT_TARGET_CHANGED: target process lifetime was not stable; no attach was attempted. Inspect the preserved instance before retrying.' }
    if ($helperExit -eq 21) { throw 'COMPAT_TARGET_TERMINATED: the target process was terminated with signal 9 during attach. The cause is not established. Reopen the sports app before retrying; do not repeatedly attach to the same process.' }
    if ($helperExit -ne 0) { throw 'COMPAT_HELPER_FAILED: see the helper error above. No automatic attach retry was performed.' }
} finally {
    if($ReadyFile -and (Test-Path -LiteralPath $ReadyFile)) { Remove-Item -LiteralPath $ReadyFile -Force }
    $env:PYTHONPATH = $previousPythonPath
    if ($targetPid -match '^\d+$') { CleanupAdb @('shell','kill',$targetPid) }
    if ($uploaded) { CleanupAdb @('shell','rm','-f',$guestServer,$guestServerLog) }
    if ($forward) { CleanupAdb @('forward','--remove',"tcp:$HostPort") }
    if (!$initialRoot) {
        CleanupAdb @('unroot')
        try {
            [void](Invoke-RouteNative -FilePath $adb -ArgumentList @('connect',$serial))
            WaitAdb
        } catch { $cleanupFailed=$true; Write-Warning ('CLEANUP_WARNING: '+$_.Exception.Message) }
    }
    if ($relayWasMapped) {
        $mappings=Invoke-RouteNative -FilePath $adb -ArgumentList @('-s',$serial,'reverse','--list') -AllowNonZero
        if($mappings.ExitCode -ne 0) { $cleanupFailed=$true; Write-Warning ('CLEANUP_WARNING: '+$mappings.Stderr) }
        elseif ($mappings.Stdout -notmatch ('tcp:17331\s+tcp:'+[string]$RelayPort+'(?:\s|$)')) { CleanupAdb @('reverse','--no-rebind','tcp:17331',("tcp:"+[string]$RelayPort)) }
    }
}
if($cleanupFailed) { throw 'CLEANUP_INCOMPLETE: guest cleanup could not be confirmed. Restart this dedicated MuMu instance before retrying.' }
