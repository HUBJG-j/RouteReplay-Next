param([ValidateSet('discover','engine','install','exit')][string]$Action,[string]$MuMuHome='',[string]$Serial='',[int]$Instance=0,[string]$Apk='',[string]$Package='',[string]$Hash='',[switch]$SkipIfPresent,[string]$Abi='')
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'NativeProcess.ps1')
. (Join-Path $PSScriptRoot 'MuMuDiscovery.ps1')
. (Join-Path $PSScriptRoot 'MuMuHost.ps1')
switch($Action) {
 'exit' {
  . (Join-Path $PSScriptRoot 'MuMuLifecycle.ps1')
  Stop-RouteMuMuFully (Resolve-RouteMuMu $MuMuHome) ([string]$Instance) | ConvertTo-Json -Depth 5 -Compress
 }
 'discover' { @{home=(Find-RouteMuMu)} | ConvertTo-Json -Compress }
 'engine' { Get-RouteRendererBuild $MuMuHome | ConvertTo-Json -Compress }
 'install' {
  $MuMuHome=Resolve-RouteMuMu $MuMuHome
  $adb=Join-Path $MuMuHome 'nx_main/adb.exe'
  Wait-RouteAndroid $adb $Serial
  Install-RouteApk -Cli (Join-Path $MuMuHome 'nx_main/mumu-cli.exe') -Adb $adb -Serial $Serial -Index $Instance -Apk $Apk -Package $Package -ExpectedSha256 $Hash -SkipIfPresent:$SkipIfPresent -Abi $Abi | ConvertTo-Json -Compress
 }
}
