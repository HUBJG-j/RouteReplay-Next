# Native tools emit UTF-8 regardless of the Windows console code page.
if ([Console]::IsOutputRedirected) {
    [Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
}
function ConvertTo-RouteArgument([string]$Value) {
    if ($Value.Length -gt 0 -and $Value -notmatch '[\s"]') { return $Value }
    $quoted = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $quoted = [regex]::Replace($quoted, '(\\+)$', '$1$1')
    return '"' + $quoted + '"'
}
function Invoke-RouteNative {
    param(
        [Parameter(Mandatory=$true)][string]$FilePath,
        [string[]]$ArgumentList=@(),
        [int]$TimeoutSeconds=30,
        [switch]$AllowNonZero
    )
    $info=New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName=$FilePath
    $info.Arguments=($ArgumentList | ForEach-Object { ConvertTo-RouteArgument $_ }) -join ' '
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.RedirectStandardOutput=$true
    $info.RedirectStandardError=$true
    $info.StandardOutputEncoding=New-Object System.Text.UTF8Encoding($false)
    $info.StandardErrorEncoding=New-Object System.Text.UTF8Encoding($false)
    $process=New-Object System.Diagnostics.Process
    $process.StartInfo=$info
    try {
        [void]$process.Start()
        $stdout=$process.StandardOutput.ReadToEndAsync()
        $stderr=$process.StandardError.ReadToEndAsync()
        if(!$process.WaitForExit($TimeoutSeconds*1000)) {
            $process.Kill()
            throw ('Native command timed out: '+[IO.Path]::GetFileName($FilePath))
        }
        $result=[pscustomobject]@{Stdout=$stdout.Result; Stderr=$stderr.Result; ExitCode=$process.ExitCode}
        if(!$AllowNonZero -and $result.ExitCode -ne 0) {
            throw ('Native command failed ('+$result.ExitCode+'): '+[IO.Path]::GetFileName($FilePath)+' '+($ArgumentList -join ' ')+[Environment]::NewLine+$result.Stderr+$result.Stdout)
        }
        return $result
    } finally { $process.Dispose() }
}
