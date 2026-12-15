param(
    [string]$MuMuHome = '',
    [int]$Instance = 2,
    [string]$StopFile = '',
    [string]$CompatReadyFile = '',
    [ValidateRange(1024,65535)][int]$RelayPort = 17331
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'NativeProcess.ps1')
. (Join-Path $PSScriptRoot 'MuMuDiscovery.ps1')
$MuMuHome=Resolve-RouteMuMu $MuMuHome
$portable = Test-Path -LiteralPath (Join-Path $PSScriptRoot 'runtime/python/python.exe')
$python = if ($portable) { Join-Path $PSScriptRoot 'runtime/python/python.exe' } else { 'python' }
if ($env:ROUTE_PYTHON -and (Test-Path -LiteralPath $env:ROUTE_PYTHON)) { $python=$env:ROUTE_PYTHON }
$dependencies = if ($portable) { Join-Path $PSScriptRoot 'runtime/frida17' } else { Join-Path $PSScriptRoot '.build/mumu-gnss/py' }
if (-not (Test-Path -LiteralPath (Join-Path $dependencies 'frida/__init__.py'))) {
    if ($portable) { throw 'The portable Frida runtime is missing. Extract the complete ZIP again.' }
    & $python -m pip install --disable-pip-version-check --target $dependencies 'frida==17.26.4'
    if ($LASTEXITCODE -ne 0) { throw 'Could not install Frida for this project.' }
}
$previousPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = $dependencies
    $extra = @()
    if ($StopFile) { $extra = @('--stop-file',$StopFile) }
    if ($CompatReadyFile) { $extra += @('--compat-ready-file',$CompatReadyFile) }
    & $python -B -c "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv.pop(1),run_name='__main__')" $dependencies (Join-Path $PSScriptRoot 'mumu/relay.py') --mumu-home $MuMuHome --index $Instance --port $RelayPort @extra
} finally { $env:PYTHONPATH = $previousPythonPath }
if ($LASTEXITCODE -ne 0) { throw 'MuMu relay stopped with an error.' }
