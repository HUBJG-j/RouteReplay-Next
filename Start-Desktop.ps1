$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'NativeProcess.ps1')
$state=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'RouteReplay/desktop'
$record=Join-Path $state 'host.json'
function ExistingPanel {
    if(!(Test-Path -LiteralPath $record)){return $null}
    try {
        $entry=[IO.File]::ReadAllText($record) | ConvertFrom-Json
        if($entry.version -ne '0.8.7' -or $entry.root -ne $PSScriptRoot){throw 'An older desktop panel is running. Stop and exit it before opening this version.'}
        $reply=Invoke-RestMethod -Uri ('http://127.0.0.1:'+$entry.port+'/api/ping') -Headers @{Authorization=('Bearer '+$entry.token)} -TimeoutSec 2
        if($reply.version -eq '0.8.7'){return $entry.url}
    } catch {
        if($_.Exception.Message -like 'An older*'){throw}
    }
    return $null
}
$url=ExistingPanel
if(!$url) {
    $python=Join-Path $PSScriptRoot 'runtime/python/python.exe'
    if(!(Test-Path -LiteralPath $python)){throw 'Portable Python missing. Extract the complete ZIP before running Start.cmd.'}
    $argsList=@('-B',(Join-Path $PSScriptRoot 'desktop/server.py'),'--root',$PSScriptRoot,'--state-dir',$state)
    $arguments=($argsList | ForEach-Object {ConvertTo-RouteArgument $_}) -join ' '
    [void][IO.Directory]::CreateDirectory($state)
    $process=Start-Process -FilePath $python -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardError (Join-Path $state 'host.err')
    [void]$process.Handle
    $deadline=[DateTime]::UtcNow.AddSeconds(15)
    do {
        Start-Sleep -Milliseconds 300
        if($process.HasExited){throw ('Desktop host failed: '+(Get-Content -LiteralPath (Join-Path $state 'host.err') -Raw -Encoding UTF8))}
        $url=ExistingPanel
    } until($url -or [DateTime]::UtcNow -gt $deadline)
    if(!$url){throw 'Desktop host did not become ready.'}
}
Start-Process $url
