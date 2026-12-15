param(
    [string]$SdkRoot = $env:ANDROID_HOME,
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$out = Join-Path $project '.build'
$classes = Join-Path $out 'classes'
$dex = Join-Path $out 'dex'
$dist = Join-Path $project 'dist'
New-Item -ItemType Directory -Path $out,$classes,$dex,$dist -Force | Out-Null

if ($SdkRoot) {
    $bt = Join-Path $SdkRoot 'build-tools/35.0.0'
    $android = Join-Path $SdkRoot 'platforms/android-35/android.jar'
} else {
    $bt = (Get-ChildItem -Path (Join-Path $project '.tools/build') -Recurse -Filter aapt2.exe -File |
        Select-Object -First 1).DirectoryName
    $android = (Get-ChildItem -Path (Join-Path $project '.tools/platform') -Recurse -Filter android.jar -File |
        Select-Object -First 1).FullName
}
if (-not $bt -or -not $android -or -not (Test-Path -LiteralPath $android)) {
    throw 'Android API 35 and Build Tools 35.0.0 are required.'
}
function Run([string]$Exe, [string[]]$ArgsList) {
    & $Exe @ArgsList
    if ($LASTEXITCODE -ne 0) { throw "$Exe exited with code $LASTEXITCODE" }
}
$src = @((Get-ChildItem -LiteralPath (Join-Path $project 'src') -Recurse -File -Filter '*.java').FullName)
$testSrc = Join-Path $project 'test/RouteTest.java'
Run 'javac' (@('--release','8','-encoding','UTF-8','-cp',$android,'-d',$classes) + $src + $testSrc)
if (-not $SkipTests) { Run 'java' @('-cp',$classes,'lab.route.replay.RouteTest') }
$bytecode = @(Get-ChildItem -LiteralPath $classes -Recurse -File -Filter '*.class' |
    Where-Object Name -notlike 'RouteTest*' | ForEach-Object FullName)

# D8/apksigner are Java programs; direct invocation avoids system Java path assumptions in their wrappers.
Run 'java' (@('-cp',(Join-Path $bt 'lib/d8.jar'),'com.android.tools.r8.D8','--lib',$android,
    '--min-api','26','--output',$dex) + $bytecode)
$base = Join-Path $out 'linked.apk'
$aligned = Join-Path $out 'aligned.apk'
$apk = Join-Path $dist 'route-replay-lab.apk'
Run (Join-Path $bt 'aapt2.exe') @('link','-I',$android,'--manifest',(Join-Path $project 'AndroidManifest.xml'),'-o',$base)
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
$archive=[IO.Compression.ZipFile]::Open($base,[System.IO.Compression.ZipArchiveMode]::Update)
try { [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive,(Join-Path $dex 'classes.dex'),'classes.dex') }
finally { $archive.Dispose() }
Run (Join-Path $bt 'zipalign.exe') @('-f','4',$base,$aligned)
$ks=Join-Path $out 'local-debug.jks'
if (-not (Test-Path -LiteralPath $ks)) {
    $javaSettings = @(& java -XshowSettings:properties -version 2>&1) | ForEach-Object { "$_" }
    $javaHomeLine = $javaSettings | Where-Object { $_ -match '^\s*java.home\s*=' } | Select-Object -First 1
    if (-not $javaHomeLine) { throw 'Unable to locate Java home.' }
    $keytool = Join-Path (($javaHomeLine -split '=',2)[1].Trim()) 'bin/keytool.exe'
    Run $keytool @('-genkeypair','-keystore',$ks,'-storepass','android','-keypass','android','-alias','androiddebugkey',
        '-keyalg','RSA','-keysize','2048','-validity','10000','-dname','CN=Route Replay Lab Debug,O=Local,C=US')
}
$signer=Join-Path $bt 'lib/apksigner.jar'
Run 'java' @('-jar',$signer,'sign','--ks',$ks,'--ks-pass','pass:android','--key-pass','pass:android','--out',$apk,$aligned)
Run 'java' @('-jar',$signer,'verify','--verbose',$apk)
Get-Item -LiteralPath $apk | Select-Object FullName,Length
